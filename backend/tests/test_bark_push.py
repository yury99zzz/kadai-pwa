"""Bark E2EE (AES-256-CBC + PKCS#7) 暗号化・ディープリンク変換・通知重複防止の単体テスト。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.orm import Session

from app.bark_push import (
    decrypt_bark_payload,
    encrypt_bark_payload,
    generate_bark_cipher_key,
    is_valid_bark_cipher_key,
    send_bark_one,
    web_url_to_kadai_url,
)
from app.canvas.token_crypto import encrypt_token
from app.config import get_settings
from app.jobs.notify import compute_pending_state_hash, has_push_targets, notify_once
from app.models import Assignment, Course, IosDevice, PushSubscription, User, UserCourse
from app.push import TAG_FEEDBACK, TAG_REMINDER, send_to_user


def test_bark_e2ee_roundtrip_japanese_and_url() -> None:
    key = generate_bark_cipher_key()
    assert is_valid_bark_cipher_key(key)
    assert not is_valid_bark_cipher_key("short")
    assert not is_valid_bark_cipher_key("あ" * 32)

    inner = {
        "title": "締切が近い課題が2件あります",
        "body": "構造力学Ⅱ：第０８回授業内演習（あと3時間）",
        "url": "kadai://assignment/assignment:162549",
        "group": "kadai-reminder",
        "level": "timeSensitive",
    }
    ct, iv = encrypt_bark_payload(inner, key)
    assert len(iv) == 16
    # 暗号文に元のタイトルや URL が平文で含まれていないこと
    assert "構造力学" not in ct
    assert "162549" not in ct

    restored = decrypt_bark_payload(ct, key, iv)
    assert restored == inner


@pytest.mark.parametrize(
    ("web_url", "expected"),
    [
        ("/", "kadai://home"),
        ("/a/assignment:162549", "kadai://assignment/assignment:162549"),
        ("/a/quiz:99/take?shared=1", "kadai://quiz/99?shared=1" if False else "kadai://quiz/quiz:99?shared=1"),
        ("/calendar?d=2026-12-17", "kadai://calendar?d=2026-12-17"),
        ("/timetable", "kadai://timetable"),
        ("/materials", "kadai://materials"),
        ("/notices", "kadai://notices"),
        ("/patch-notes#2026-12-17", "kadai://patch-notes?id=2026-12-17"),
        ("/settings", "kadai://settings"),
        ("/admin", "kadai://admin"),
        ("kadai://custom/path", "kadai://custom/path"),
    ],
)
def test_web_url_to_kadai_url(web_url: str, expected: str) -> None:
    assert web_url_to_kadai_url(web_url) == expected


def test_send_to_user_mutes_web_push_when_ios_device_active(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fernet_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("CANVAS_TOKEN_KEY", fernet_key)
    monkeypatch.setenv("BARK_INTERNAL_URL", "http://bark.internal:8080")
    get_settings.cache_clear()

    user = User(display_name="運用者", is_admin=True)
    db.add(user)
    db.flush()

    db.add(
        PushSubscription(
            user_id=user.id,
            endpoint="https://webpush.example.com/sub1",
            p256dh="p256",
            auth="auth",
        )
    )
    cipher_key = generate_bark_cipher_key()
    dev = IosDevice(
        user_id=user.id,
        device_name="Soichiro iPhone",
        notif_mode="bark_all",
        bark_enabled=True,
        bark_device_key_enc=encrypt_token("device_key_secret_123", fernet_key),
        bark_cipher_key_enc=encrypt_token(cipher_key, fernet_key),
        mute_web_push=True,
    )
    db.add(dev)
    db.commit()

    web_called = 0

    def fake_web_send(*_args: Any, **_kwargs: Any) -> bool:
        nonlocal web_called
        web_called += 1
        return True

    bark_requests: list[dict[str, Any]] = []

    class FakeResp:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {"code": 200, "message": "success"}

    def fake_httpx_post(url: str, *, json: dict[str, Any], timeout: float) -> FakeResp:
        bark_requests.append({"url": url, "json": json, "timeout": timeout})
        return FakeResp()

    monkeypatch.setattr("app.push.send_one", fake_web_send)
    monkeypatch.setattr("app.bark_push.httpx.post", fake_httpx_post)

    try:
        sent, removed = send_to_user(
            db,
            user.id,
            title="新しい課題",
            body="構造力学Ⅱ：第9回演習",
            url="/a/assignment:999",
            tag=TAG_REMINDER,
        )
        assert sent == 1
        assert removed == 0
        # mute_web_push=True なので同一ユーザーの古い Web Push には送られないこと
        assert web_called == 0
        assert len(bark_requests) == 1
        req_body = bark_requests[0]["json"]
        assert req_body["device_key"] == "device_key_secret_123"
        assert "構造力学" not in str(req_body["ciphertext"])

        decrypted = decrypt_bark_payload(req_body["ciphertext"], cipher_key, req_body["iv"])
        assert decrypted["title"] == "新しい課題"
        assert decrypted["url"] == "kadai://assignment/assignment:999"
        assert decrypted["level"] == "timeSensitive"
    finally:
        get_settings.cache_clear()


def test_send_bark_disables_device_on_400_permanent_error(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fernet_key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("CANVAS_TOKEN_KEY", fernet_key)
    monkeypatch.setenv("BARK_INTERNAL_URL", "http://bark.internal:8080")
    get_settings.cache_clear()

    user = User(display_name="メンバー", is_admin=False)
    db.add(user)
    db.flush()
    dev = IosDevice(
        user_id=user.id,
        bark_enabled=True,
        bark_device_key_enc=encrypt_token("invalid_device_key", fernet_key),
        bark_cipher_key_enc=encrypt_token(generate_bark_cipher_key(), fernet_key),
    )
    db.add(dev)
    db.flush()

    class BadResp:
        status_code = 400

        def json(self) -> dict[str, Any]:
            return {"code": 400, "message": "failed to get device token"}

    try:
        ok, disabled = send_bark_one(
            db,
            dev,
            title="t",
            body="b",
            tag=TAG_FEEDBACK,
            http_post=lambda *_a, **_kw: BadResp(),
        )
        assert ok is False
        assert disabled is True
        assert dev.bark_enabled is False
    finally:
        get_settings.cache_clear()


def test_notify_once_supports_ios_only_user_and_hybrid_dedup(db: Session) -> None:
    now = datetime(2026, 12, 17, 3, 0, tzinfo=timezone.utc)  # 12:00 JST (深夜外)
    user = User(
        display_name="iOSユーザー",
        is_admin=False,
        quiet_start=0,
        quiet_end=7,
        created_at=now - timedelta(days=3),
    )
    db.add(user)
    db.add(Course(id=101, name="構造力学(4Q)", first_synced_at=now - timedelta(days=5)))
    db.flush()
    db.add(UserCourse(user_id=user.id, course_id=101))
    # 2時間後に締切の既存課題（登録前からあった課題なので新着通知対象外、3h前段階のみ対象）
    db.add(
        Assignment(
            id="assignment:500",
            course_id=101,
            type="assignment",
            title="第8回演習",
            due_at=now + timedelta(hours=2),
            first_seen_at=now - timedelta(days=4),
        )
    )
    db.flush()

    assert has_push_targets(db) is False

    state_hash = compute_pending_state_hash(db, user.id)
    dev = IosDevice(
        user_id=user.id,
        notif_mode="hybrid",
        bark_enabled=True,
        bark_device_key_enc="enc_dk",
        bark_cipher_key_enc="enc_ck",
        mute_web_push=True,
        local_horizon_at=now + timedelta(days=3),
        local_state_hash=state_hash,
    )
    db.add(dev)
    db.flush()
    assert has_push_targets(db) is True

    sent_calls: list[tuple[int, str, str]] = []

    def fake_sender(_db: Session, uid: int, title: str, body: str, url: str) -> tuple[int, int]:
        sent_calls.append((uid, title, body))
        return 1, 0

    # 1) hybrid で local_state_hash が一致している間は、3h前リマインドはローカル通知任せでサーバー送信をスキップ
    res1 = notify_once(db, now, sender=fake_sender)
    assert res1.skipped == 1
    assert len(sent_calls) == 0

    # 2) 新着課題が公開された瞬間は state_hash が変わり、かつ kind="new" の突発通知なので即座にサーバー送信される
    db.add(
        Assignment(
            id="assignment:501",
            course_id=101,
            type="assignment",
            title="緊急課題",
            due_at=now + timedelta(days=2),
            first_seen_at=now,
        )
    )
    db.flush()
    res2 = notify_once(db, now + timedelta(minutes=1), sender=fake_sender)
    assert res2.sent_count == 1
    assert len(sent_calls) == 1
    assert "緊急課題" in sent_calls[0][2]
