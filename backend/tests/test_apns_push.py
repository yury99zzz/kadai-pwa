"""APNs（ネイティブアプリへの通知）。実際の Apple には送らない。"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from sqlalchemy.orm import Session

from app import apns_push
from app.config import get_settings
from app.models import IosDevice, User, UserSession
from app.push import send_to_user

TOKEN = "ab" * 32


@pytest.fixture
def key(monkeypatch: pytest.MonkeyPatch):
    private = ec.generate_private_key(ec.SECP256R1())
    pem = private.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    monkeypatch.setenv("APNS_KEY_P8_BASE64", base64.b64encode(pem).decode("ascii"))
    monkeypatch.setenv("APNS_KEY_ID", "KEYID12345")
    monkeypatch.setenv("APNS_TEAM_ID", "TEAMID1234")
    get_settings.cache_clear()
    yield private
    get_settings.cache_clear()


class _Res:
    def __init__(self, status: int, reason: str = "") -> None:
        self.status_code = status
        self._reason = reason

    def json(self) -> dict[str, str]:
        return {"reason": self._reason}


def _device(db: Session) -> IosDevice:
    now = datetime.now(timezone.utc)
    user = User(display_name="そういち")
    db.add(user)
    db.flush()
    session = UserSession(user_id=user.id, token_hash="h" * 64, created_at=now, last_seen_at=now)
    db.add(session)
    db.flush()
    dev = IosDevice(user_id=user.id, session_id=session.id, apns_token=TOKEN, created_at=now)
    db.add(dev)
    db.commit()
    return dev


def _part(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def test_provider_token_is_signed_with_the_key(key) -> None:
    header, claims, signature = apns_push.provider_token(now=1_000_000).split(".")
    assert json.loads(_part(header)) == {"alg": "ES256", "kid": "KEYID12345"}
    assert json.loads(_part(claims)) == {"iss": "TEAMID1234", "iat": 1_000_000}
    raw = _part(signature)
    der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
    key.public_key().verify(der, f"{header}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))


def test_send_uses_alert_headers_and_reminder_category(db: Session, key) -> None:
    dev = _device(db)
    calls = []

    def post(url, *, headers, content, timeout):
        calls.append((url, headers, json.loads(content)))
        return _Res(200)

    ok, removed = apns_push.send_apns_one(
        dev, title="あと3時間", body="構造力学", url="/a/assignment%3A5", tag="kadai", ttl=3600, http_post=post
    )
    assert (ok, removed) == (True, False)
    url, headers, payload = calls[0]
    assert url == f"https://api.push.apple.com/3/device/{TOKEN}"
    assert headers["apns-topic"] == "com.yury99zzz.kadai"
    assert headers["apns-push-type"] == "alert"
    assert payload["assignment_id"] == "assignment:5"
    assert payload["aps"]["category"] == "ASSIGNMENT_REMINDER"
    assert payload["url"].startswith("kadai://assignment/")


def test_reminder_breaks_focus_only_when_urgent() -> None:
    def level(tag: str, urgent: bool) -> object:
        payload = apns_push.build_payload(title="t", body="b", url="/", tag=tag, urgent=urgent)
        return payload["aps"]["interruption-level"]  # type: ignore[index]

    assert level("kadai", False) == "active"
    assert level("kadai", True) == "time-sensitive"


def test_dead_token_is_removed(db: Session, key) -> None:
    dev = _device(db)
    ok, removed = apns_push.send_apns_one(
        dev, title="t", body="b", url="/", tag="kadai", ttl=60,
        http_post=lambda *a, **k: _Res(410, "Unregistered"),
    )
    assert (ok, removed) == (False, True)
    assert dev.apns_token is None


def test_send_to_user_reaches_the_native_app(db: Session, key, monkeypatch: pytest.MonkeyPatch) -> None:
    dev = _device(db)
    sent = []
    monkeypatch.setattr(apns_push, "_post", lambda url, **k: sent.append(url) or _Res(200))
    assert send_to_user(db, dev.user_id, title="t", body="b") == (1, 0)
    assert len(sent) == 1


def test_without_key_nothing_is_a_target(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APNS_KEY_P8_BASE64", "")
    get_settings.cache_clear()
    dev = _device(db)
    assert apns_push.ios_targets(db, dev.user_id) == []
    get_settings.cache_clear()
