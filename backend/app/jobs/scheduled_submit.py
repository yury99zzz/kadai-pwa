"""予約提出のジョブ（spec「予約提出」）。30秒ごとに、時刻が来た予約を本人のトークンで提出する。

- 同じ予約を二重に処理しない：`pending`/`submitting` から `submitting` への変更を、条件つきの更新
  （まだ処理されていない時だけ）で行い、取れた1つのジョブだけが進む。`next_try_at` は貸し出しの期限で、
  処理中にプロセスが落ちても、期限が切れたら次の回が引き継ぐ
- 二重提出を防ぐ：2回目以降の試みは、先に Canvas の自分の提出を見て、予約より後に出ていれば再提出しない
- 公開の直後は Canvas が混むので、公開から30分以内は30秒おきに再試行する。それでも出せなければ失敗にする
- 提出は優先して Canvas に送る（1分ごとの取得より先）。Canvas へのリクエストは、錠で1つずつ
- 成功・失敗のどちらも、本人に1回だけ通知する。PDF は終わったらすぐ消す
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, select, update
from sqlalchemy.orm import Session

from .. import scheduled
from ..api.submit import _own_token
from ..canvas.client import CanvasAuthError, CanvasClient, CanvasError, parse_dt
from ..canvas.token_crypto import TokenDecryptError
from ..config import Settings, get_settings
from ..models import Assignment, ScheduledSubmission, User, UserAssignmentState
from ..push import TAG_SCHEDULED, send_to_user
from .member_sync import invalidate

logger = logging.getLogger(__name__)

# 処理中の貸し出し期間。これを過ぎても submitting のままなら、プロセスが落ちたとみなして引き継ぐ
LEASE = timedelta(minutes=5)
# 失敗した時の再試行の間隔
RETRY_EVERY = timedelta(seconds=30)
# 公開時刻からこの時間たっても出せなければ、失敗にして知らせる
GIVE_UP_AFTER = timedelta(minutes=30)
# 終わった予約の表示を残す期間
KEEP_FINISHED = timedelta(days=7)
# 公開時刻のこの秒数あとに提出する（api/scheduled_submit.py と同じ）
SUBMIT_DELAY = timedelta(seconds=5)

ClientFactory = Callable[..., CanvasClient]
Sender = Callable[[Callable[[], Session], int, str, str, str], int]


@dataclass
class ScheduledResult:
    done: list[int] = field(default_factory=list)
    failed: list[int] = field(default_factory=list)
    retry: list[int] = field(default_factory=list)


def _default_client(base_url: str, token: str, priority: bool = True) -> CanvasClient:
    return CanvasClient(base_url, token, priority=priority)


def _default_sender(session_factory: Callable[[], Session], user_id: int, title: str, body: str, url: str) -> int:
    """その人の全端末に送る（別スレッドで動かす。自分のセッションを使う）。"""
    with session_factory() as db:
        sent, _removed = send_to_user(db, user_id, title=title, body=body, url=url, tag=TAG_SCHEDULED)
        db.commit()
        return sent


async def run_scheduled_submit_job(
    session_factory: Callable[[], Session],
    now: datetime | None = None,
    client_factory: ClientFactory | None = None,
    sender: Sender | None = None,
) -> ScheduledResult | None:
    """スケジューラから30秒ごとに呼ばれる入口。例外は投げない（予約ごとに内側で処理する）。"""
    settings = get_settings()
    if not settings.scheduled_submit_enabled:
        return None
    now = now or datetime.now(timezone.utc)
    result = ScheduledResult()

    with session_factory() as db:
        due = list(
            db.execute(
                select(ScheduledSubmission.id)
                .where(
                    ScheduledSubmission.status.in_(("pending", "submitting")),
                    ScheduledSubmission.next_try_at <= now,
                )
                .order_by(ScheduledSubmission.submit_at, ScheduledSubmission.id)
            ).scalars()
        )

    for sid in due:
        try:
            await _process(session_factory, sid, now, settings, client_factory, sender or _default_sender, result)
        except Exception:  # noqa: BLE001 - 1件の失敗でジョブ全体を止めない
            logger.exception("予約提出の処理で想定外の例外: id=%s", sid)

    _cleanup(session_factory, now)
    return result


def _cleanup(session_factory: Callable[[], Session], now: datetime) -> None:
    """終わってから7日たった予約の表示を消す（PDF は終わった時にもう消してある）。"""
    with session_factory() as db:
        for row in db.execute(
            select(ScheduledSubmission).where(
                ScheduledSubmission.status.in_(("done", "failed", "cancelled")),
                ScheduledSubmission.finished_at < now - KEEP_FINISHED,
            )
        ).scalars():
            db.delete(row)
        db.commit()


def _finish(
    db: Session,
    row: ScheduledSubmission,
    settings: Settings,
    status: str,
    now: datetime,
    error: str | None = None,
) -> None:
    row.status = status
    row.finished_at = now
    row.last_error = error
    scheduled.delete_files(settings, row.id)  # 終わったら PDF はすぐ消す
    db.commit()


async def _notify(
    session_factory: Callable[[], Session],
    sender: Sender,
    row_id: int,
    user_id: int,
    title: str,
    body: str,
    url: str,
    now: datetime,
) -> None:
    try:
        await asyncio.to_thread(sender, session_factory, user_id, title, body, url)
    except Exception:  # noqa: BLE001 - 通知が送れなくても、提出の結果は変えない
        logger.exception("予約提出の通知を送れなかった: id=%s", row_id)
    with session_factory() as db:
        row = db.get(ScheduledSubmission, row_id)
        if row is not None:
            row.notified_at = now
            db.commit()


async def _process(
    session_factory: Callable[[], Session],
    sid: int,
    now: datetime,
    settings: Settings,
    client_factory: ClientFactory | None,
    sender: Sender,
    result: ScheduledResult,
) -> None:
    with session_factory() as db:
        # 取る：まだ処理されていない時だけ submitting にする（取り消し・別の回との競り合いで1つだけが勝つ）
        res = db.execute(
            update(ScheduledSubmission)
            .where(
                ScheduledSubmission.id == sid,
                ScheduledSubmission.status.in_(("pending", "submitting")),
                ScheduledSubmission.next_try_at <= now,
            )
            .values(
                status="submitting",
                attempts=ScheduledSubmission.attempts + 1,
                next_try_at=now + LEASE,
            )
        )
        db.commit()
        if res.rowcount != 1:
            return
        row = db.get(ScheduledSubmission, sid)
        if row is None:
            return
        db.refresh(row)
        retry_run = row.attempts > 1
        assignment = db.get(Assignment, row.assignment_id)
        user = db.get(User, row.user_id)
        title_text = assignment.title if assignment is not None else "課題"
        url = f"/a/{row.assignment_id}"

        if assignment is None or assignment.deleted_at is not None or user is None:
            _finish(db, row, settings, "failed", now, "課題が見つからない")
            result.failed.append(sid)
            await _notify(session_factory, sender, sid, row.user_id,
                          "自動提出できませんでした", f"{title_text}：課題が見つかりませんでした。Canvasで確認してください", url, now)
            return

        # 先生が公開時刻を後ろにずらした：新しい時刻に取り直して待つ
        if assignment.unlock_at is not None and assignment.unlock_at + SUBMIT_DELAY > now:
            new_at = assignment.unlock_at + SUBMIT_DELAY
            row.status = "pending"
            row.submit_at = new_at
            row.next_try_at = new_at
            row.attempts = max(0, row.attempts - 1)
            db.commit()
            logger.info("予約提出：公開時刻が変わったので待ち直す id=%s submit_at=%s", sid, new_at.isoformat())
            return

        token, link = _own_token(db, user, settings)
        db.commit()  # 復号できず切れた扱いにした時の記録
        if token is None:
            _finish(db, row, settings, "failed", now, "Canvasとの連携が切れている")
            result.failed.append(sid)
            await _notify(session_factory, sender, sid, row.user_id,
                          "自動提出できませんでした",
                          f"{title_text}：Canvasとの連携が切れています。設定から連携し直して、Canvasで提出してください", url, now)
            return

        try:
            files = scheduled.load_files(settings, sid, json.loads(row.file_names))
        except (TokenDecryptError, OSError):
            logger.exception("予約のPDFを読めない: id=%s", sid)
            _finish(db, row, settings, "failed", now, "予約したPDFを読めない")
            result.failed.append(sid)
            await _notify(session_factory, sender, sid, row.user_id,
                          "自動提出できませんでした", f"{title_text}：予約したPDFを読めませんでした。Canvasで提出してください", url, now)
            return

        course_id = assignment.course_id
        aid = int(row.assignment_id.partition(":")[2])
        made = client_factory or _default_client
        error: str | None = None
        try:
            async with made(settings.canvas_base_url_clean, token, priority=True) as client:
                if retry_run and await _already_submitted(client, course_id, aid, row.created_at):
                    logger.info("予約提出：すでに提出されていた id=%s", sid)
                else:
                    file_ids = [
                        await client.upload_submission_file(course_id, aid, name, data, "application/pdf")
                        for name, data in files
                    ]
                    await client.submit_files(course_id, aid, file_ids)
        except CanvasAuthError:
            if link is not None:
                invalidate(link, "401：トークンが無効（予約提出）")
            db.commit()
            _finish(db, row, settings, "failed", now, "Canvasのトークンが無効")
            result.failed.append(sid)
            await _notify(session_factory, sender, sid, row.user_id,
                          "自動提出できませんでした",
                          f"{title_text}：Canvasのトークンが無効です。連携し直して、Canvasで提出してください", url, now)
            return
        except Exception as e:  # noqa: BLE001 - Canvas の失敗も想定外も、公開の直後は再試行する
            error = f"{type(e).__name__}: {str(e)[:150]}"
            if not isinstance(e, CanvasError):
                logger.exception("予約提出で想定外の例外: id=%s", sid)

        if error is None:
            state = db.get(UserAssignmentState, {"user_id": row.user_id, "assignment_id": row.assignment_id})
            if state is None:
                state = UserAssignmentState(user_id=row.user_id, assignment_id=row.assignment_id)
                db.add(state)
            state.done_at = now
            state.done_source = "canvas"
            _finish(db, row, settings, "done", now)
            result.done.append(sid)
            logger.info("予約提出：提出した id=%s user_id=%s assignment=%s", sid, row.user_id, row.assignment_id)
            await _notify(session_factory, sender, sid, row.user_id,
                          "自動で提出しました", f"{title_text} を提出しました。Canvasで確認してください", url, now)
            return

        # 失敗：公開から30分以内なら30秒後にもう一度。過ぎていたら失敗にして知らせる
        if now < row.submit_at + GIVE_UP_AFTER:
            row.status = "pending"
            row.next_try_at = now + RETRY_EVERY
            row.last_error = error
            db.commit()
            result.retry.append(sid)
            logger.warning("予約提出：失敗、30秒後に再試行 id=%s（%d回目）: %s", sid, row.attempts, error)
            return
        logger.warning("予約提出：あきらめた id=%s（%d回目）: %s", sid, row.attempts, error)
        _finish(db, row, settings, "failed", now, error)
        result.failed.append(sid)
        await _notify(session_factory, sender, sid, row.user_id,
                      "自動提出できませんでした",
                      f"{title_text}：公開から30分たっても出せませんでした。Canvasで提出してください", url, now)


async def _already_submitted(client: Any, course_id: int, aid: int, created_at: datetime) -> bool:
    """予約を作ったあとに、Canvas に提出が入っているか（前の試みが、実は成功していた場合）。"""
    try:
        sub = await client.fetch_my_submission(course_id, aid)
    except CanvasError:
        return False  # 確かめられない時は、出し直す（二重より取りこぼしを避ける）
    submitted_at = parse_dt(sub.get("submitted_at"))
    return submitted_at is not None and submitted_at >= created_at
