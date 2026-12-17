"""iOS Bark アプリ向けの E2EE (AES-256-CBC + PKCS#7) 暗号化プッシュ送信（docs/ios_design.md 第3章）。

- 送信先は Docker 内部ネットワークの bark-server（BARK_INTERNAL_URL、既定 http://bark:8080）
- タイトル・本文・ディープリンク URL はすべて端末固有の32文字 ASCII 共通鍵で暗号化してから送る
- 秘密鍵や device_key の平文はログ・エラー文に一切出さない
"""

from __future__ import annotations

import base64
import json
import logging
import secrets
import string
from datetime import datetime, timezone
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from sqlalchemy import select
from sqlalchemy.orm import Session

from .canvas.token_crypto import TokenCryptoUnavailable, TokenDecryptError, decrypt_token
from .config import get_settings
from .models import IosDevice

logger = logging.getLogger(__name__)

SEND_TIMEOUT_SEC = 10.0
_ALNUM = string.ascii_letters + string.digits

# 既存の tag -> (Bark group, APNs interruption level)
_TAG_META: dict[str, tuple[str, str]] = {
    "kadai": ("kadai-reminder", "timeSensitive"),
    "kadai-scheduled": ("kadai-scheduled", "timeSensitive"),
    "kadai-timetable": ("kadai-timetable", "timeSensitive"),
    "kadai-admin": ("kadai-admin", "timeSensitive"),
    "kadai-feedback": ("kadai-feedback", "active"),
    "kadai-link": ("kadai-link", "active"),
    "kadai-calendar": ("kadai-calendar", "active"),
    "kadai-patch": ("kadai-patch", "active"),
    "kadai-test": ("kadai-test", "active"),
}


def generate_bark_cipher_key() -> str:
    """32文字 ASCII（32バイト）の AES-256 共通鍵を生成する。"""
    return "".join(secrets.choice(_ALNUM) for _ in range(32))


def is_valid_bark_cipher_key(key: str) -> bool:
    """AES-256 用の印字可能 ASCII 32文字（32バイト）であるか確認する。"""
    return len(key) == 32 and key.isascii() and all(0x21 <= ord(ch) <= 0x7E for ch in key)


def encrypt_bark_payload(
    inner: dict[str, object], key_32: str, iv_16: str | None = None
) -> tuple[str, str]:
    """Bark E2EE (AES-256-CBC + PKCS#7) で暗号化し、(ciphertext_b64, iv_str) を返す。"""
    if not is_valid_bark_cipher_key(key_32):
        raise ValueError("Bark 暗号鍵は32文字の印字可能 ASCII である必要があります")
    key_bytes = key_32.encode("ascii")

    iv_str = iv_16 if iv_16 is not None else "".join(secrets.choice(_ALNUM) for _ in range(16))
    if len(iv_str) != 16 or not iv_str.isascii():
        raise ValueError("Bark IV は16文字の ASCII である必要があります")
    iv_bytes = iv_str.encode("ascii")

    plaintext = json.dumps(inner, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plaintext) + padder.finalize()

    cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes))
    encryptor = cipher.encryptor()
    ct = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(ct).decode("ascii"), iv_str


