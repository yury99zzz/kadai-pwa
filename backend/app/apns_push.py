"""iOS ネイティブアプリへの通知（APNs、docs/ios_design.md 第3章）。

- 認証は .p8 鍵の ES256 署名トークン。APNs は HTTP/2 が必須
- 鍵の3つ（APNS_KEY_P8_BASE64・APNS_KEY_ID・APNS_TEAM_ID）が揃っていなければ何も送らない
- 鍵と端末トークンはログに出さない
"""

from __future__ import annotations

import base64
import json
import logging
import time
from datetime import datetime, timezone
from urllib.parse import unquote, urlsplit

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .bark_push import tag_to_bark_meta, web_url_to_kadai_url
from .config import get_settings
from .models import IosDevice

logger = logging.getLogger(__name__)

APNS_URL = "https://api.push.apple.com"
SEND_TIMEOUT_SEC = 10.0
# 署名トークンは 20〜60 分の間隔で作り直す決まり
_JWT_LIFETIME_SEC = 50 * 60
# NotificationHandler.reminderCategoryID と同じ値（長押しの「提出済み」など）
_REMINDER_CATEGORY = "ASSIGNMENT_REMINDER"

_jwt_cache: tuple[tuple[str, str, str], float, str] | None = None
_client: httpx.Client | None = None


def is_configured() -> bool:
    s = get_settings()
    return bool(s.apns_key_p8_base64 and s.apns_key_id and s.apns_team_id and s.apns_topic)


def push_target_filter():
    """iOS の端末のうち、サーバーから通知を送れるものの条件。"""
    bark = and_(
        IosDevice.bark_enabled.is_(True),
        IosDevice.bark_device_key_enc.is_not(None),
        IosDevice.bark_cipher_key_enc.is_not(None),
    )
    if not is_configured():
        return bark
    # ログアウトした端末（session_id が消えた行）には APNs を送らない
    return or_(bark, and_(IosDevice.apns_token.is_not(None), IosDevice.session_id.is_not(None)))


def ios_targets(db: Session, user_id: int) -> list[IosDevice]:
    """そのユーザーの、通知を送れる iOS 端末一覧。"""
    return list(
        db.execute(select(IosDevice).where(IosDevice.user_id == user_id, push_target_filter())).scalars()
    )


def uses_apns(device: IosDevice) -> bool:
    return bool(device.apns_token) and device.session_id is not None and is_configured()


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def provider_token(now: float | None = None) -> str:
    global _jwt_cache
    s = get_settings()
    current = time.time() if now is None else now
    key_id = (s.apns_key_p8_base64, s.apns_key_id, s.apns_team_id)
    if _jwt_cache and _jwt_cache[0] == key_id and 0 <= current - _jwt_cache[1] < _JWT_LIFETIME_SEC:
        return _jwt_cache[2]
    key = serialization.load_pem_private_key(base64.b64decode(s.apns_key_p8_base64), password=None)
    header = _b64url(json.dumps({"alg": "ES256", "kid": s.apns_key_id}).encode())
    claims = _b64url(json.dumps({"iss": s.apns_team_id, "iat": int(current)}).encode())
    signing_input = f"{header}.{claims}"
    r, sig_s = decode_dss_signature(key.sign(signing_input.encode("ascii"), ec.ECDSA(hashes.SHA256())))
    token = f"{signing_input}.{_b64url(r.to_bytes(32, 'big') + sig_s.to_bytes(32, 'big'))}"
    _jwt_cache = (key_id, current, token)
    return token


def _assignment_id(url: str) -> str | None:
    path = urlsplit(url or "").path
    if not path.startswith("/a/"):
        return None
    rest = path[3:].strip("/")
    return unquote(rest) if rest and "/" not in rest else None


def build_payload(*, title: str, body: str, url: str, tag: str, urgent: bool = False) -> dict[str, object]:
    group, level = tag_to_bark_meta(tag)
    # 締切のリマインドと新着の種類は、急ぐもの（締切まで1時間以内など）だけを集中モード中も出す
    if tag == "kadai" and not urgent:
        level = "active"
    aps: dict[str, object] = {
        "alert": {"title": title, "body": body},
        "sound": "default",
        "thread-id": group,
        "interruption-level": "time-sensitive" if level == "timeSensitive" else "active",
    }
    payload: dict[str, object] = {"aps": aps, "url": web_url_to_kadai_url(url)}
    assignment_id = _assignment_id(url)
    if assignment_id:
        payload["assignment_id"] = assignment_id
        aps["category"] = _REMINDER_CATEGORY
    return payload


def _post(url: str, *, headers: dict[str, str], content: bytes, timeout: float) -> httpx.Response:
    global _client
    if _client is None:
        _client = httpx.Client(http2=True)
    return _client.post(url, headers=headers, content=content, timeout=timeout)


def send_apns_one(
    device: IosDevice,
    *,
    title: str,
    body: str,
    url: str,
    tag: str,
    ttl: int,
    urgent: bool = False,
    http_post=None,
) -> tuple[bool, bool]:
    """1台に送る。(送れたか, 通知先を消したか) を返す。"""
    if not uses_apns(device):
        return False, False
    try:
        token = provider_token()
    except (ValueError, TypeError) as exc:
        logger.warning("APNs の鍵が読めません: %s", type(exc).__name__)
        return False, False
    headers = {
        "authorization": f"bearer {token}",
        "apns-topic": get_settings().apns_topic,
        "apns-push-type": "alert",
        "apns-priority": "10",
        "apns-expiration": str(int(time.time()) + max(60, ttl)),
    }
    content = json.dumps(
        build_payload(title=title, body=body, url=url, tag=tag, urgent=urgent),
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    try:
        res = (http_post or _post)(
            f"{APNS_URL}/3/device/{device.apns_token}", headers=headers, content=content, timeout=SEND_TIMEOUT_SEC
        )
    except httpx.HTTPError as exc:
        logger.warning("APNs の送信に失敗（接続）: ios_device_id=%s %s", device.id, type(exc).__name__)
        return False, False

    if res.status_code == 200:
        device.last_push_at = datetime.now(timezone.utc)
        return True, False
    try:
        data = res.json()
        reason = str(data.get("reason", "")) if isinstance(data, dict) else ""
    except ValueError:
        reason = ""
    if res.status_code == 410 or reason in ("BadDeviceToken", "DeviceTokenNotForTopic"):
        logger.info("無効な APNs 通知先を削除: ios_device_id=%s reason=%s", device.id, reason)
        device.apns_token = None
        return False, True
    logger.warning("APNs の送信に失敗: ios_device_id=%s status=%s reason=%s", device.id, res.status_code, reason)
    return False, False
