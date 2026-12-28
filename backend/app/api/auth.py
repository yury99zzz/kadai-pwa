"""登録と端末の追加（spec「利用開始フロー」「API設計」）。

パスワードはなく、Canvasトークンと表示名だけで登録する。別の端末は、設定画面で発行する
ワンタイムコード（有効10分）で同じアカウントにログインする。
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..jobs.token_expiry import set_link_expiry
from ..db import get_db
from ..models import CanvasLink, DeviceCode, SyncState, User, UserSession
from ..schemas import DeviceCodeOut, DeviceLoginIn, MeOut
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
from . import canvas_link
from .deps import get_current_user
from .me import build_me

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["auth"])

DEVICE_CODE_TTL = timedelta(minutes=10)
# 運用者が、ログインが外れたメンバーのために発行するコード。本人に伝える時間が要るので長め
ADMIN_DEVICE_CODE_TTL = timedelta(hours=24)


def cleanup_device_codes(session_factory) -> None:
    with session_factory() as db:
        db.execute(delete(DeviceCode).where(DeviceCode.expires_at <= datetime.now(timezone.utc)))
        db.commit()


def issue_device_code(db: Session, user_id: int, ttl: timedelta) -> DeviceCodeOut:
    """その人のワンタイムコードを作り直す（前のコードは消す）。commit は呼び出し側で行う。"""
    for old in db.execute(select(DeviceCode).where(DeviceCode.user_id == user_id)).scalars():
        db.delete(old)
    code = new_code()
    while db.get(DeviceCode, hash_token(code)) is not None:
        code = new_code()
    row = DeviceCode(code=hash_token(code), user_id=user_id, expires_at=datetime.now(timezone.utc) + ttl)
    db.add(row)
    return DeviceCodeOut(code=code, expires_at=row.expires_at)


def consume_device_code(db: Session, code: str) -> User:
    """両端末から同時に使っても、削除に成功した一方だけにセッションを発行する。"""
    user_id = db.scalar(
        delete(DeviceCode).where(
            DeviceCode.code == hash_token(normalize_code(code)),
            DeviceCode.expires_at > datetime.now(timezone.utc),
        ).returning(DeviceCode.user_id).execution_options(synchronize_session=False)
    )
    user = db.get(User, user_id) if user_id is not None else None
    if user is None:
        raise HTTPException(400, "コードが正しくないか、期限が切れています")
    return user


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


async def register_account(request: Request, db: Session, *, is_ios: bool) -> tuple[MeOut, str]:
    register_limiter.check(client_ip(request))
    try:
        body = await request.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and "invite_code" in body:
        raise HTTPException(400, "登録方法が変わりました。アプリを更新してください")
    name = body.get("display_name") if isinstance(body, dict) else None
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 32:
        raise HTTPException(400, "表示名を1〜32文字で入力してください")
    canvas_id, encrypted, known, expiry = await canvas_link.verify_canvas(request)

    def save() -> tuple[MeOut, str]:
        try:
            first = canvas_link.lock_identity(db, canvas_id)
            # 退会前の同期やメモリ上のキャッシュを別人が引き継がないようIDを再利用しない。
            marker = db.get(SyncState, "registration_started")
            uid = max(int(marker.value), db.scalar(select(func.max(User.id))) or 0) + 1
            marker.value = str(uid)
            user = User(id=uid, display_name=name.strip(), is_admin=first)
            db.add(user)
            db.flush()
            now = datetime.now(timezone.utc)
            link = CanvasLink(user_id=user.id, canvas_user_id=canvas_id, token_enc=encrypted,
                              auth_kind="token", status="ok", linked_at=now)
            if known:
                set_link_expiry(link, expiry, now)
            token = new_session_token()
            db.add(link)
            canvas_link.remember_identity(db, user.id, canvas_id)
            db.add(UserSession(user_id=user.id, token_hash=hash_token(token), is_ios=is_ios,
                               user_agent=request.headers.get("User-Agent")))
            db.flush()
            me = build_me(db, user)
            db.commit()
            return me, token
        except Exception:
            db.rollback()
            raise

    me, token = await run_in_threadpool(save)
    canvas_link.start_initial_sync(request, me.id)
    return me, token


@router.post("/register", response_model=MeOut, status_code=status.HTTP_201_CREATED)
async def register(request: Request, response: Response, db: Session = Depends(get_db)) -> MeOut:
    me, token = await register_account(request, db, is_ios=False)
    set_session_cookie(response, token, secure=cookie_secure())
    return me


@router.post("/device-codes", response_model=DeviceCodeOut)
def create_device_code(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> DeviceCodeOut:
    """別の端末を追加するためのワンタイムコードを発行する（有効10分）。"""
    issued = issue_device_code(db, user.id, DEVICE_CODE_TTL)
    db.commit()
    return issued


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

    user = consume_device_code(db, payload.code)
    _issue_session(db, user, response, request)
    logger.info("端末追加コードでログインした: user_id=%s", user.id)
    return build_me(db, user)
