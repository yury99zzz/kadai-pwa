"""予約提出の API（spec「予約提出」）。解放されたら自動で提出する予約を作る・見る・取り消す。

- 本人のトークン（連携していればそのトークン、運用者なら .env のトークン）で、公開時刻に提出する
- PDF は暗号化して預かり、提出・取り消し・失敗ですぐ消す。他の人の予約は見えない
- 今の「② Canvasに提出する」（api/submit.py）は変えない
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import scheduled
from ..canvas.token_crypto import is_available
from ..config import get_settings
from ..db import get_db
from ..models import Assignment, ScheduledSubmission, User
from ..schemas import ScheduleOut
from ..security import RateLimiter
from .deps import get_current_user
from .submit import MAX_FILES, MAX_TOTAL_BYTES, _own_token, _safe_name

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/assignments", tags=["scheduled-submit"])

# 公開時刻のこの秒数あとに提出する（公開の瞬間の混雑を避ける）
SUBMIT_DELAY = timedelta(seconds=5)
# 1人が同時に持てる予約（待機中・提出中）
MAX_ACTIVE = 5
# 予約の作成・取り消しは1分に10回まで
schedule_limiter = RateLimiter(max_calls=10)

ACTIVE = ("pending", "submitting")


def _now() -> datetime:
    """今の時刻（UTC）。テストで差し替える。"""
    return datetime.now(timezone.utc)


def _to_out(row: ScheduledSubmission | None) -> ScheduleOut:
    if row is None:
        return ScheduleOut(status="none")
    return ScheduleOut(
        status=row.status,
        submit_at=row.submit_at,
        attempts=row.attempts,
        last_error=row.last_error,
        finished_at=row.finished_at,
        file_names=json.loads(row.file_names),
    )


def _find(db: Session, user_id: int, assignment_id: str) -> ScheduledSubmission | None:
    return db.execute(
        select(ScheduledSubmission).where(
            ScheduledSubmission.user_id == user_id,
            ScheduledSubmission.assignment_id == assignment_id,
        )
    ).scalar_one_or_none()


@router.get("/{assignment_id}/schedule-submit", response_model=ScheduleOut)
def get_schedule(
    assignment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ScheduleOut:
    """自分の予約の状態。予約がなければ status は none。"""
    return _to_out(_find(db, user.id, assignment_id))


@router.post("/{assignment_id}/schedule-submit", response_model=ScheduleOut, status_code=201)
def create_schedule(
    assignment_id: str,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ScheduleOut:
    """解放されたら自動で提出する予約を作る。ロック中（公開時刻が未来）の課題だけ。"""
    schedule_limiter.check(f"user:{user.id}")
    settings = get_settings()
    if not settings.scheduled_submit_enabled:
        raise HTTPException(status_code=503, detail="予約提出は今、止めています")
    if not is_available(settings.canvas_token_key):
        raise HTTPException(status_code=503, detail="予約提出は今、使えません（運用者に連絡してください）")

    assignment = db.get(Assignment, assignment_id)
    if assignment is None or assignment.deleted_at is not None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")
    kind, _, canvas_id = assignment_id.partition(":")
    if kind != "assignment" or not canvas_id.isdigit():
        raise HTTPException(status_code=400, detail="この課題はアプリから提出できません")

    now = _now()
    if assignment.unlock_at is None or assignment.unlock_at <= now:
        raise HTTPException(
            status_code=400, detail="この課題はもう公開されています。「Canvasに提出する」から直接出してください"
        )
    submit_at = assignment.unlock_at + SUBMIT_DELAY

    token, link = _own_token(db, user, settings)
    if token is None:
        db.commit()  # 復号できず切れた扱いにした時の記録
        raise HTTPException(
            status_code=400,
            detail="自動で提出するにはCanvasとの連携が必要です（設定から連携できます）",
        )
    # 公開の前にトークンが切れると、自動で出せない
    if link is not None and link.expires_at is not None and link.expires_at <= submit_at:
        raise HTTPException(
            status_code=400,
            detail="Canvasのトークンが公開時刻より前に切れます。設定でトークンを発行し直してから予約してください",
        )

    if not files or len(files) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"ファイルは1〜{MAX_FILES}個にしてください")
    payload: list[tuple[str, bytes]] = []
    total = 0
    for f in files:
        name = _safe_name(f.filename)
        data = f.file.read(MAX_TOTAL_BYTES + 1 - total)
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise HTTPException(status_code=413, detail="ファイルが大きすぎます（合計20MBまで）")
        if not data.startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="PDFではないファイルが含まれています")
        payload.append((name, data))

    existing = _find(db, user.id, assignment_id)
    if existing is not None:
        if existing.status in ACTIVE:
            raise HTTPException(
                status_code=409, detail="この課題はもう予約してあります。取り消してから作り直してください"
            )
        # 終わった予約（提出済み・失敗・取り消し）は、新しい予約で置き換える
        scheduled.delete_files(settings, existing.id)
        db.delete(existing)
        db.flush()

    active = db.execute(
        select(func.count()).select_from(ScheduledSubmission).where(
            ScheduledSubmission.user_id == user.id, ScheduledSubmission.status.in_(ACTIVE)
        )
    ).scalar_one()
    if active >= MAX_ACTIVE:
        raise HTTPException(status_code=400, detail=f"予約は同時に{MAX_ACTIVE}件までです")

    row = ScheduledSubmission(
        user_id=user.id,
        assignment_id=assignment_id,
        submit_at=submit_at,
        status="pending",
        next_try_at=submit_at,
        file_names=json.dumps([n for n, _ in payload], ensure_ascii=False),
        created_at=now,
    )
    db.add(row)
    db.flush()  # id がほしい
    try:
        scheduled.store_files(settings, row.id, payload)
    except OSError:
        db.rollback()
        logger.exception("予約のPDFを保存できなかった: user_id=%s", user.id)
        raise HTTPException(status_code=500, detail="予約を保存できませんでした") from None
    db.commit()
    logger.info("予約提出を作った: user_id=%s assignment=%s submit_at=%s files=%d",
                user.id, assignment_id, submit_at.isoformat(), len(payload))
    return _to_out(row)


@router.delete("/{assignment_id}/schedule-submit", response_model=ScheduleOut)
def cancel_schedule(
    assignment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ScheduleOut:
    """予約を取り消す。待機中なら取り消してPDFを消す。提出中は取り消せない。終わった予約は一覧から外す。"""
    schedule_limiter.check(f"user:{user.id}")
    settings = get_settings()
    row = _find(db, user.id, assignment_id)
    if row is None:
        return ScheduleOut(status="none")
    if row.status in ("pending", "submitting"):
        # 取り消しとジョブの「提出中にする」が同時に起きても、どちらか一方だけが勝つように、
        # まだ pending の時だけ cancelled にする条件つきの更新にする
        res = db.execute(
            update(ScheduledSubmission)
            .where(ScheduledSubmission.id == row.id, ScheduledSubmission.status == "pending")
            .values(status="cancelled", finished_at=_now())
        )
        db.commit()
        if res.rowcount != 1:
            raise HTTPException(status_code=409, detail="いま提出しています。終わってからもう一度見てください")
        scheduled.delete_files(settings, row.id)
        db.refresh(row)
        logger.info("予約提出を取り消した: user_id=%s assignment=%s", user.id, assignment_id)
        return _to_out(row)
    scheduled.delete_files(settings, row.id)
    db.delete(row)  # 終わった予約の表示を消す
    db.commit()
    return ScheduleOut(status="none")
