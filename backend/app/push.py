"""Web Push の送信（spec「通知仕様」のプッシュ通知の送り方）。

- 1人が複数の端末を登録していたら、全端末に送る
- 404 または 410 が返った通知先は削除する
- TTL の既定は1時間。締切のリマインドなどは、役に立つ間（次の段階か締切まで）を呼び出し側が渡す
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from pywebpush import WebPushException, webpush
from requests.exceptions import RequestException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import apns_push
from .canvas.token_crypto import decrypt_token, encrypt_token, is_available
from .security import hash_token
from .config import get_settings
from .jobs.state import PUSH_FAILED_PREFIX
from .models import PushSubscription, SyncState

logger = logging.getLogger(__name__)

DEFAULT_TTL_SEC = 3600  # 1時間
MAX_TTL_SEC = 24 * 3600  # 長くても1日。古い通知が後から届かないように
SEND_TIMEOUT_SEC = 10  # 1つの送り先を待つ上限

# 通知の種類（端末の上で、同じ種類の通知だけが置き換わる）
TAG_REMINDER = "kadai"  # 締切のリマインド・新しい課題・公開
TAG_FEEDBACK = "kadai-feedback"  # 採点・コメント・再提出の依頼
TAG_SCHEDULED = "kadai-scheduled"  # 予約提出の結果
TAG_LINK = "kadai-link"  # Canvas連携が切れた・期限が近い
TAG_TIMETABLE = "kadai-timetable"  # 教室・曜日時限の変更
TAG_ADMIN = "kadai-admin"  # 運用者への警告
TAG_CALENDAR = "kadai-calendar"  # カレンダーの予定に入れられた
TAG_TEST = "kadai-test"  # テスト通知


def _vapid_claims() -> dict[str, str]:
    subject = get_settings().vapid_subject or "mailto:admin@example.com"
    return {"sub": subject}


def encrypt_pending_subscriptions(session_factory, key: str) -> None:
    """鍵なしで移行した環境では、鍵を設定した後の起動時に既存分を保護する。"""
    if not is_available(key):
        return
    with session_factory() as db:
        for sub in db.scalars(select(PushSubscription).where(PushSubscription.auth_digest.is_(None))):
            sub.auth_digest = hash_token(sub.auth)
            sub.auth = encrypt_token(sub.auth, key)
        db.commit()


def send_one(
    db: Session,
    subscription: PushSubscription,
    payload: dict[str, object],
    *,
    ttl: int = DEFAULT_TTL_SEC,
    urgent: bool = False,
) -> bool:
    """1つの通知先に送る。送れたら True。

    通知先が無効（404/410）なら削除して False を返す。
    """
    settings = get_settings()
    try:
        webpush(
            subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {
                    "p256dh": subscription.p256dh,
                    "auth": decrypt_token(subscription.auth, settings.canvas_token_key),
                },
            },
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=settings.vapid_private_key,
            vapid_claims=_vapid_claims(),
            ttl=ttl,
            # 締切が近い通知は、省電力中の端末にもすぐ届けてもらう
            headers={"Urgency": "high"} if urgent else {},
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
    except Exception as e:  # noqa: BLE001 - 壊れた鍵など。1台のせいでほかの端末・ほかの人を止めない
        logger.warning("通知の送信に失敗（想定外）: id=%s %s", subscription.id, type(e).__name__)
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
    tag: str = TAG_REMINDER,
    due_at: datetime | None = None,
    urgent: bool = False,
) -> tuple[int, int]:
    """その人の全端末に送る。(送れた数, 削除した通知先の数) を返す。

    tag が同じ通知は、端末の上で新しいものが前のものを置き換える。種類ごとに分けて、
    「採点されました」などが後から来た締切のリマインドで消えないようにする。
    """
    subs = db.execute(
        select(PushSubscription).where(PushSubscription.user_id == user_id)
    ).scalars().all()
    ios_devs = apns_push.ios_targets(db, user_id)
    suppress_web_push = any(d.mute_web_push for d in ios_devs)

    payload: dict[str, object] = {"title": title, "body": body, "url": url, "tag": tag}
    if due_at is not None:
        # 遅れて届いた時に、端末の側で「あと○時間」を書き直すため
        payload["due_at"] = due_at.astimezone(timezone.utc).isoformat()
    sent = 0
    removed = 0
    if not suppress_web_push:
        for sub in subs:
            if send_one(db, sub, payload, ttl=ttl, urgent=urgent):
                sent += 1
            else:
                # 削除された場合は expunge されているので、消えたかどうかで数える
                if sub in db.deleted:
                    removed += 1

    for dev in ios_devs:
        try:
            ok, disabled = apns_push.send_apns_one(
                dev, title=title, body=body, url=url, tag=tag, ttl=ttl, urgent=urgent
            )
        except Exception as e:  # noqa: BLE001 - 1台のせいでほかの人の通知を止めない
            logger.warning("iOS への送信に失敗（想定外）: id=%s %s", dev.id, type(e).__name__)
            continue
        if ok:
            sent += 1
        elif disabled:
            removed += 1

    # 管理画面の「直近の通知を送れませんでした」に使う。送れたら消す
    if subs or ios_devs:
        key = f"{PUSH_FAILED_PREFIX}{user_id}"
        row = db.get(SyncState, key)
        if sent:
            if row is not None:
                db.delete(row)
        else:
            if row is None:
                db.add(SyncState(key=key, value=datetime.now(timezone.utc).isoformat()))
            else:
                row.value = datetime.now(timezone.utc).isoformat()

    db.commit()
    return sent, removed
