"""iOS 専用 API (/api/ios/*) と Bearer 認証・秘密情報非露出・Canvas 非通信の単体テスト。"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.bark_push import generate_bark_cipher_key
from app.config import get_settings
from app.db import get_db
from app.main import app
from app.models import (
    AcademicDay,
    Assignment,
    Course,
    Invite,
    IosDevice,
    PortalClassNotice,
    QuarterPeriod,
    SyllabusCourse,
    TimetableRow,
    User,
)
from app.security import register_limiter

NOW = datetime(2026, 12, 17, 2, 0, tzinfo=timezone.utc)  # 2026-12-17 11:00 JST (木)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from itertools import count
    ids = count(100)
    async def verify(request):
        return next(ids), "暗号文", False, None
    monkeypatch.setattr("app.api.canvas_link.verify_canvas", verify)
    monkeypatch.setattr("app.api.canvas_link.start_initial_sync", lambda *_: None)
    register_limiter.reset()
    monkeypatch.setenv("CANVAS_TOKEN_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setenv("IOS_REPO_TOKEN", "secret-repo-token-123")
    get_settings.cache_clear()
    yield
    register_limiter.reset()
    get_settings.cache_clear()


@pytest.fixture
def client(db: Session, session_factory: object) -> Iterator[TestClient]:
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_ios_register_bearer_auth_and_device_login(client: TestClient, db: Session) -> None:
    db.add(Invite(code="IOS234", max_uses=3))
    db.add(Course(id=10, name="構造力学及び演習Ⅱ(4Q)", first_synced_at=NOW, is_default=True))
    db.commit()

    # 1) /api/ios/register で Bearer トークンが発行される（Cookie 無しでも全 API が使える）
    reg = client.post("/api/ios/register", json={"token": "x" * 25, "display_name": "そういち"})
    assert reg.status_code == 201
    assert reg.headers.get("cache-control") == "no-store"
    data = reg.json()
    token = data["session_token"]
    assert len(token) >= 32
    assert data["me"]["is_admin"] is True

    # Cookie をクリアし Authorization: Bearer だけで既存 /api/me が通ること
    client.cookies.clear()
    unauth = client.get("/api/me")
    assert unauth.status_code == 401

    headers = {"Authorization": f"Bearer {token}"}
    me_res = client.get("/api/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["display_name"] == "そういち"

    # 2) ワンタイムコードを発行し、別 iOS 端末（iPad 等）から /api/ios/device-login でログインでき、両方のトークンが生きる
    code_res = client.post("/api/device-codes", headers=headers)
    assert code_res.status_code == 200
    otc = code_res.json()["code"]

    login2 = client.post("/api/ios/device-login", json={"code": otc})
    assert login2.status_code == 200
    token2 = login2.json()["session_token"]
    assert token2 != token

    assert client.get("/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert client.get("/api/me", headers={"Authorization": f"Bearer {token2}"}).status_code == 200


@pytest.mark.parametrize("choice", [None, True, False])
def test_web_quiz_choice_follows_account_to_ios(client: TestClient, db: Session, monkeypatch, choice):
    monkeypatch.setenv("QUIZ_SHARING_ENABLED", "true")
    get_settings.cache_clear()
    db.add(Invite(code="WEB234", max_uses=1))
    db.commit()
    body = {"token": "x" * 25, "display_name": "次郎"}
    if choice is not None:
        body["quiz_data_consent"] = choice
    me = client.post("/api/register", json=body).json()
    assert me["quiz_consent_required"] is True
    assert me["quiz_data_consent"] is False
    for invalid in ({}, {"quiz_consent_version": 0}):
        assert client.patch("/api/me", json={"quiz_data_consent": True, **invalid}).status_code == 409
    assert client.patch("/api/me", json={"quiz_share_answers": True}).status_code == 409
    if choice is not None:
        me = client.patch("/api/me", json={"quiz_data_consent": choice, "quiz_consent_version": 1}).json()
    db.expire_all()
    user = db.get(User, me["id"])
    assert user.quiz_data_consent is choice
    assert user.quiz_consent_version == (None if choice is None else 1)
    assert (user.quiz_consent_at is None) == (choice is None)
    code = client.post("/api/device-codes").json()["code"]
    client.cookies.clear()
    moved = client.post("/api/ios/device-login", json={"code": code}).json()["me"]
    assert moved["id"] == me["id"]
    assert moved["quiz_consent_required"] is (choice is None)
    assert moved["quiz_data_consent"] == me["quiz_data_consent"]


def test_ios_quiz_settings_round_trip(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUIZ_SHARING_ENABLED", "true")
    monkeypatch.setenv("QUIZ_ANSWER_SHARING_ENABLED", "true")
    get_settings.cache_clear()
    db.add(Invite(code="IOS234", max_uses=1))
    db.commit()
    auth = client.post("/api/ios/register", json={"token": "x" * 25, "display_name": "次郎"}).json()
    assert auth["me"]["quiz_auto_submit"] is False
    assert auth["me"]["quiz_consent_required"] is True
    assert auth["me"]["quiz_share_answers"] is auth["me"]["quiz_data_consent"] is False
    client.cookies.clear()
    headers = {"Authorization": f"Bearer {auth['session_token']}"}
    for yes in (False, True):
        saved = client.patch("/api/me", headers=headers, json={
            "quiz_data_consent": yes, "quiz_consent_version": 1,
        }).json()
        assert saved["quiz_consent_required"] is False
        assert saved["quiz_share_answers"] is saved["quiz_data_consent"] is yes
        code = client.post("/api/device-codes", headers=headers).json()["code"]
        moved = client.post("/api/ios/device-login", json={"code": code}).json()["me"]
        assert moved["id"] == saved["id"]
        assert moved["quiz_consent_required"] is False
        assert moved["quiz_data_consent"] is yes
    for change in ({"quiz_auto_submit": True}, {"quiz_share_answers": False}):
        assert client.patch("/api/me", headers=headers, json=change).status_code == 200
    me = client.get("/api/ios/sync", headers=headers).json()["me"]
    assert me["quiz_auto_submit"] is True
    assert me["quiz_share_answers"] is False
    assert me["quiz_data_consent"] is False
    assert me["quiz_auto_available"] == auth["me"]["quiz_auto_available"]
    assert me["quiz_share_available"] == auth["me"]["quiz_share_available"]
    saved = client.patch("/api/me", headers=headers, json={"quiz_auto_submit": False}).json()
    assert saved["quiz_auto_submit"] is False
    assert saved["quiz_share_answers"] is False


def test_ios_device_pairing_never_echoes_secret_keys(client: TestClient, db: Session) -> None:
    db.add(Invite(code="PAIR23", max_uses=2))
    db.commit()
    token = client.post("/api/ios/register", json={"token": "x" * 25, "display_name": "太郎"}).json()[
        "session_token"
    ]
    headers = {"Authorization": f"Bearer {token}"}

    # 不正な鍵（32文字でない秘密文字列）を送ってもレスポンス本文にエコーバックされないこと
    bad_secret = "SHORT_SECRET_KEY_DO_NOT_LEAK"
    bad_res = client.put(
        "/api/ios/devices/me",
        headers=headers,
        json={"bark_cipher_key": bad_secret},
    )
    assert bad_res.status_code == 400
    assert bad_secret not in bad_res.text

    # 正常な Bark ペアリング
    valid_ck = generate_bark_cipher_key()
    valid_dk = "bark_dev_key_987654321"
    ok_res = client.put(
        "/api/ios/devices/me",
        headers=headers,
        json={
            "device_name": "iPhone 17 Pro",
            "notif_mode": "bark_all",
            "bark_device_key": valid_dk,
            "bark_cipher_key": valid_ck,
            "bark_enabled": True,
            "mute_web_push": True,
            "app_version": "0.1.0",
        },
    )
    assert ok_res.status_code == 200
    body_text = ok_res.text
    assert valid_ck not in body_text
    assert valid_dk not in body_text
    dev_out = ok_res.json()
    assert dev_out["bark_enabled"] is True
    assert dev_out["has_bark_keys"] is True
    assert dev_out["device_name"] == "iPhone 17 Pro"

    # /api/me の push_count に有効な iOS デバイスが含まれること
    me = client.get("/api/me", headers=headers).json()
    assert me["push_count"] == 1


def test_ios_sync_widget_summary_and_syllabus_bundle_use_db_only(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 万一 CanvasClient が呼ばれたら即テスト失敗にする（Canvas 通信ゼロ保証）
    def forbid_canvas(*_a: object, **_kw: object) -> None:
        raise AssertionError("Canvas への外部通信が発生してはなりません")

    monkeypatch.setattr("app.canvas.client.CanvasClient._request", forbid_canvas)
    monkeypatch.setattr("app.api.ios.today_jst", lambda _now=None: date(2026, 12, 17))
    monkeypatch.setattr("app.api.portal.today_jst", lambda _now=None: date(2026, 12, 17))

    db.add(Invite(code="SYNC23", max_uses=2))
    db.add(
        Course(
            id=200,
            name="構造力学及び演習Ⅱ(4Q)",
            course_code="nu085-1-2026-1234567",
            term_year=2026,
            term_half="後",
            quarter=4,
            first_synced_at=NOW,
            is_default=True,
        )
    )
    db.flush()
    db.add(
        TimetableRow(
            year=2026,
            code="1234567",
            seq=1,
            nth=1,
            dept="土木工学科",
            name="構造力学及び演習Ⅱ",
            teachers="山田 太郎",
            period_text="4Q 木3",
            quarter=4,
            half="後",
            intensive=False,
            slot_text="木3",
            weekday="木",
            period_no=3,
            grade="2",
            campus="津田沼",
            rooms_raw="39201",
            rooms_kind="single",
            rooms_json='{"kind":"single","rooms":["39201"]}',
            restriction="",
            updated_label="",
            row_hash="h1",
            is_active=True,
            first_seen_at=NOW,
            last_seen_at=NOW,
        )
    )
    db.add(
        PortalClassNotice(
            key="notice-room-1",
            kind="change",
            code="1234567",
            year=2026,
            course_name="構造力学及び演習Ⅱ",
            slot_text="木3",
            weekday="木",
            period_no=3,
            dates_json='["2026-12-17"]',
            is_range=False,
            date_from=date(2026, 12, 17),
            date_to=date(2026, 12, 17),
            new_period=None,
            new_rooms="39202",
            new_slot_text="",
            rooms_before="39201",
            reason="",
            remark="",
            detail_ok=True,
            first_seen_at=NOW,
            last_seen_at=NOW,
        )
    )
    db.add(
        Assignment(
            id="assignment:801",
            course_id=200,
            type="assignment",
            title="第０８回授業内演習",
            description="<p>演習問題を解いて提出</p>",
            canvas_updated_at=NOW,
            quiz_version=3,
            due_at=datetime.now(timezone.utc) + timedelta(hours=5),
            first_seen_at=NOW,
        )
    )
    db.add(
        SyllabusCourse(
            year=2026,
            code="1234567",
            name="構造力学及び演習Ⅱ",
            name_en="Structural Mechanics II",
            teachers="山田 太郎",
            dept="土木工学科",
            grade="2",
            credits="2",
            term_text="後学期(4Q)",
            slots_text="木3",
            slot_keys="木3",
            quarters="4",
            purpose="構造物の断面力を理解する",
            position="",
            goals="静定構造物の解法習得",
            grading="試験70% 演習30%",
            notes="",
            plan_json='[{"no":"1","teacher":"山田","body":"導入"}]',
            textbooks_json="[]",
            references_json="[]",
            contact="",
            extra_json="{}",
            list_text="",
            fetched_at=NOW,
        )
    )
    db.commit()

    from app.models import UserCourse
    auth = client.post("/api/ios/register", json={"token": "x" * 25, "display_name": "次郎"}).json()
    token = auth["session_token"]
    db.add(UserCourse(user_id=auth["me"]["id"], course_id=200))
    db.flush()

    headers = {"Authorization": f"Bearer {token}"}

    # 1) /api/ios/sync
    sync_res = client.get(
        "/api/ios/sync",
        params={"calendar_start": "2026-12-17", "calendar_end": "2026-12-20"},
        headers=headers,
    )
    assert sync_res.status_code == 200
    sync_data = sync_res.json()
    assert len(sync_data["assignments"]) == 1
    assert sync_data["assignments"][0]["quiz_version"] == 3
    assert datetime.fromisoformat(sync_data["assignments"][0]["canvas_updated_at"]) == NOW
    assert sync_data["assignments"][0]["status"] == "pending"
    assert "演習問題" in (sync_data["assignments"][0]["description"] or "")
    assert len(sync_data["class_notices"]) == 1
    etag = sync_data["syllabus_etag"]
    assert len(etag) == 16

    # 2) /api/ios/widget-summary（2KB 未満かつポータル教室変更 39202 が反映されていること）
    w_res = client.get("/api/ios/widget-summary", headers=headers)
    assert w_res.status_code == 200
    assert len(w_res.content) < 2048
    w_data = w_res.json()
    assert w_data["pending_total"] == 1
    assert w_data["urgent_count_24h"] == 1
    assert w_data["upcoming_assignments"][0]["urgency"] == "red"

    # 3) /api/ios/syllabus-bundle と ETag 304 キャッシュ
    b_res = client.get("/api/ios/syllabus-bundle", headers=headers)
    assert b_res.status_code == 200
    assert b_res.json()["count"] == 1
    cached = client.get(
        "/api/ios/syllabus-bundle",
        headers={**headers, "If-None-Match": f'"{etag}"'},
    )
    assert cached.status_code == 304

    # Swift 側 Codable のデコード検証用に実レスポンスを保存する（DUMP_IOS_FIXTURES=1 のときだけ）
    if os.environ.get("DUMP_IOS_FIXTURES") == "1":
        fx = Path(__file__).resolve().parents[2] / "ios/Packages/KadaiCore/Tests/KadaiCoreTests/Fixtures"
        fx.mkdir(parents=True, exist_ok=True)
        (fx / "sync.json").write_text(sync_res.text, encoding="utf-8")
        (fx / "widget_summary.json").write_text(w_res.text, encoding="utf-8")
        (fx / "syllabus_bundle.json").write_text(b_res.text, encoding="utf-8")

    # 4) /api/ios/gbox-repo.json の鍵保護
    assert client.get("/api/ios/gbox-repo.json").status_code == 404
    assert client.get("/api/ios/gbox-repo.json?key=wrong").status_code == 404
    repo_ok = client.get("/api/ios/gbox-repo.json?key=secret-repo-token-123")
    assert repo_ok.status_code == 200
    assert repo_ok.json()["apps"][0]["bundleIdentifier"] == "jp.ac.nu.cit.kadai.app"


def test_apns_token_is_saved_once_per_iphone(client: TestClient, db: Session) -> None:
    db.add(Invite(code="IOS234", max_uses=3))
    db.commit()
    first = client.post("/api/ios/register", json={"token": "x" * 25, "display_name": "A"}).json()
    second = client.post("/api/ios/register", json={"token": "x" * 25, "display_name": "B"}).json()
    client.cookies.clear()
    token = "CD" * 32
    for session in (first, second):
        auth = {"Authorization": f"Bearer {session['session_token']}"}
        assert client.put("/api/ios/devices/me", json={"apns_token": token}, headers=auth).status_code == 200
    saved = [d.apns_token for d in db.query(IosDevice).order_by(IosDevice.id)]
    assert saved == [None, token.lower()]
    bad = client.put("/api/ios/devices/me", json={"apns_token": "../x"}, headers=auth)
    assert bad.status_code == 400