def decrypt_bark_payload(ciphertext_b64: str, key_32: str, iv_16: str) -> dict[str, object]:
    """暗号化された Bark ペイロードを復号する（単体テスト・整合確認用）。"""
    key_bytes = key_32.encode("ascii")
    iv_bytes = iv_16.encode("ascii")
    ct = base64.b64decode(ciphertext_b64.encode("ascii"))

    cipher = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes))
    decryptor = cipher.decryptor()
    padded = decryptor.update(ct) + decryptor.finalize()

    unpadder = padding.PKCS7(128).unpadder()
    plaintext = unpadder.update(padded) + unpadder.finalize()
    loaded = json.loads(plaintext.decode("utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError("復号結果が辞書ではありません")
    return loaded


def web_url_to_kadai_url(url: str) -> str:
    """PWA 用の相対パス URL を iOS アプリの kadai:// カスタム URL スキームへ変換する。"""
    raw = (url or "/").strip()
    if raw.startswith("kadai://"):
        return raw

    parts = urlsplit(raw)
    path = parts.path or "/"
    query = f"?{parts.query}" if parts.query else ""

    if path == "/" or path == "":
        return f"kadai://home{query}"

    if path.startswith("/a/"):
        rest = path[3:].strip("/")
        if rest.endswith("/take"):
            aid = rest[:-5]
            return f"kadai://quiz/{aid}{query}"
        return f"kadai://assignment/{rest}{query}"

    if path == "/patch-notes":
        if parts.fragment:
            sep = "&" if query else "?"
            return f"kadai://patch-notes{query}{sep}id={parts.fragment}"
        return f"kadai://patch-notes{query}"

    known_roots = ("calendar", "timetable", "materials", "courses", "syllabus", "notices", "settings", "admin", "menu")
    stripped = path.lstrip("/")
    for root in known_roots:
        if stripped == root or stripped.startswith(f"{root}/"):
            return f"kadai://{stripped}{query}"

    return f"kadai://home{query}"


def tag_to_bark_meta(tag: str) -> tuple[str, str]:
    """通知 tag から (group, level) を返す。"""
    return _TAG_META.get(tag, ("kadai-reminder", "active"))


def active_ios_devices(db: Session, user_id: int) -> list[IosDevice]:
    """そのユーザーの Bark 送信可能な iOS 端末一覧を返す。"""
    return list(
        db.execute(
            select(IosDevice).where(
                IosDevice.user_id == user_id,
                IosDevice.bark_enabled.is_(True),
                IosDevice.bark_device_key_enc.is_not(None),
                IosDevice.bark_cipher_key_enc.is_not(None),
            )
        ).scalars()
    )


def send_bark_one(
    db: Session,
    device: IosDevice,
    *,
    title: str,
    body: str,
    url: str = "/",
    tag: str = "kadai",
    http_post: object | None = None,
) -> tuple[bool, bool]:
    """1台の iOS デバイスへ Bark E2EE プッシュを送る。(成功したか, 無効化したか) を返す。"""
    settings = get_settings()
    bark_base = (settings.bark_internal_url or "").strip().rstrip("/")
    if not bark_base:
        return False, False

    if not device.bark_device_key_enc or not device.bark_cipher_key_enc:
        device.bark_enabled = False
        return False, True

    try:
        device_key = decrypt_token(device.bark_device_key_enc, settings.canvas_token_key)
        cipher_key = decrypt_token(device.bark_cipher_key_enc, settings.canvas_token_key)
    except (TokenDecryptError, TokenCryptoUnavailable):
        logger.warning("Bark 鍵を復号できないため無効化: ios_device_id=%s", device.id)
        device.bark_enabled = False
        return False, True

    group, level = tag_to_bark_meta(tag)
    inner_payload: dict[str, object] = {
        "title": title,
        "body": body,
        "url": web_url_to_kadai_url(url),
        "group": group,
        "level": level,
        "sound": "default",
    }
    try:
        ciphertext, iv = encrypt_bark_payload(inner_payload, cipher_key)
    except ValueError:
        logger.warning("Bark 暗号鍵の形式が不正なため無効化: ios_device_id=%s", device.id)
        device.bark_enabled = False
        return False, True

    outer_body = {
        "device_key": device_key,
        "ciphertext": ciphertext,
        "iv": iv,
        "level": level,
    }
    endpoint = f"{bark_base}/push"

    try:
        if callable(http_post):
            res = http_post(endpoint, json=outer_body, timeout=SEND_TIMEOUT_SEC)
        else:
            res = httpx.post(endpoint, json=outer_body, timeout=SEND_TIMEOUT_SEC)
    except httpx.HTTPError as exc:
        logger.warning("Bark 通知の送信に失敗（接続）: ios_device_id=%s %s", device.id, type(exc).__name__)
        return False, False

    status_code = res.status_code
    resp_code: int | None = None
    try:
        data = res.json()
        if isinstance(data, dict) and isinstance(data.get("code"), int):
            resp_code = data["code"]
    except ValueError:
        pass

    if status_code == 200 and (resp_code is None or resp_code == 200):
        device.last_push_at = datetime.now(timezone.utc)
        return True, False

    if status_code in (400, 404, 410) or resp_code in (400, 404, 410):
        # device_key が bark-server に未登録または APNs 側で失効している恒久エラー
        logger.info("無効な Bark 通知先を無効化: ios_device_id=%s status=%s", device.id, status_code)
        device.bark_enabled = False
        return False, True

    logger.warning("Bark 通知の送信に失敗: ios_device_id=%s status=%s", device.id, status_code)
    return False, False
