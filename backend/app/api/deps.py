"""API 共通の依存性。すべてのAPIで「自分のデータか」を確認する。"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ..canvas.token_crypto import is_available
from ..config import get_settings
from ..db import get_db
from ..models import CanvasLink, User, UserSession
from ..security import SESSION_COOKIE, hash_token

logger = logging.getLogger(__name__)

# 「最後に開いた」を書き直す間隔。これより新しければ書かない
LAST_SEEN_WRITE_INTERVAL = timedelta(minutes=10)


# これより長く使っていない端末のログインは無効にする（Cookie の期限と同じ1年）
SESSION_IDLE_MAX = timedelta(days=365)


def _log_unauthorized(reason: str, request: Request) -> None:
    ua = (request.headers.get("user-agent") or "")[:80]
    logger.info("未ログイン（%s）: %s %s", reason, request.url.path, ua)


def bearer_token(request: Request) -> str | None:
    """Authorization ヘッダーから iOS の端末トークンを取り出す。"""
    auth = request.headers.get("Authorization")
    if auth:
        scheme, _, value = auth.strip().partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            return value.strip()
    return None


def _extract_session_token(request: Request) -> str | None:
    return bearer_token(request) or request.cookies.get(SESSION_COOKIE)


def get_current_user_and_session(
    request: Request, db: Session = Depends(get_db)
) -> tuple[User, UserSession]:
    """Bearer または Cookie のセッショントークンから (本人, セッション行) を特定する。"""
    token = _extract_session_token(request)
    if not token:
        # 端末がトークン / Cookie を持っていない（初めて・消された）。ログインが外れたと言われた時の切り分け用
        _log_unauthorized("cookie なし", request)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登録が必要です")

    row = db.execute(
        select(UserSession).where(UserSession.token_hash == hash_token(token))
    ).scalar_one_or_none()
    if row is None:
        # トークンはあるのにサーバーにセッションがない（サーバー側で消えた）
        _log_unauthorized("セッションが見つからない（サーバー側にない）", request)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登録が必要です")

    if datetime.now(timezone.utc) - (row.last_seen_at or row.created_at) > SESSION_IDLE_MAX:
        _log_unauthorized("長く使っていない", request)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登録が必要です")

    user = db.get(User, row.user_id)
    if user is None:
        _log_unauthorized("セッションの持ち主がいない", request)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="登録が必要です")

    # 「最後に開いた」は目安なので、古くなった時だけ書く。毎回書くと、一覧を読むだけのAPIも
    # DB の書き込みの錠を待つことになり、取得ジョブが Canvas を待っている間（錠を持ったまま）に
    # busy_timeout（5秒）を超えて 500 になる
    now = datetime.now(timezone.utc)
    if (
        row.last_seen_at is None
        or user.last_seen_at is None
        or now - row.last_seen_at >= LAST_SEEN_WRITE_INTERVAL
        or now - user.last_seen_at >= LAST_SEEN_WRITE_INTERVAL
    ):
        row.last_seen_at = now
        user.last_seen_at = now
        try:
            db.commit()
        except OperationalError:
            # 錠を取れなかった。目安の時刻のために本来の処理を失敗させない（次の機会に書く）
            db.rollback()
            logger.info("last_seen_at を書けなかった（DB が混んでいる）: user_id=%s", user.id)
    return user, row


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """Bearer または Cookie のセッショントークンから本人を特定する。"""
    return get_current_user_and_session(request, db)[0]


def needs_canvas_link(db: Session, user: User) -> bool:
    """Canvas と連携するまで使えない人か（spec「Canvas連携は必須」）。

    運用者は .env のトークンで取得するので対象外。連携の機能が無効なサーバーでは求めない。
    連携が切れた人（status=invalid）は、記録があるので対象にしない（つなぎ直しは画面で案内する）。
    """
    settings = get_settings()
    if user.is_admin or not settings.canvas_base_url or not is_available(settings.canvas_token_key):
        return False
    return db.get(CanvasLink, user.id) is None


def require_canvas_link(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    """Canvas と連携した人（と運用者）だけに許可する。"""
    if needs_canvas_link(db, user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Canvasと連携すると使えます"
        )


def require_admin(user: User = Depends(get_current_user)) -> User:
    """運用者だけに許可する（spec「セキュリティ・プライバシー」）。"""
    if not user.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="権限がありません")
    return user
