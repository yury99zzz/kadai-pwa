"""Web Push の送信（spec「通知仕様」のプッシュ通知の送り方）。

- 1人が複数の端末を登録していたら、全端末に送る
- 404 または 410 が返った通知先は削除する
- リマインドの TTL は1時間。それ以上オフラインの端末には届けない
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from pywebpush import WebPushException, webpush
from requests.exceptions import RequestException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import PushSubscription

logger = logging.getLogger(__name__)

DEFAULT_TTL_SEC = 3600  # 1時間
SEND_TIMEOUT_SEC = 10  # 1つの送り先を待つ上限


def _vapid_claims() -> dict[str, str]:
    subject = get_settings().vapid_subject or "mailto:admin@example.com"
    return {"sub": subject}


def send_one(
    db: Session,
    subscription: PushSubscription,
    payload: dict[str, object],
    *,
    ttl: int = DEFAULT_TTL_SEC,
) -> bool:
    """1つの通知先に送る。送れたら True。

    通知先が無効（404/410）なら削除して False を返す。
    """
    settings = get_settings()
    try:
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
            },
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=settings.vapid_private_key,
            vapid_claims=_vapid_claims(),
            ttl=ttl,
            # 既定は無期限に待つ。送り先が応答しないと通知判定が錠を持ったまま止まり、
            # 全員の通知と取得ジョブが止まってしまう
            timeout=SEND_TIMEOUT_SEC,
        )
    except RequestException as e:
        # タイムアウト・接続の失敗。通知先は消さず、次の判定で送り直す
        logger.warning("通知の送信に失敗（接続）: id=%s %s", subscription.id, type(e).__name__)
        return False
    except WebPushException as e:
        code = e.response.status_code if e.response is not None else None
        if code in (404, 410):
            logger.info("無効な通知先を削除: id=%s code=%s", subscription.id, code)
            db.delete(subscription)
            return False
        logger.warning("通知の送信に失敗: id=%s code=%s %s", subscription.id, code, e)
        return False
    subscription.last_success_at = datetime.now(timezone.utc)
    return True


def send_to_user(
    db: Session,
    user_id: int,
    *,
    title: str,
    body: str,
    url: str = "/",
    ttl: int = DEFAULT_TTL_SEC,
) -> tuple[int, int]:
    """その人の全端末に送る。(送れた数, 削除した通知先の数) を返す。"""
    subs = db.execute(
        select(PushSubscription).where(PushSubscription.user_id == user_id)
    ).scalars().all()

    payload = {"title": title, "body": body, "url": url}
    sent = 0
    removed = 0
    for sub in subs:
        if send_one(db, sub, payload, ttl=ttl):
            sent += 1
        else:
            # 削除された場合は expunge されているので、消えたかどうかで数える
            if sub in db.deleted:
                removed += 1
    db.commit()
    return sent, removed
