"""登録と端末の追加（spec「利用開始フロー」「API設計」）。

パスワードはなく、招待コードと表示名だけで登録する。別の端末は、設定画面で発行する
ワンタイムコード（有効10分）で同じアカウントにログインする。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..course_selection import auto_select_for_user
from ..db import get_db
from ..models import Course, DeviceCode, Invite, User, UserCourse, UserSession
from ..schemas import DeviceCodeOut, DeviceLoginIn, MeOut, WebRegisterIn
from ..security import (
    client_ip,
    cookie_secure,
    hash_token,
    new_code,
    new_session_token,
    normalize_code,
    register_limiter,
    set_session_cookie,
)
from ..terms import current_quarter_from_db
from .deps import get_current_user
from .me import build_me

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["auth"])

DEVICE_CODE_TTL = timedelta(minutes=10)
# 運用者が、ログインが外れたメンバーのために発行するコード。本人に伝える時間が要るので長め
ADMIN_DEVICE_CODE_TTL = timedelta(hours=24)


def issue_device_code(db: Session, user_id: int, ttl: timedelta) -> DeviceCode:
    """その人のワンタイムコードを作り直す（前のコードは消す）。commit は呼び出し側で行う。"""
    for old in db.execute(select(DeviceCode).where(DeviceCode.user_id == user_id)).scalars():
        db.delete(old)
    code = new_code()
    while db.get(DeviceCode, code) is not None:
        code = new_code()
    row = DeviceCode(code=code, user_id=user_id, expires_at=datetime.now(timezone.utc) + ttl)
    db.add(row)
    return row


def _issue_session(db: Session, user: User, response: Response, request: Request) -> None:
    """この端末用のセッションを1つ増やす。他の端末のセッションは切らない。"""
    token = new_session_token()
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            user_agent=request.headers.get("User-Agent"),
        )
    )
    db.commit()
    set_session_cookie(response, token, secure=cookie_secure())


@router.post("/register", response_model=MeOut, status_code=status.HTTP_201_CREATED)
def register(
    payload: WebRegisterIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> MeOut:
    """招待コードと表示名で登録し、セッションを発行する。"""
    register_limiter.check(client_ip(request))

    code = normalize_code(payload.invite_code)
    now = datetime.now(timezone.utc)
    invite = db.get(Invite, code)
    if invite is None or invite.revoked:
        raise HTTPException(status_code=400, detail="招待コードが正しくありません")
    if invite.expires_at is not None and invite.expires_at <= now:
        raise HTTPException(status_code=400, detail="招待コードの期限が切れています")
    if invite.max_uses is not None and invite.used_count >= invite.max_uses:
        raise HTTPException(status_code=400, detail="この招待コードは使用上限に達しています")

    # 最初に登録した人を運用者にする
    is_first = db.execute(select(func.count()).select_from(User)).scalar_one() == 0

    # Web 新規登録の選択だけを反映する。端末追加では設定を書き換えない。
    user = User(display_name=payload.display_name, is_admin=is_first,
                quiz_share_answers=payload.quiz_data_consent, quiz_data_consent=payload.quiz_data_consent)
    db.add(user)
    db.flush()

    # 運用者が初期選択にしたコースには、最初からチェックを入れる
    defaults = db.execute(
        select(Course.id).where(
            Course.is_default.is_(True), Course.is_hidden.is_(False), Course.is_active.is_(True)
        )
    ).scalars()
    for course_id in defaults:
        db.add(UserCourse(user_id=user.id, course_id=course_id))
    db.flush()
    # 今のQのコースにも最初からチェックを入れる（運用者が初期選択にしていなくても）
    auto_select_for_user(db, user, current_quarter_from_db(db, now))

    invite.used_count += 1
    _issue_session(db, user, response, request)
    logger.info("登録: user_id=%s admin=%s", user.id, user.is_admin)
    return build_me(db, user)


@router.post("/device-codes", response_model=DeviceCodeOut)
def create_device_code(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> DeviceCodeOut:
    """別の端末を追加するためのワンタイムコードを発行する（有効10分）。"""
    row = issue_device_code(db, user.id, DEVICE_CODE_TTL)
    db.commit()
    return DeviceCodeOut(code=row.code, expires_at=row.expires_at)


@router.post("/device-login", response_model=MeOut)
def device_login(
    payload: DeviceLoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> MeOut:
    """ワンタイムコードで別の端末からログインする。

    セッションは端末ごとに増えるので、前の端末もそのまま使える。
    """
    register_limiter.check(client_ip(request))

    now = datetime.now(timezone.utc)
    row = db.get(DeviceCode, normalize_code(payload.code))
    if row is None or row.expires_at <= now:
        raise HTTPException(status_code=400, detail="コードが正しくないか、期限が切れています")

    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="登録が見つかりません")

    db.delete(row)  # 1回だけ使える
    _issue_session(db, user, response, request)
    logger.info("端末追加コードでログインした: user_id=%s", user.id)
    return build_me(db, user)
