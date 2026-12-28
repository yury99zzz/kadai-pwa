"""Canvas のトークンの期限を読み、切れる前に延ばす・知らせる（spec「トークンの期限」）。

日大の Canvas ではアクセストークンの期限が最長30日（API で更新する時は「更新した時点から30日以内」）。
期限はトークン自身から読める（GET /api/v1/users/self/tokens/<ヒント>、ヒントは「ID~先頭5文字」）。

- 期限は連携した時と、その後は1日1回だけ読み直す
- **自動延長：** 読み直した時に残りが少なければ、トークン自身で期限だけを延ばす（トークンの文字列は変えない）。
  最初から有効。運用者は .env の TOKEN_AUTO_EXTEND_ENABLED（止め弁）、メンバーは canvas_links.auto_extend
- 期限の通知は、延長できている間は出さない。延長がオフの人は7日前と1日前、延長できない時
  （401・403）はその場で1回と1日前（深夜は明けてから）。延長・連携し直しで期限が変わったら段階をやり直す
- 運用者（.env）のトークンも同じように、運用者に知らせる
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..canvas.client import (
    CanvasAuthError,
    CanvasBadRequest,
    CanvasClient,
    CanvasError,
    CanvasForbidden,
    CanvasNotFound,
    parse_dt,
)
from ..config import Settings, get_settings
from ..models import CanvasLink, User
from ..push import TAG_LINK, send_to_user
from . import state

logger = logging.getLogger(__name__)

CHECK_INTERVAL = timedelta(days=1)
# 知らせる段階。(名前, 期限までの残り)。残りが短い段階ほど後に来る
STAGES: tuple[tuple[str, timedelta], ...] = (("1d", timedelta(days=1)), ("7d", timedelta(days=7)))
# fail は「自動延長ができなかった」のその場の知らせ（7日前と同じ順。その後の1日前は知らせる）
_ORDER = {"fail": 1, "7d": 1, "1d": 2}

# sync_state のキー（運用者のトークン）
ADMIN_TOKEN_EXPIRES_AT = "admin_token_expires_at"
ADMIN_EXPIRY_CHECKED_AT = "admin_token_expiry_checked_at"
ADMIN_EXPIRY_STAGE = "admin_token_expiry_stage"
ADMIN_LAST_EXTENDED_AT = "admin_token_last_extended_at"
ADMIN_EXTEND_STATE = "admin_token_extend_state"
# 期限なし（Canvas が期限を返さない）
NO_EXPIRY = "none"

# 自動延長。Canvas の上限は「更新した時点から30日以内」なので、少し手前にする
EXTEND_DAYS = 30
EXTEND_MARGIN = timedelta(minutes=10)
# 上限に弾かれた時にやり直す日数
EXTEND_RETRY_DAYS = 29
# 延長の結果
EXTENDED = "extended"
SKIPPED = "skipped"
DENIED = "denied"  # このトークンでは更新できない（401・403・見つからない）
ERROR = "error"  # 一時的な失敗（通信・5xx・上限に2回弾かれた）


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


def notice_stage(
    expires_at: datetime | None, now: datetime, *, extending: bool, extend_state: str | None
) -> str | None:
    """今知らせる段階。自動延長が働いている間は知らせない（失敗した時の保険だけ残す）。

    - 延長がオフ：7日前と1日前
    - 延長がオン：延長できないと分かった時（denied）にその場で1回と、1日前（延長できていれば期限は先なのでここに来ない）
    """
    base = expiry_stage(expires_at, now)
    if not extending:
        return base
    if base == "1d":
        return "1d"
    if extend_state == DENIED and expires_at is not None and expires_at > now:
        return "fail"
    return None


def should_notify(stage: str | None, notified: str | None) -> bool:
    """まだ知らせていない段階か（7日前を知らせた後でも、1日前は知らせる）。"""
    if stage is None:
        return False
    return notified is None or _ORDER[stage] > _ORDER.get(notified, 0)


def extension_target(expires_at: datetime | None, now: datetime, before_days: int) -> datetime | None:
    """延ばす先の期限。延ばす時でなければ None。

    - 期限なし・すでに切れている・まだ残りが多い時は延ばさない
    - **今の期限より後になる時だけ**延ばす（前になる値を送ると期限が縮む。2026-11-26に実測で約26時間縮んだ）
    """
    if expires_at is None:
        return None
    left = expires_at - now
    if left <= timedelta(0) or left > timedelta(days=before_days):
        return None
    target = now + timedelta(days=EXTEND_DAYS) - EXTEND_MARGIN
    return target if target > expires_at else None


async def extend_expiry(
    client: CanvasClient, expires_at: datetime | None, now: datetime, before_days: int
) -> tuple[str, datetime | None]:
    """期限を延ばす。(結果, 新しい期限)。延ばした時だけ新しい期限が入る。

    送るのは token[expires_at] だけ（再発行はしない）。上限に弾かれたら29日後で1回だけやり直す
    """
    target = extension_target(expires_at, now, before_days)
    if target is None:
        return SKIPPED, None
    retry_target = now + timedelta(days=EXTEND_RETRY_DAYS)
    for attempt in (target, retry_target):
        try:
            info = await client.extend_token_expiry(attempt)
        except CanvasBadRequest as e:
            logger.warning("トークンの期限を延ばせなかった（上限）: %s", str(e)[:120])
            if expires_at is not None and retry_target <= expires_at:
                return ERROR, None  # やり直しても縮むだけ
            continue
        except (CanvasAuthError, CanvasForbidden, CanvasNotFound) as e:
            logger.warning("このトークンでは期限を延ばせない: %s", type(e).__name__)
            return DENIED, None
        except CanvasError as e:
            logger.warning("トークンの期限を延ばせなかった: %s", str(e)[:120])
            return ERROR, None
        if info is None:
            return ERROR, None
        return EXTENDED, parse_dt(info.get("expires_at")) or attempt
    return ERROR, None


async def read_expiry(client: CanvasClient) -> tuple[bool, datetime | None]:
    """(読めたか, 期限)。期限なしのトークンは (True, None)。読めなければ (False, None)。"""
    try:
        info = await client.fetch_token_info()
    except CanvasError as e:
        logger.warning("トークンの期限を読めなかった: %s", type(e).__name__)
        return False, None
    if info is None:
        return False, None
    return True, parse_dt(info.get("expires_at"))


def set_link_expiry(link: CanvasLink, expires_at: datetime | None, now: datetime) -> None:
    """連携の期限を記録する。期限が変わったら（貼り直したら・延ばしたら）知らせた段階をやり直す。"""
    if link.expires_at != expires_at:
        link.expiry_notified_stage = None
    link.expires_at = expires_at
    link.expiry_checked_at = now


def link_needs_check(link: CanvasLink, now: datetime) -> bool:
    return link.expiry_checked_at is None or now - link.expiry_checked_at >= CHECK_INTERVAL


def link_extends(link: CanvasLink, settings: Settings) -> bool:
    """この連携の期限を自動で延ばすか（止め弁・本人のオン・トークンでの連携）。"""
    return settings.token_auto_extend_enabled and link.auto_extend and link.auth_kind == "token"


async def extend_link_expiry(
    client: CanvasClient, link: CanvasLink, now: datetime, settings: Settings | None = None
) -> str:
    """連携のトークンの期限を、残りが少なければ延ばして記録する。結果を返す。"""
    settings = settings or get_settings()
    if not link_extends(link, settings):
        return SKIPPED
    result, new_expires = await extend_expiry(
        client, link.expires_at, now, settings.token_extend_before_days
    )
    if result == EXTENDED and new_expires is not None:
        set_link_expiry(link, new_expires, now)
        link.last_extended_at = now
        link.extend_state = None
        logger.info("トークンの期限を延ばした: user_id=%s", link.user_id)
    elif result in (DENIED, ERROR):
        link.extend_state = result
    return result


async def refresh_admin_expiry(
    db: Session, client: CanvasClient, now: datetime, settings: Settings | None = None
) -> None:
    """運用者のトークンの期限を1日1回読み直し、残りが少なければ延ばす。"""
    settings = settings or get_settings()
    checked = state.get_dt(db, ADMIN_EXPIRY_CHECKED_AT)
    if checked is not None and now - checked < CHECK_INTERVAL:
        return
    ok, expires_at = await read_expiry(client)
    if not ok:
        return
    # 延長まで Canvas に聞き終えてから、まとめて書く（書き込みの錠を持ったまま待たない）
    result, new_expires = None, None
    if settings.token_auto_extend_enabled:
        result, new_expires = await extend_expiry(client, expires_at, now, settings.token_extend_before_days)
    new_value = expires_at.isoformat() if expires_at else NO_EXPIRY
    if state.get_value(db, ADMIN_TOKEN_EXPIRES_AT) != new_value:
        # .env のトークンを差し替えた（期限が変わった）ので、知らせた段階をやり直す
        state.set_value(db, ADMIN_EXPIRY_STAGE, None)
        state.set_value(db, ADMIN_EXTEND_STATE, None)
    state.set_value(db, ADMIN_TOKEN_EXPIRES_AT, new_value)
    state.set_dt(db, ADMIN_EXPIRY_CHECKED_AT, now)

    if result == EXTENDED and new_expires is not None:
        state.set_value(db, ADMIN_TOKEN_EXPIRES_AT, new_expires.isoformat())
        state.set_value(db, ADMIN_EXPIRY_STAGE, None)
        state.set_value(db, ADMIN_EXTEND_STATE, None)
        state.set_dt(db, ADMIN_LAST_EXTENDED_AT, now)
        logger.info("運用者のトークンの期限を延ばした")
    elif result in (DENIED, ERROR):
        state.set_value(db, ADMIN_EXTEND_STATE, result)


def admin_expires_at(db: Session) -> datetime | None:
    raw = state.get_value(db, ADMIN_TOKEN_EXPIRES_AT)
    if not raw or raw == NO_EXPIRY:
        return None
    return state.get_dt(db, ADMIN_TOKEN_EXPIRES_AT)


def admin_last_extended_at(db: Session) -> datetime | None:
    return state.get_dt(db, ADMIN_LAST_EXTENDED_AT)


def _jst(dt: datetime) -> str:
    from .notify import jst_text

    return jst_text(dt)


def notify_token_expiry(
    db: Session,
    now: datetime,
    sender: Callable[..., tuple[int, int]] | None = None,
    settings: Settings | None = None,
) -> int:
    """期限が近いトークンの持ち主に知らせる。送った数を返す。"""
    from .notify import in_quiet_hours

    settings = settings or get_settings()

    def default_sender(db_: Session, user_id: int, **kw: Any) -> tuple[int, int]:
        return send_to_user(db_, user_id, tag=TAG_LINK, **kw)

    send = sender or default_sender
    count = 0

    for link in db.execute(select(CanvasLink).where(CanvasLink.status == "ok")).scalars().all():
        extending = link_extends(link, settings)
        stage = notice_stage(link.expires_at, now, extending=extending, extend_state=link.extend_state)
        if not should_notify(stage, link.expiry_notified_stage):
            continue
        user = db.get(User, link.user_id)
        if user is None or in_quiet_hours(now, user.quiet_start, user.quiet_end):
            continue
        if extending:
            title = "Canvas連携の期限を自動で延ばせませんでした"
        else:
            title = "Canvas連携の期限が近づいています"
        sent, _ = send(
            db, user.id,
            title=title,
            body=f"{_jst(link.expires_at)}に期限が切れます。設定から、トークンを発行し直して貼り付けてください。",
            url="/settings/canvas",
        )
        if sent:
            link.expiry_notified_stage = stage
            count += sent

    expires_at = admin_expires_at(db)
    admin_extending = settings.token_auto_extend_enabled
    stage = notice_stage(
        expires_at, now, extending=admin_extending, extend_state=state.get_value(db, ADMIN_EXTEND_STATE)
    )
    if should_notify(stage, state.get_value(db, ADMIN_EXPIRY_STAGE)):
        admins = db.execute(select(User).where(User.is_admin.is_(True))).scalars().all()
        sent_any = False
        for admin in admins:
            if in_quiet_hours(now, admin.quiet_start, admin.quiet_end):
                continue
            title = (
                "運用者のCanvasトークンの期限を自動で延ばせませんでした"
                if admin_extending
                else "運用者のCanvasトークンの期限が近づいています"
            )
            sent, _ = send(
                db, admin.id,
                title=title,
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
