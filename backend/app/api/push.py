"""通知の送り先の登録と、テスト通知（spec「API設計」）。

実際の送信は app/push.py が行う。VAPID 鍵が未設定なら 503 を返す。
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..canvas.token_crypto import encrypt_token, is_available
from ..security import hash_token
from ..config import get_settings
from ..db import get_db
from ..models import PushSubscription, User, UserSession
from ..push import TAG_TEST, send_to_user
from ..schemas import PushSubscriptionDeleteIn, PushSubscriptionIn
from .deps import get_current_user, get_current_user_and_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/push", tags=["push"])


@router.get("/vapid-public-key")
def vapid_public_key() -> dict[str, str]:
    key = get_settings().vapid_public_key
    if not key:
        raise HTTPException(status_code=503, detail="通知の設定がまだできていません")
    return {"public_key": key}


@router.post("/subscriptions", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def add_subscription(
    payload: PushSubscriptionIn,
    db: Session = Depends(get_db),
    auth: tuple[User, UserSession] = Depends(get_current_user_and_session),
) -> None:
    """通知の送り先を登録する。同じブラウザの購読鍵が一致するときだけ持ち主を付け替える。"""
    user, session_row = auth
    key = get_settings().canvas_token_key
    if not is_available(key):
        raise HTTPException(503, "通知の暗号化鍵が未設定です")
    encrypted = encrypt_token(payload.auth, key)
    digest = hash_token(payload.auth)
    existing = db.execute(
        select(PushSubscription).where(PushSubscription.endpoint == payload.endpoint)
    ).scalar_one_or_none()
    if existing is not None:
        if existing.user_id != user.id and (
            existing.p256dh != payload.p256dh or existing.auth_digest != digest
        ):
            raise HTTPException(409, "通知の購読を解除してから、もう一度登録してください")
        existing.user_id = user.id
        existing.p256dh = payload.p256dh
        existing.auth = encrypted
        existing.auth_digest = digest
        existing.user_agent = payload.user_agent
        existing.session_id = session_row.id
    else:
        db.add(
            PushSubscription(
                user_id=user.id,
                endpoint=payload.endpoint,
                p256dh=payload.p256dh,
                auth=encrypted,
                auth_digest=digest,
                user_agent=payload.user_agent,
                session_id=session_row.id,
            )
        )
    db.commit()


@router.delete("/subscriptions", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_subscription(
    payload: PushSubscriptionDeleteIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    """自分の通知先だけ削除できる。"""
    row = db.execute(
        select(PushSubscription).where(
            PushSubscription.endpoint == payload.endpoint,
            PushSubscription.user_id == user.id,
        )
    ).scalar_one_or_none()
    if row is not None:
        db.delete(row)
        db.commit()


@router.post("/test")
def test_push(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> dict[str, int]:
    """自分の全端末にテスト通知を送る。"""
    settings = get_settings()
    if not settings.vapid_private_key or not settings.vapid_public_key:
        raise HTTPException(status_code=503, detail="通知の設定がまだできていません")

    sent, removed = send_to_user(
        db,
        user.id,
        title="テスト通知",
        body="通知はこの形で届きます。",
        url="/",
        tag=TAG_TEST,
    )
    if sent == 0:
        raise HTTPException(status_code=400, detail="この端末で通知を許可してください")
    return {"sent": sent, "removed": removed}
