"""Canvas 連携の API（spec「メンバーのCanvas連携」「セキュリティ・プライバシー」）。

Canvas は偽物に差し替える。トークンがレスポンス・ログ・DB の平文のどこにも出ないことを確かめる。
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import canvas_link
from app.canvas.client import CanvasAuthError, CanvasError
from app.canvas.token_crypto import decrypt_token
from app.config import Settings
from app.db import get_db
from app.jobs import member_sync
from app.main import app
from conftest import existing_login
from app.models import (
    AssignmentSource,
    CanvasLink,
    CanvasLinkCourse,
    Course,
    Invite,
    User,
    UserAssignmentState,
)
from app.security import register_limiter

KEY = Fernet.generate_key().decode()
TOKEN = "1234~AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdefghijklmnopqrstuvwx"
TOKEN2 = "5678~ZyXwVuTsRqPoNmLkJiHgFeDcBa9876543210zyxwvutsrqponmlkjihgfedcba"
NOW = datetime.now(timezone.utc)


def settings(**over: Any) -> Settings:
    base = {
        "canvas_base_url": "https://nu.instructure.com",
        "canvas_token": "admin-token",
        "canvas_token_key": KEY,
    }
    base.update(over)
    return Settings(**base)


class FakeCanvas:
    """users/self の応答をトークンごとに決める偽の Canvas。"""

    def __init__(self) -> None:
        self.users: dict[str, int] = {TOKEN: 111, TOKEN2: 222}
        self.error: Exception | None = None
        self.calls: list[str] = []
        self.expires_at: str | None = "2026-12-26T15:00:00Z"

    def __call__(self, _base: str, token: str) -> FakeClient:
        return FakeClient(self, token)


class FakeClient:
    def __init__(self, canvas: FakeCanvas, token: str) -> None:
        self.c, self.token = canvas, token

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *_a: object) -> None:
        pass

    async def fetch_self(self) -> dict:
        self.c.calls.append("self")
        if self.c.error:
            raise self.c.error
        if self.token not in self.c.users:
            raise CanvasAuthError("401 Unauthorized")
        return {"id": self.c.users[self.token], "name": "テスト"}

    async def fetch_token_info(self) -> dict | None:
        self.c.calls.append("token")
        return {"expires_at": self.c.expires_at}

    async def fetch_courses(self) -> list[dict]:
        self.c.calls.append("courses")
        return []

    async def fetch_planner_items(self, **_kw: Any) -> list:
        self.c.calls.append("planner")
        return []


@pytest.fixture
def canvas() -> FakeCanvas:
    return FakeCanvas()


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """裏で始める初回取得は記録だけして走らせない。"""
    calls: list[int] = []
    monkeypatch.setattr(canvas_link, "start_initial_sync", lambda _req, uid: calls.append(uid))
    return calls


@pytest.fixture
def client(
    db: Session, session_factory: object, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setattr(canvas_link, "get_settings", settings)
    monkeypatch.setattr(member_sync, "get_settings", settings)
    register_limiter.reset()
    canvas_link.canvas_link_limiter.reset()
    db.add(Invite(code="ABC123", max_uses=10))
    db.flush()
    app.state.session_factory = session_factory
    app.state.canvas_client_factory = canvas
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    app.state.canvas_client_factory = None
    register_limiter.reset()
    canvas_link.canvas_link_limiter.reset()


def register(client: TestClient, name: str = "友人") -> int:
    client.cookies.clear()
    res = existing_login(client, name)
    assert res.status_code == 200, res.text
    return res.json()["id"]


def test_連携前の状態(client: TestClient, started: list[int]) -> None:
    register(client)
    got = client.get("/api/me/canvas").json()
    assert got["available"] is True and got["linked"] is False
    assert got["token_page_url"] == "https://nu.instructure.com/profile/settings"


def test_トークンを確かめて暗号化して保存し初回取得を始める(
    client: TestClient, db: Session, started: list[int]
) -> None:
    uid = register(client)
    # 貼り付けで混ざった空白・改行は落とす
    res = client.put("/api/me/canvas", json={"token": f"  {TOKEN}\n"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["linked"] is True and body["status"] == "ok" and body["initial_synced"] is False
    assert TOKEN not in res.text

    link = db.get(CanvasLink, uid)
    assert link.canvas_user_id == 111
    assert TOKEN not in link.token_enc
    assert decrypt_token(link.token_enc, KEY) == TOKEN
    assert started == [uid]


@pytest.mark.parametrize("bad", ["", "abc", "トークン" * 10, "x" * 300, None, 12345])
def test_形式が違えば400で入力を返さない(client: TestClient, started: list[int], bad: Any) -> None:
    register(client)
    res = client.put("/api/me/canvas", json={"token": bad})
    assert res.status_code == 400
    if isinstance(bad, str) and bad:
        assert bad not in res.text
    assert started == []


def test_無効なトークンは400(client: TestClient, canvas: FakeCanvas, started: list[int]) -> None:
    register(client)
    res = client.put("/api/me/canvas", json={"token": "9999~" + "q" * 60})
    assert res.status_code == 400
    assert "期限" in res.json()["detail"]


def test_Canvasに繋がらなければ502(client: TestClient, canvas: FakeCanvas, started: list[int]) -> None:
    register(client)
    canvas.error = CanvasError("500 " + TOKEN)  # エラーの中身にトークンが混ざっても返さない
    res = client.put("/api/me/canvas", json={"token": TOKEN})
    assert res.status_code == 502
    assert TOKEN not in res.text


def test_同じCanvasアカウントは2人で連携できない(client: TestClient, started: list[int]) -> None:
    register(client, "a")
    assert client.put("/api/me/canvas", json={"token": TOKEN}).status_code == 200
    register(client, "b")
    res = client.put("/api/me/canvas", json={"token": TOKEN})
    assert res.status_code == 409


def test_切れた後に連携し直せる(client: TestClient, db: Session, started: list[int]) -> None:
    uid = register(client)
    client.put("/api/me/canvas", json={"token": TOKEN})
    link = db.get(CanvasLink, uid)
    link.status, link.invalid_notified_at, link.fail_count = "invalid", NOW, 3
    db.flush()

    assert client.put("/api/me/canvas", json={"token": TOKEN}).json()["status"] == "ok"
    link = db.get(CanvasLink, uid)
    assert (link.status, link.invalid_notified_at, link.fail_count) == ("ok", None, 0)


def test_期限の自動延長は最初からオンで_本人がオフにできる(
    client: TestClient, db: Session, started: list[int]
) -> None:
    uid = register(client)
    assert client.get("/api/me/canvas").json()["auto_extend"] is True  # 連携前も既定はオン
    client.put("/api/me/canvas", json={"token": TOKEN})
    got = client.get("/api/me/canvas").json()
    assert got["auto_extend"] is True and got["last_extended_at"] is None and got["extend_state"] is None

    res = client.patch("/api/me/canvas", json={"auto_extend": False})
    assert res.status_code == 200 and res.json()["auto_extend"] is False
    assert db.get(CanvasLink, uid).auto_extend is False
    assert client.get("/api/me/canvas").json()["auto_extend"] is False

    link = db.get(CanvasLink, uid)
    link.extend_state = "denied"
    db.flush()
    res = client.patch("/api/me/canvas", json={"auto_extend": True})
    assert res.json()["auto_extend"] is True and res.json()["extend_state"] is None  # オンに戻すとやり直す


@pytest.mark.parametrize("bad", [None, "yes-please", 1, 0, {}, [], "オン"])
def test_自動延長の切り替えは真偽だけ受け付け入力を返さない(
    client: TestClient, started: list[int], bad: Any
) -> None:
    register(client)
    client.put("/api/me/canvas", json={"token": TOKEN})
    res = client.patch("/api/me/canvas", json={"auto_extend": bad})
    assert res.status_code == 400
    if isinstance(bad, str):
        assert bad not in res.text


def test_連携前は自動延長を切り替えられない(client: TestClient, started: list[int]) -> None:
    register(client)
    assert client.patch("/api/me/canvas", json={"auto_extend": False}).status_code == 404


def test_連携し直すと延長がうまくいっていない記録が消え_オフの選択は残る(
    client: TestClient, db: Session, started: list[int]
) -> None:
    uid = register(client)
    client.put("/api/me/canvas", json={"token": TOKEN})
    link = db.get(CanvasLink, uid)
    link.auto_extend, link.extend_state = False, "denied"
    db.flush()
    client.put("/api/me/canvas", json={"token": TOKEN})
    link = db.get(CanvasLink, uid)
    assert link.extend_state is None
    assert link.auto_extend is False  # 本人の選択は貼り直しでは変えない


def test_自動延長の切り替えは未登録では使えない(client: TestClient) -> None:
    client.cookies.clear()
    assert client.patch("/api/me/canvas", json={"auto_extend": False}).status_code == 401


def _linked_with_data(client: TestClient, db: Session) -> int:
    """連携済みで、その人だけが受講するコース・取得元の記録・自動の提出済みがある状態。"""
    uid = register(client)
    client.put("/api/me/canvas", json={"token": TOKEN})
    db.add(Course(id=900, name="友人だけの科目", first_synced_at=NOW, admin_enrolled=False))
    db.flush()  # 課題より先にコースを入れる（外部キー）
    from app.models import Assignment

    db.add(Assignment(id="assignment:900", course_id=900, type="assignment", title="t", first_seen_at=NOW))
    db.flush()
    db.add(CanvasLinkCourse(user_id=uid, course_id=900))
    db.add(AssignmentSource(assignment_id="assignment:900", source=f"user:{uid}", last_seen_at=NOW))
    db.add(UserAssignmentState(user_id=uid, assignment_id="assignment:900", done_at=NOW, done_source="canvas"))
    db.flush()
    return uid


def test_解除するとトークンと取得元の記録が消える(client: TestClient, db: Session, started: list[int]) -> None:
    uid = _linked_with_data(client, db)
    assert client.delete("/api/me/canvas").status_code == 204

    assert db.get(CanvasLink, uid) is None
    assert db.execute(select(CanvasLinkCourse)).first() is None
    assert db.execute(select(AssignmentSource).where(AssignmentSource.source == f"user:{uid}")).first() is None
    # その人しか受講していなかったコースは一覧から外れる
    assert db.get(Course, 900).is_active is False
    # 自動で付いた提出済みの記録は残す
    assert db.get(UserAssignmentState, {"user_id": uid, "assignment_id": "assignment:900"}) is not None
    assert client.get("/api/me/canvas").json()["linked"] is False


def test_別のCanvasアカウントに付け替えると前の記録を消す(
    client: TestClient, db: Session, started: list[int]
) -> None:
    uid = _linked_with_data(client, db)
    assert client.put("/api/me/canvas", json={"token": TOKEN2}).status_code == 200
    assert db.get(CanvasLink, uid).canvas_user_id == 222
    assert db.execute(select(AssignmentSource).where(AssignmentSource.source == f"user:{uid}")).first() is None


def test_登録を削除すると取得元の記録も消える(client: TestClient, db: Session, started: list[int]) -> None:
    uid = _linked_with_data(client, db)
    assert client.delete("/api/me").status_code == 204
    assert db.get(User, uid) is None
    assert db.execute(select(AssignmentSource).where(AssignmentSource.source == f"user:{uid}")).first() is None
    assert db.get(Course, 900).is_active is False


def test_鍵が未設定なら連携できない(
    client: TestClient, started: list[int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(canvas_link, "get_settings", lambda: settings(canvas_token_key=""))
    register(client)
    assert client.get("/api/me/canvas").json()["available"] is False
    assert client.put("/api/me/canvas", json={"token": TOKEN}).status_code == 503


def test_連携は1分に10回まで(client: TestClient, started: list[int]) -> None:
    register(client)
    codes = [client.put("/api/me/canvas", json={"token": "bad"}).status_code for _ in range(11)]
    assert codes[:10] == [400] * 10 and codes[10] == 429


def test_未登録では使えない(client: TestClient) -> None:
    client.cookies.clear()
    assert client.get("/api/me/canvas").status_code == 401
    assert client.put("/api/me/canvas", json={"token": TOKEN}).status_code == 401


def test_開いた時の取得は1分に1回まで(client: TestClient, canvas: FakeCanvas, started: list[int]) -> None:
    register(client)
    client.put("/api/me/canvas", json={"token": TOKEN})
    assert client.post("/api/me/canvas/refresh").json() == {"refreshed": True}
    assert "planner" in canvas.calls
    assert client.post("/api/me/canvas/refresh").json() == {"refreshed": False}
    assert client.get("/api/me/canvas").json()["initial_synced"] is True


def test_管理画面に連携の人数だけ出る(client: TestClient, db: Session, started: list[int]) -> None:
    admin_id = register(client, "運用者")
    admin_cookies = dict(client.cookies)
    register(client, "a")
    client.put("/api/me/canvas", json={"token": TOKEN})
    uid_b = register(client, "b")
    client.put("/api/me/canvas", json={"token": TOKEN2})
    db.get(CanvasLink, uid_b).status = "invalid"
    db.flush()

    client.cookies.clear()
    client.cookies.update(admin_cookies)
    status = client.get("/api/admin/status").json()
    assert (status["canvas_linked_count"], status["canvas_invalid_count"]) == (1, 1)
    assert admin_id is not None


def test_トークンはログにも出ない(
    client: TestClient, canvas: FakeCanvas, started: list[int], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    register(client)
    client.put("/api/me/canvas", json={"token": TOKEN})
    client.post("/api/me/canvas/refresh")
    canvas.error = CanvasError("500")
    client.put("/api/me/canvas", json={"token": TOKEN2})
    client.delete("/api/me/canvas")
    assert caplog.records, "ログが1件も取れていない"
    for rec in caplog.records:
        text = rec.getMessage()
        assert TOKEN not in text and TOKEN2 not in text
        assert "AbCdEfGh" not in text


def test_連携するまでは授業と課題を使えない(client: TestClient, db: Session, started: list[int], monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api import deps

    monkeypatch.setattr(deps, "get_settings", settings)
    register(client, "運用者")
    assert client.get("/api/me").json()["canvas_required"] is False  # 運用者は対象外
    assert client.get("/api/assignments").status_code == 200

    register(client)
    assert client.get("/api/me").json()["canvas_required"] is True
    for path in ("/api/assignments", "/api/portal/messages", "/api/syllabus"):
        assert client.get(path).status_code == 403, path
    synced = client.get("/api/ios/sync").json()
    assert synced["me"]["canvas_required"] is True
    assert (synced["assignments"], synced["courses"], synced["calendar_days"], synced["portal_messages"]) == ([], [], [], [])

    assert client.put("/api/me/canvas", json={"token": TOKEN}).status_code == 200
    assert client.get("/api/me").json()["canvas_required"] is False
    assert client.get("/api/assignments").status_code == 200



@pytest.fixture
def registration(client, db, started):
    # 登録失敗時のロールバックを、テスト全体の外側のトランザクションから分ける。
    with Session(bind=db.connection(), join_transaction_mode="create_savepoint",
                 expire_on_commit=False, autoflush=False) as session:
        app.dependency_overrides[get_db] = lambda: session
        yield session


def test_登録と重複と削除ブロック(client, registration, started, caplog):
    from app.models import User, UserSession, Course
    from sqlalchemy import select
    db = registration
    db.add(Course(id=88, name="共通", is_default=True, first_synced_at=NOW))
    db.commit()
    admin = client.post("/api/register", json={"token": TOKEN, "display_name": " 管理 "})
    assert admin.status_code == 201 and admin.json()["is_admin"]
    assert admin.json()["course_count"] == 0
    assert decrypt_token(db.get(CanvasLink, admin.json()["id"]).token_enc, KEY) == TOKEN
    body = {"token": TOKEN2, "display_name": "学生", "is_admin": True}
    reg = client.post("/api/ios/register", json=body)
    assert reg.status_code == 201
    me = reg.json()["me"]
    assert not me["is_admin"] and me["course_count"] == 0
    headers = {"Authorization": "Bearer " + reg.json()["session_token"]}
    assert client.get("/api/admin/canvas-blocks", headers=headers).status_code == 403
    for path in ("/api/register", "/api/ios/register"):
        duplicate = client.post(path, json=body)
        assert duplicate.status_code == 409 and "ワンタイムコード" in duplicate.text
        assert "set-cookie" not in duplicate.headers and "session_token" not in duplicate.text
    assert len(list(db.scalars(select(UserSession)))) == 2
    assert len(list(db.scalars(select(User)))) == 2
    assert client.delete(f"/api/admin/users/{me['id']}").status_code == 204
    assert client.get("/api/me", headers=headers).status_code == 401
    assert client.get("/api/admin/canvas-blocks").json() == [222]
    assert client.post("/api/register", json=body).status_code == 403
    assert client.put("/api/me/canvas", json=body).status_code == 403
    db.rollback()
    assert client.delete("/api/admin/canvas-blocks/222").status_code == 204
    assert client.delete("/api/me").status_code == 204
    assert not client.post("/api/register", json=body).json()["is_admin"]
    assert len(started) == 3
    assert TOKEN not in caplog.text and TOKEN2 not in caplog.text


def test_旧アプリと登録途中の失敗(client, registration, started, monkeypatch, caplog):
    from sqlalchemy import select
    from app.models import User, UserSession
    db = registration
    old = client.post("/api/ios/register", json={"invite_code": "ABC123", "display_name": "旧"})
    assert old.status_code == 400 and "更新してください" in old.text
    for payload in ({"token": TOKEN}, {"token": TOKEN, "display_name": []},
                    {"token": TOKEN + "abc", "display_name": "学生"}):
        res = client.post("/api/register", json=payload)
        assert res.status_code == 400 and TOKEN not in res.text
    def fail(*args):
        raise RuntimeError("保存途中")
    monkeypatch.setattr("app.api.auth.build_me", fail)
    with pytest.raises(RuntimeError, match="保存途中"):
        client.post("/api/register", json={"token": TOKEN, "display_name": "学生"})
    for model in (User, CanvasLink, UserSession):
        assert db.scalar(select(model)) is None
    assert not started and TOKEN not in caplog.text
