"""Canvas のトークンの期限を読み、切れる前に知らせる（spec「トークンの期限」）。

日大の Canvas ではアクセストークンの期限が最長3か月（3か月以内なら自由に決められる）。
期限はトークン自身から読める（GET /api/v1/users/self/tokens/<ヒント>、ヒントは「ID~先頭5文字」）。

- 期限は連携した時と、その後は1日1回だけ読み直す
- 期限の7日前と1日前に1回ずつ知らせる（深夜は明けてから）。連携し直すと新しい期限でやり直す
- 運用者（.env）のトークンも同じように、運用者に知らせる
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..canvas.client import CanvasClient, CanvasError, parse_dt
from ..models import CanvasLink, User
from ..push import TAG_LINK, send_to_user
from . import state

logger = logging.getLogger(__name__)

CHECK_INTERVAL = timedelta(days=1)
# 知らせる段階。(名前, 期限までの残り)。残りが短い段階ほど後に来る
STAGES: tuple[tuple[str, timedelta], ...] = (("1d", timedelta(days=1)), ("7d", timedelta(days=7)))
_ORDER = {"7d": 1, "1d": 2}

# sync_state のキー（運用者のトークン）
ADMIN_TOKEN_EXPIRES_AT = "admin_token_expires_at"
ADMIN_EXPIRY_CHECKED_AT = "admin_token_expiry_checked_at"
ADMIN_EXPIRY_STAGE = "admin_token_expiry_stage"
# 期限なし（Canvas が期限を返さない）
NO_EXPIRY = "none"


def expiry_stage(expires_at: datetime | None, now: datetime) -> str | None:
    """今が知らせる段階か。期限なし・期限切れ（401 で別に扱う）・まだ先なら None。"""
    if expires_at is None:
        return None
    left = expires_at - now
    if left <= timedelta(0):
        return None
    for name, within in STAGES:
        if left <= within:
            return name
    return None


def should_notify(stage: str | None, notified: str | None) -> bool:
    """まだ知らせていない段階か（7日前を知らせた後でも、1日前は知らせる）。"""
    if stage is None:
        return False
    return notified is None or _ORDER[stage] > _ORDER.get(notified, 0)


async def read_expiry(client: CanvasClient) -> tuple[bool, datetime | None]:
    """(読めたか, 期限)。期限なしのトークンは (True, None)。読めなければ (False, None)。"""
    try:
        info = await client.fetch_token_info()
    except CanvasError as e:
        logger.warning("トークンの期限を読めなかった: %s", str(e)[:120])
        return False, None
    if info is None:
        return False, None
    return True, parse_dt(info.get("expires_at"))


def set_link_expiry(link: CanvasLink, expires_at: datetime | None, now: datetime) -> None:
    """連携の期限を記録する。期限が変わったら（貼り直したら）知らせた段階をやり直す。"""
    if link.expires_at != expires_at:
        link.expiry_notified_stage = None
    link.expires_at = expires_at
    link.expiry_checked_at = now


def link_needs_check(link: CanvasLink, now: datetime) -> bool:
    return link.expiry_checked_at is None or now - link.expiry_checked_at >= CHECK_INTERVAL


async def refresh_admin_expiry(db: Session, client: CanvasClient, now: datetime) -> None:
    """運用者のトークンの期限を1日1回読み直す。"""
    checked = state.get_dt(db, ADMIN_EXPIRY_CHECKED_AT)
    if checked is not None and now - checked < CHECK_INTERVAL:
        return
    ok, expires_at = await read_expiry(client)
    if not ok:
        return
    new_value = expires_at.isoformat() if expires_at else NO_EXPIRY
    if state.get_value(db, ADMIN_TOKEN_EXPIRES_AT) != new_value:
        # .env のトークンを差し替えた（期限が変わった）ので、知らせた段階をやり直す
        state.set_value(db, ADMIN_EXPIRY_STAGE, None)
    state.set_value(db, ADMIN_TOKEN_EXPIRES_AT, new_value)
    state.set_dt(db, ADMIN_EXPIRY_CHECKED_AT, now)


def admin_expires_at(db: Session) -> datetime | None:
    raw = state.get_value(db, ADMIN_TOKEN_EXPIRES_AT)
    if not raw or raw == NO_EXPIRY:
        return None
    return state.get_dt(db, ADMIN_TOKEN_EXPIRES_AT)


def _jst(dt: datetime) -> str:
    from .notify import jst_text

    return jst_text(dt)


def notify_token_expiry(
    db: Session, now: datetime, sender: Callable[..., tuple[int, int]] | None = None
) -> int:
    """期限が近いトークンの持ち主に知らせる。送った数を返す。"""
    from .notify import in_quiet_hours

    def default_sender(db_: Session, user_id: int, **kw: Any) -> tuple[int, int]:
        return send_to_user(db_, user_id, tag=TAG_LINK, **kw)

    send = sender or default_sender
    count = 0

    for link in db.execute(select(CanvasLink).where(CanvasLink.status == "ok")).scalars().all():
        stage = expiry_stage(link.expires_at, now)
        if not should_notify(stage, link.expiry_notified_stage):
            continue
        user = db.get(User, link.user_id)
        if user is None or in_quiet_hours(now, user.quiet_start, user.quiet_end):
            continue
        sent, _ = send(
            db, user.id,
            title="Canvas連携の期限が近づいています",
            body=f"{_jst(link.expires_at)}に期限が切れます。設定から、トークンを発行し直して貼り付けてください。",
            url="/settings",
        )
        if sent:
            link.expiry_notified_stage = stage
            count += sent

    expires_at = admin_expires_at(db)
    stage = expiry_stage(expires_at, now)
    if should_notify(stage, state.get_value(db, ADMIN_EXPIRY_STAGE)):
        admins = db.execute(select(User).where(User.is_admin.is_(True))).scalars().all()
        sent_any = False
        for admin in admins:
            if in_quiet_hours(now, admin.quiet_start, admin.quiet_end):
                continue
            sent, _ = send(
                db, admin.id,
                title="運用者のCanvasトークンの期限が近づいています",
                body=f"{_jst(expires_at)}に期限が切れます。新しいトークンを発行して、.env の CANVAS_TOKEN を差し替えてください。",
                url="/admin",
            )
            if sent:
                sent_any = True
                count += sent
        if sent_any:
            state.set_value(db, ADMIN_EXPIRY_STAGE, stage)
    db.flush()
    return count
