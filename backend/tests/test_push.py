"""プッシュ通知の送信（spec「通知仕様」のプッシュ通知の送り方）。

本物の FCM は使わず、ローカルに立てた擬似プッシュサーバーへ送って中身を確かめる。
  - 1人の全端末に送ること
  - VAPID 付きで暗号化された本文が届くこと
  - TTL が指定されること
  - 404 / 410 の送り先は削除されること
"""

from __future__ import annotations

import base64
import os
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import PushSubscription, User
from app.push import TAG_FEEDBACK, TAG_REMINDER, send_to_user

# 受け取ったリクエストを貯める
received: list[dict] = []
# endpoint の末尾で返すステータスを決める
STATUS_BY_PATH = {"/ok": 201, "/gone": 410, "/missing": 404, "/error": 500}
# /slow はこの秒数だけ応答を待たせる
SLOW_SEC = 1.5


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        received.append(
            {
                "path": self.path,
                "headers": dict(self.headers),
                "body": body,
            }
        )
        if self.path == "/slow":
            time.sleep(SLOW_SEC)  # 応答しない送り先のふり
        self.send_response(STATUS_BY_PATH.get(self.path, 201))
        self.end_headers()

    def log_message(self, *_args: object) -> None:
        pass  # テスト出力を汚さない


@pytest.fixture(scope="module")
def push_server() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture(autouse=True)
def _vapid_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """.env を使わず、このテスト用の VAPID 鍵を使わせる。

    秘密鍵は raw 32バイトの base64url（Web Push の標準形式）。
    """
    key = ec.generate_private_key(ec.SECP256R1())
    private_raw = key.private_numbers().private_value.to_bytes(32, "big")
    public_raw = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    b64 = lambda raw: base64.urlsafe_b64encode(raw).decode().rstrip("=")  # noqa: E731

    from cryptography.fernet import Fernet
    settings = Settings(
        canvas_token_key=Fernet.generate_key().decode(),
        vapid_private_key=b64(private_raw),
        vapid_public_key=b64(public_raw),
        vapid_subject="mailto:test@example.com",
    )
    monkeypatch.setattr("app.push.get_settings", lambda: settings)
    received.clear()
    yield


def _client_keys() -> tuple[str, str]:
    """ブラウザが作る p256dh と auth に相当するもの。"""
    key = ec.generate_private_key(ec.SECP256R1())
    p256dh = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    auth = os.urandom(16)
    b64 = lambda raw: base64.urlsafe_b64encode(raw).decode().rstrip("=")  # noqa: E731
    return b64(p256dh), b64(auth)


def _add_user_with_subs(db: Session, endpoints: list[str]) -> User:
    from app.canvas.token_crypto import encrypt_token
    from app.push import get_settings
    user = User(display_name="そういち")
    db.add(user)
    db.flush()
    for endpoint in endpoints:
        p256dh, auth = _client_keys()
        db.add(
            PushSubscription(user_id=user.id, endpoint=endpoint, p256dh=p256dh, auth=encrypt_token(auth, get_settings().canvas_token_key))
        )
    db.flush()
    return user


def test_全端末に送る(db: Session, push_server: str) -> None:
    user = _add_user_with_subs(db, [f"{push_server}/ok", f"{push_server}/ok?2"])

    sent, removed = send_to_user(db, user.id, title="締切が近い課題が3件", body="本文", url="/")

    assert (sent, removed) == (2, 0)
    assert len(received) == 2


def test_VAPIDと暗号化と_TTL(db: Session, push_server: str) -> None:
    user = _add_user_with_subs(db, [f"{push_server}/ok"])

    send_to_user(db, user.id, title="テスト", body="本文", url="/a/assignment:1")

    req = received[-1]
    headers = {k.lower(): v for k, v in req["headers"].items()}
    assert headers["authorization"].startswith("vapid ")
    assert headers["content-encoding"] == "aes128gcm"
    assert headers["ttl"] == "3600"  # リマインドは1時間
    # 本文は暗号化されているので、平文がそのまま出ていないこと
    assert b"assignment:1" not in req["body"]
    assert len(req["body"]) > 0


