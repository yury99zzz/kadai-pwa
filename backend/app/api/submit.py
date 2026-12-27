"""アプリから Canvas に課題を提出する API（spec「提出用PDFの作成」）。

連携している本人のトークンで、Canvas のアプリと同じ手順（アップロード→提出）で出す。
- PDF はメモリ（大きい時は一時ファイル）で中継するだけで、保存もログ出力もしない
- 提出のリクエストは1分ごとの取得より優先して Canvas に送る
- 提出は取り消せない（出し直しはできる）ので、画面で確認してから呼ぶ
"""

from __future__ import annotations

import logging
import posixpath
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from ..canvas.client import (
    CanvasAuthError,
    CanvasClient,
    CanvasError,
    CanvasForbidden,
    CanvasNotFound,
    parse_dt,
)
from ..canvas.token_crypto import TokenDecryptError, decrypt_token, is_available
from ..config import Settings, get_settings
from ..jobs import state
from ..db import get_db
from ..jobs.member_sync import invalidate
from ..models import Assignment, CanvasLink, User, UserAssignmentState
from ..jobs.sync import admin_user_id
from ..schemas import MySubmissionOut, SubmissionCommentOut, SubmitOut, SubmittedFileOut
from ..security import RateLimiter
from .deps import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/assignments", tags=["submit"])

MAX_FILES = 20
MAX_TOTAL_BYTES = 20 * 1024 * 1024
# async の API では、DB への書き込みを別スレッドで行う（run_in_threadpool）。
# 1分ごとの取得ジョブは同じイベントループの上で、Canvas を待つ間も書き込みの錠を持っている。
# ここでループを止めたまま書き込もうとすると、ジョブが先に進めず錠も外れないので、
# busy_timeout（5秒）まで待って「database is locked」になる。別スレッドなら待つ間もジョブが進む

# 自分の提出を見るのは1分に30回まで（詳細を開くたびに1回）
my_submission_limiter = RateLimiter(max_calls=30)

# 同じ人の提出は1分に10回まで（連打・誤操作で履歴が増えないように）
submit_limiter = RateLimiter(max_calls=10)


def _client_factory(request: Request):  # noqa: ANN202
    return getattr(request.app.state, "canvas_client_factory", None) or CanvasClient


def uses_admin_token(db: Session, user: User, settings: Settings) -> bool:
    """運用者が .env のトークン（本人の Canvas アカウント）を使えるか。連携しなくても提出できる。"""
    return (
        user.is_admin
        and bool(settings.canvas_token)
        and admin_user_id(db) == user.id
        and not state.is_token_invalid(db)
    )


def _own_token(db: Session, user: User, settings: Settings) -> tuple[str | None, CanvasLink | None]:
    """本人の Canvas のトークン。連携していればそのトークン、運用者なら .env のトークン。

    戻り値は（トークン, 連携）。.env のトークンを使う時は連携が None。
    連携のトークンを復号できなければ、その連携を切れた扱いにする（呼び出し側で確定する）。
    """
    link = db.get(CanvasLink, user.id)
    if link is not None and link.status == "ok" and is_available(settings.canvas_token_key):
        try:
            return decrypt_token(link.token_enc, settings.canvas_token_key), link
        except TokenDecryptError:
            invalidate(link, "トークンを復号できない（鍵が変わった可能性）")
    if uses_admin_token(db, user, settings):
        return settings.canvas_token, None
    return None, None


def _safe_name(name: str | None) -> str:
    """ファイル名からフォルダの部分を落とし、長すぎる名前を弾く。"""
    base = posixpath.basename((name or "").replace("\\", "/")).strip()
    if not base.lower().endswith(".pdf") or len(base) > 200 or base in {".pdf"}:
        raise HTTPException(status_code=400, detail="PDFのファイル名が正しくありません")
    return base


