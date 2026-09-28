"""API 共通の依存性。すべてのAPIで「自分のデータか」を確認する。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import User, UserSession
from ..security import SESSION_COOKIE, hash_token


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Cookie のセッショントークンから本人を特定する。"""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登録が必要です")

    row = db.execute(
        select(UserSession).where(UserSession.token_hash == hash_token(token))
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登録が必要です")

    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登録が必要です")

    now = datetime.now(timezone.utc)
    row.last_seen_at = now
    user.last_seen_at = now
    db.commit()
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """運用者だけに許可する（spec「セキュリティ・プライバシー」）。"""
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="権限がありません")
    return user