def test_TTLを変えられる(db: Session, push_server: str) -> None:
    user = _add_user_with_subs(db, [f"{push_server}/ok"])
    send_to_user(db, user.id, title="t", body="b", ttl=60)
    headers = {k.lower(): v for k, v in received[-1]["headers"].items()}
    assert headers["ttl"] == "60"


@pytest.mark.parametrize("path", ["/gone", "/missing"])
def test_404と410の通知先は削除する(db: Session, push_server: str, path: str) -> None:
    user = _add_user_with_subs(db, [f"{push_server}{path}", f"{push_server}/ok"])

    sent, removed = send_to_user(db, user.id, title="t", body="b")

    assert sent == 1
    assert removed == 1
    remaining = db.query(PushSubscription).filter_by(user_id=user.id).all()
    assert [s.endpoint for s in remaining] == [f"{push_server}/ok"]


def test_500では通知先を消さない(db: Session, push_server: str) -> None:
    """一時的なエラーで送り先を消してしまうと、再登録が必要になってしまう。"""
    user = _add_user_with_subs(db, [f"{push_server}/error"])

    sent, removed = send_to_user(db, user.id, title="t", body="b")

    assert (sent, removed) == (0, 0)
    assert db.query(PushSubscription).filter_by(user_id=user.id).count() == 1


def test_応答しない送り先は待ち続けない(
    db: Session, push_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """送り先が固まっても、通知判定が止まらない（止まると全員の通知が止まる）。通知先は消さない。"""
    monkeypatch.setattr("app.push.SEND_TIMEOUT_SEC", 0.3)
    user = _add_user_with_subs(db, [f"{push_server}/slow"])

    started = time.monotonic()
    sent, removed = send_to_user(db, user.id, title="t", body="b")

    assert (sent, removed) == (0, 0)
    assert time.monotonic() - started < SLOW_SEC
    assert db.query(PushSubscription).filter_by(user_id=user.id).count() == 1


def test_つながらない送り先でも例外にしない(db: Session) -> None:
    user = _add_user_with_subs(db, ["http://127.0.0.1:9/ok"])  # 誰も待っていないポート

    sent, removed = send_to_user(db, user.id, title="t", body="b")

    assert (sent, removed) == (0, 0)
    assert db.query(PushSubscription).filter_by(user_id=user.id).count() == 1


def test_通知の種類を本文に入れる(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """種類（tag）が違う通知は端末の上で置き換わらない。指定しなければ締切のリマインドの種類。"""
    payloads: list[dict] = []

    def fake_send_one(_db: Session, _sub: PushSubscription, payload: dict, **_kw: object) -> bool:
        payloads.append(payload)
        return True

    monkeypatch.setattr("app.push.send_one", fake_send_one)
    user = _add_user_with_subs(db, ["http://127.0.0.1:9/ok"])

    send_to_user(db, user.id, title="t", body="b")
    send_to_user(db, user.id, title="t", body="b", tag=TAG_FEEDBACK)

    assert [p["tag"] for p in payloads] == [TAG_REMINDER, TAG_FEEDBACK]
    assert TAG_REMINDER != TAG_FEEDBACK


def test_成功したら最終成功時刻を記録する(db: Session, push_server: str) -> None:
    user = _add_user_with_subs(db, [f"{push_server}/ok"])
    send_to_user(db, user.id, title="t", body="b")
    sub = db.query(PushSubscription).filter_by(user_id=user.id).one()
    assert sub.last_success_at is not None


def test_送り先がなければ何も送らない(db: Session) -> None:
    user = _add_user_with_subs(db, [])
    assert send_to_user(db, user.id, title="t", body="b") == (0, 0)