@router.post("/{assignment_id}/submit", response_model=SubmitOut)
async def submit(
    assignment_id: str,
    request: Request,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SubmitOut:
    """PDF を Canvas の課題に提出する。"""
    submit_limiter.check(f"user:{user.id}")
    settings = get_settings()

    assignment = db.get(Assignment, assignment_id)
    if assignment is None or assignment.deleted_at is not None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")
    kind, _, canvas_id = assignment_id.partition(":")
    if kind != "assignment" or not canvas_id.isdigit():
        raise HTTPException(status_code=400, detail="この課題はアプリから提出できません")

    token, link = _own_token(db, user, settings)
    if token is None:
        await run_in_threadpool(db.commit)  # 復号できず切れた扱いにした時の記録
        raise HTTPException(
            status_code=400,
            detail="アプリから提出するにはCanvasとの連携が必要です（設定から連携できます）",
        )

    if not files or len(files) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"ファイルは1〜{MAX_FILES}個にしてください")
    payload: list[tuple[str, bytes]] = []
    total = 0
    for f in files:
        name = _safe_name(f.filename)
        data = await f.read(MAX_TOTAL_BYTES + 1 - total)
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise HTTPException(status_code=413, detail="ファイルが大きすぎます（合計20MBまで）")
        if not data.startswith(b"%PDF-"):
            raise HTTPException(status_code=400, detail="PDFではないファイルが含まれています")
        payload.append((name, data))

    course_id, aid = assignment.course_id, int(canvas_id)
    try:
        async with _client_factory(request)(
            settings.canvas_base_url_clean, token, priority=True
        ) as client:
            file_ids = [
                await client.upload_submission_file(course_id, aid, name, data, "application/pdf")
                for name, data in payload
            ]
            await client.submit_files(course_id, aid, file_ids)
    except CanvasAuthError:
        if link is None:
            # 運用者の .env のトークン。1分ごとの取得でも 401 になり、運用者に警告が届く
            raise HTTPException(
                status_code=400,
                detail="運用者のCanvasトークンが無効です。.env の CANVAS_TOKEN を差し替えてください",
            ) from None
        invalidate(link, "401：トークンが無効（提出時）")
        await run_in_threadpool(db.commit)
        raise HTTPException(
            status_code=400, detail="Canvasとの連携が切れています。設定から連携し直してください"
        ) from None
    except CanvasError as e:
        logger.warning("提出に失敗: user_id=%s assignment=%s: %s", user.id, assignment_id, str(e)[:120])
        raise HTTPException(
            status_code=502,
            detail="Canvasに提出できませんでした（締切後で受け付けていない、ファイル形式の制限など）。"
            "Canvasで提出状況を確認してください",
        ) from None

    # 提出できたので、その場で提出済みにする（Canvas の提出状況と同じ扱い）
    now = datetime.now(timezone.utc)

    def mark_done() -> None:
        state = db.get(UserAssignmentState, {"user_id": user.id, "assignment_id": assignment_id})
        if state is None:
            state = UserAssignmentState(user_id=user.id, assignment_id=assignment_id)
            db.add(state)
        state.done_at = now
        state.done_source = "canvas"
        db.commit()

    await run_in_threadpool(mark_done)
    logger.info("アプリから提出: user_id=%s assignment=%s files=%d", user.id, assignment_id, len(payload))
    return SubmitOut(submitted_files=len(payload), submitted_at=now)


@router.get("/{assignment_id}/my-submission", response_model=MySubmissionOut)
async def my_submission(
    assignment_id: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MySubmissionOut:
    """Canvas での自分の提出（ファイル名・提出時刻・採点結果・コメント）。本人の分だけ。

    Canvas と連携している人は本人のトークン、運用者は .env のトークンで見る。
    どちらもない時・クイズなど対象外の時は available=False を返す。
    """
    my_submission_limiter.check(f"user:{user.id}")
    settings = get_settings()
    assignment = db.get(Assignment, assignment_id)
    if assignment is None or assignment.deleted_at is not None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")
    kind, _, canvas_id = assignment_id.partition(":")
    # クラシッククイズ（quiz:）は、点数が付くのは対応する課題（assignment_id）の側
    if kind not in ("assignment", "quiz") or not canvas_id.isdigit():
        return MySubmissionOut(available=False)

    token, _ = _own_token(db, user, settings)
    if token is None:
        return MySubmissionOut(available=False)

    try:
        async with _client_factory(request)(
            settings.canvas_base_url_clean, token, priority=True
        ) as client:
            target = int(canvas_id)
            if kind == "quiz":
                detail = await client.fetch_quiz_detail(assignment.course_id, target)
                linked = detail.get("assignment_id")
                if not isinstance(linked, int):
                    return MySubmissionOut(available=False)
                target = linked
            sub = await client.fetch_my_submission(assignment.course_id, target)
    except (CanvasForbidden, CanvasNotFound):
        # 受講していないコースの課題など、自分の提出がそもそもない時は欄を出さない
        return MySubmissionOut(available=False)
    except CanvasError:
        raise HTTPException(status_code=502, detail="Canvasから提出を読めませんでした") from None

    posted = bool(sub.get("posted_at")) or sub.get("grade") is not None
    return MySubmissionOut(
        available=True,
        submitted_at=parse_dt(sub.get("submitted_at")),
        attempt=sub.get("attempt"),
        files=[
            SubmittedFileOut(name=a.get("display_name") or a.get("filename") or "", size=a.get("size"))
            for a in (sub.get("attachments") or [])
        ],
        grade=sub.get("grade") if posted else None,
        score=sub.get("score") if posted else None,
        graded=sub.get("workflow_state") == "graded",
        comments=[
            SubmissionCommentOut(
                author=c.get("author_name") or "",
                comment=c.get("comment") or "",
                created_at=parse_dt(c.get("created_at")),
            )
            for c in (sub.get("submission_comments") or [])
        ],
    )
