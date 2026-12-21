"""運用者が連携メンバーの学籍番号などを確認するAPI（CLAUDE.md「守るルール」の運用者向け例外）。

本人のトークンで users/self/profile を取るだけで、Canvas側の特別な権限は不要。
トークンがレスポンス・ログに出ないこと、運用者以外は使えないことを確かめる。
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import admin as admin_api
from app.api import canvas_link
from app.canvas.client import CanvasAuthError, CanvasError
from app.config import Settings
from app.db import get_db
from app.jobs import member_sync
from app.main import app
from app.models import CanvasLink, Invite, User
from app.security import register_limiter

KEY = Fernet.generate_key().decode()
TOKEN = "1234~AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdefghijklmnopqrstuvwx"
TOKEN2 = "5678~ZyXwVuTsRqPoNmLkJiHgFeDcBa9876543210zyxwvutsrqponmlkjihgfedcba"


def settings(**over: Any) -> Settings:
    base = {
        "canvas_base_url": "https://nu.instructure.com",
        "canvas_token": "admin-token",
        "canvas_token_key": KEY,
    }
    base.update(over)
    return Settings(**base)


# トークンごとの Canvas 上の人。学籍番号はメールアドレスの@より前の部分と同じにしている
_PROFILES: dict[str, dict[str, Any]] = {
    TOKEN: {
        "id": 111,
        "name": "テスト太郎",
        "sis_user_id": "ciso25203",
        "login_id": "ciso25203@g.nihon-u.ac.jp",
        "primary_email": "ciso25203@g.nihon-u.ac.jp",
    },
    TOKEN2: {
        "id": 222,
        "name": "テスト花子",
        "sis_user_id": "ciso25204",
        "login_id": "ciso25204@g.nihon-u.ac.jp",
        "primary_email": "ciso25204@g.nihon-u.ac.jp",
    },
}


class FakeCanvas:
    def __init__(self) -> None:
        self.error: Exception | None = None

    def __call__(self, _base: str, token: str) -> "FakeClient":
        return FakeClient(self, token)


class FakeClient:
    def __init__(self, canvas: FakeCanvas, token: str) -> None:
        self.c, self.token = canvas, token

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_a: object) -> None:
        pass

    async def fetch_profile(self) -> dict[str, Any]:
        if self.c.error:
            raise self.c.error
        return _PROFILES[self.token]

    async def fetch_self(self) -> dict[str, Any]:
        return {"id": _PROFILES[self.token]["id"], "name": _PROFILES[self.token]["name"]}

    async def fetch_token_info(self) -> dict[str, Any] | None:
        return {"expires_at": None}


@pytest.fixture
def canvas() -> FakeCanvas:
    return FakeCanvas()


@pytest.fixture
def client(
    db: Session,
    session_factory: object,
    canvas: FakeCanvas,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    monkeypatch.setattr(admin_api, "get_settings", settings)
    monkeypatch.setattr(canvas_link, "get_settings", settings)
    monkeypatch.setattr(member_sync, "get_settings", settings)
    # 連携直後の初回取得は裏で走らせず、記録だけする
    monkeypatch.setattr(canvas_link, "start_initial_sync", lambda _req, _uid: None)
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


def _register(client: TestClient, db: Session, name: str, *, admin: bool = False) -> int:
    client.cookies.clear()
    res = client.post("/api/register", json={"invite_code": "ABC123", "display_name": name})
    assert res.status_code == 201, res.text
    uid = res.json()["id"]
    if admin:
        user = db.get(User, uid)
        user.is_admin = True
        db.commit()
    return uid


def _link(client: TestClient, token: str = TOKEN) -> None:
    res = client.put("/api/me/canvas", json={"token": token})
    assert res.status_code == 200, res.text


def test_運用者でなければ403(client: TestClient, db: Session) -> None:
    _register(client, db, "最初の登録者")  # 最初の登録者は自動で運用者になる
    uid = _register(client, db, "友人")  # 運用者ではない
    res = client.get(f"/api/admin/users/{uid}/canvas-profile")
    assert res.status_code == 403


def test_運用者はメンバーの学籍番号を確認できる(client: TestClient, db: Session) -> None:
    member_id = _register(client, db, "友人")
    _link(client)
    _register(client, db, "運用者", admin=True)

    res = client.get(f"/api/admin/users/{member_id}/canvas-profile")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["student_id"] == "ciso25203"
    assert body["email"] == "ciso25203@g.nihon-u.ac.jp"
    assert TOKEN not in res.text

    # 見た記録が残る（相手と日時だけで、中身は残さない）
    logs = client.get("/api/admin/view-logs")
    assert [(r["target_name"], r["kind"]) for r in logs.json()] == [("友人", "canvas_profile")]
    assert "ciso25203" not in logs.text


def test_連携していないメンバーは404(client: TestClient, db: Session) -> None:
    member_id = _register(client, db, "友人")  # 連携しない
    _register(client, db, "運用者", admin=True)

    res = client.get(f"/api/admin/users/{member_id}/canvas-profile")
    assert res.status_code == 404


def test_Canvasのトークンが無効なら409(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    member_id = _register(client, db, "友人")
    _link(client)
    _register(client, db, "運用者", admin=True)
    canvas.error = CanvasAuthError("401")

    res = client.get(f"/api/admin/users/{member_id}/canvas-profile")
    assert res.status_code == 409


def test_Canvasに繋がらなければ502(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    member_id = _register(client, db, "友人")
    _link(client)
    _register(client, db, "運用者", admin=True)
    canvas.error = CanvasError("500 " + TOKEN)  # エラーの中身にトークンが混ざっても返さない

    res = client.get(f"/api/admin/users/{member_id}/canvas-profile")
    assert res.status_code == 502
    assert TOKEN not in res.text


def test_メンバー一覧にcanvas_linkedが出る(client: TestClient, db: Session) -> None:
    linked_id = _register(client, db, "連携済み")
    _link(client)
    not_linked_id = _register(client, db, "未連携")
    _register(client, db, "運用者", admin=True)

    users = {u["id"]: u for u in client.get("/api/admin/users").json()}
    assert users[linked_id]["canvas_linked"] is True
    assert users[not_linked_id]["canvas_linked"] is False
    assert users[linked_id]["canvas_status"] == "ok" and users[not_linked_id]["canvas_status"] is None


def test_メンバー一覧で連携が切れている人が分かる(client: TestClient, db: Session) -> None:
    ok_id = _register(client, db, "有効な人")
    _link(client)
    broken_id = _register(client, db, "切れた人")
    _link(client, TOKEN2)
    _register(client, db, "運用者", admin=True)
    link = db.query(CanvasLink).filter(CanvasLink.user_id == broken_id).one()
    link.status = "invalid"
    db.commit()

    res = client.get("/api/admin/users")
    users = {u["id"]: u for u in res.json()}
    assert users[ok_id]["canvas_status"] == "ok"
    assert users[broken_id]["canvas_status"] == "invalid"
    assert TOKEN not in res.text and TOKEN2 not in res.text  # トークンは出ない


def test_メンバー一覧と状況に自動延長の状態が出る(client: TestClient, db: Session) -> None:
    from datetime import datetime, timezone

    on_id = _register(client, db, "オンの人")
    _link(client)
    off_id = _register(client, db, "オフの人")
    _link(client, TOKEN2)
    _register(client, db, "運用者", admin=True)
    extended = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
    on = db.query(CanvasLink).filter(CanvasLink.user_id == on_id).one()
    on.last_extended_at = extended
    off = db.query(CanvasLink).filter(CanvasLink.user_id == off_id).one()
    off.auto_extend, off.extend_state = False, "denied"
    db.commit()

    res = client.get("/api/admin/users")
    users = {u["id"]: u for u in res.json()}
    assert users[on_id]["canvas_auto_extend"] is True
    assert users[on_id]["canvas_last_extended_at"].startswith("2026-11-26T12:00")
    assert users[on_id]["canvas_extend_state"] is None
    assert users[off_id]["canvas_auto_extend"] is False
    assert users[off_id]["canvas_extend_state"] == "denied"
    assert TOKEN not in res.text and TOKEN2 not in res.text

    status = client.get("/api/admin/status").json()
    assert status["token_auto_extend_enabled"] is True  # 初期値は最初から有効
    assert status["admin_token_extend_state"] is None


def test_連携済み全員の学籍番号を一覧で確認できる(client: TestClient, db: Session) -> None:
    a_id = _register(client, db, "友人A")
    _link(client, TOKEN)
    b_id = _register(client, db, "友人B")
    _link(client, TOKEN2)
    _register(client, db, "未連携")  # 連携していない人は一覧に出ない
    _register(client, db, "運用者", admin=True)

    res = client.get("/api/admin/canvas-profiles")
    assert res.status_code == 200, res.text
    body = {row["user_id"]: row for row in res.json()}
    assert len(body) == 2
    assert body[a_id]["student_id"] == "ciso25203"
    assert body[b_id]["student_id"] == "ciso25204"
    assert TOKEN not in res.text and TOKEN2 not in res.text


def test_一覧では1人の失敗が全体を止めない(
    client: TestClient, db: Session, canvas: FakeCanvas
) -> None:
    a_id = _register(client, db, "友人A")
    _link(client, TOKEN)
    b_id = _register(client, db, "友人B")
    _link(client, TOKEN2)
    _register(client, db, "運用者", admin=True)

    # 鍵を作り直した後のように、今の鍵では復号できない状態にする
    link_b = db.get(CanvasLink, b_id)
    link_b.token_enc = Fernet(Fernet.generate_key()).encrypt(b"other-key-data").decode()
    db.commit()

    res = client.get("/api/admin/canvas-profiles")
    assert res.status_code == 200, res.text
    body = {row["user_id"]: row for row in res.json()}
    assert body[a_id]["student_id"] == "ciso25203"
    assert body[b_id]["error"] is not None and body[b_id]["student_id"] is None
