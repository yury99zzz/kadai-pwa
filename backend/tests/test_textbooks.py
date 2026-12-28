"""ログイン済みのメンバー向けの教科書 PDF。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import textbooks as textbooks_api
from app.config import Settings
from app.db import get_db
from app.main import app
from conftest import existing_login
from app.models import Invite, User
from app.security import register_limiter
from app.textbook_answers import SCIENCE_ENGLISH_TITLE

DATA = b"%PDF-1.4 " + bytes(range(256)) * 8


@pytest.fixture
def client(
    db: Session, session_factory: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    settings = Settings(materials_dir=str(tmp_path / "materials"))
    monkeypatch.setattr(textbooks_api, "get_settings", lambda: settings)
    folder = settings.textbooks_path
    folder.mkdir(parents=True)
    (folder / "Unlock 2.pdf").write_bytes(DATA)
    (folder / "memo.txt").write_text("x")
    register_limiter.reset()
    textbooks_api.textbooks_limiter.reset()
    db.add(Invite(code="ABC123", max_uses=10))
    db.add(User(display_name="運用者", is_admin=True))
    db.flush()
    app.state.session_factory = session_factory
    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: db)
    with TestClient(app) as c:
        member = existing_login(c, "メンバー")
        assert member.status_code == 200
        assert member.json()["is_admin"] is False
        assert member.json()["textbook_allowed"] is False
        db.get(User, member.json()["id"]).textbook_allowed = True
        db.commit()
        yield c


def test_閲覧許可の切り替え(client: TestClient, db: Session) -> None:
    uid = client.get("/api/me").json()["id"]
    url = f"/api/admin/users/{uid}/textbooks"
    member = dict(client.cookies)
    assert client.put(url, json={"allowed": True}).status_code == 403
    client.cookies.clear()
    from app.api.auth import issue_device_code, DEVICE_CODE_TTL
    admin = db.query(User).filter_by(is_admin=True).one()
    code = issue_device_code(db, admin.id, DEVICE_CODE_TTL)
    db.commit()
    assert client.post("/api/device-login", json={"code": code.code}).json()["textbook_allowed"]
    assert client.put(f"/api/admin/users/{admin.id}/textbooks", json={"allowed": False}).json() is True
    assert client.put(url, json={"allowed": False}).json() is False
    admin_session = dict(client.cookies)
    assert client.get("/api/textbooks").json()
    client.cookies.clear()
    client.cookies.update(member)
    assert client.get("/api/me").json()["textbook_allowed"] is False
    assert client.get("/api/textbooks").json() == []
    for path in ("file?name=Unlock+2", "answers?name=abc", "cover?id=abc"):
        assert client.get("/api/textbooks/" + path).status_code == 403
    client.cookies.clear()
    client.cookies.update(admin_session)
    assert client.put(url, json={"allowed": True}).json() is True
    client.cookies.clear()
    client.cookies.update(member)
    assert client.get("/api/textbooks/file?name=Unlock+2").content == DATA


def test_移行時の利用者だけ許可() -> None:
    import importlib.util
    import sqlalchemy as sa
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    path = Path(__file__).parents[1] / "alembic/versions/0039_textbook_access.py"
    spec = importlib.util.spec_from_file_location("migration", path)
    assert spec and spec.loader
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with sa.create_engine("sqlite://").begin() as conn:
        conn.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO users VALUES (1), (2)")
        migration.op = Operations(MigrationContext.configure(conn))
        migration.upgrade()
        conn.exec_driver_sql("INSERT INTO users (id) VALUES (3)")
        assert conn.exec_driver_sql("SELECT textbook_allowed FROM users ORDER BY id").scalars().all() == [1, 1, 0]
        migration.downgrade()


def test_未ログインでは見られない(client: TestClient) -> None:
    client.cookies.clear()
    assert client.get("/api/textbooks/cover?id=abc").status_code == 401
    assert client.get("/api/textbooks").status_code == 401
    assert client.get("/api/textbooks/file", params={"name": "Unlock 2"}).status_code == 401
    assert client.get("/api/textbooks/answers", params={"name": SCIENCE_ENGLISH_TITLE}).status_code == 401


def test_メンバーにPDFだけを一覧表示する(client: TestClient) -> None:
    assert client.get("/api/textbooks").json() == [{"name": "Unlock 2", "size": len(DATA)}]


def test_表紙は分冊で共有し差し替えでIDが変わる(client: TestClient) -> None:
    root = textbooks_api.get_settings().textbooks_path
    folder = root / "covers"
    folder.mkdir()
    for i in (1, 2):
        (root / f"やさしい基礎生物学 第{i}回（4月1日）.pdf").write_bytes(DATA)
    cover = folder / "やさしい基礎生物学.jpg"
    cover.write_bytes(b"\xff\xd8\xfftest")
    (folder / "Unlock 2.jpg").write_bytes(b"not a JPEG")
    books = client.get("/api/textbooks").json()
    assert "cover_id" not in books[0]
    key = books[1]["cover_id"]
    assert books[2]["cover_id"] == key
    url = "/api/textbooks/cover"
    res = client.get(url, params={"id": key})
    assert res.content == cover.read_bytes()
    assert res.headers["content-type"] == "image/jpeg"
    assert "private" in res.headers["cache-control"]
    cover.write_bytes(b"\xff\xd8\xffnew")
    assert client.get("/api/textbooks").json()[1]["cover_id"] != key
    for bad in (key, "../memo.txt", "missing"):
        assert client.get(url, params={"id": bad}).status_code == 404


def test_メンバーにPDFを返し_Range要求に応える(client: TestClient) -> None:
    res = client.get("/api/textbooks/file", params={"name": "Unlock 2"})
    assert res.status_code == 200 and res.content == DATA
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"].startswith("inline;")
    assert res.headers["x-content-type-options"] == "nosniff"
    part = client.get("/api/textbooks/file", params={"name": "Unlock 2"}, headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == DATA[10:20]


def test_一覧にない名前は開けない(client: TestClient) -> None:
    for bad in ("../app", "memo", "Unlock 2.pdf", "missing"):
        assert client.get("/api/textbooks/file", params={"name": bad}).status_code == 404


def test_基礎英語の掲載中だけメンバーに解答例を返す(client: TestClient) -> None:
    url = "/api/textbooks/answers"
    assert client.get(url, params={"name": "Unlock 2"}).json() == {}
    assert client.get(url, params={"name": SCIENCE_ENGLISH_TITLE}).json() == {}

    folder = textbooks_api.get_settings().textbooks_path
    (folder / f"{SCIENCE_ENGLISH_TITLE}.pdf").write_bytes(DATA)
    response = client.get(url, params={"name": SCIENCE_ENGLISH_TITLE})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    answers = response.json()
    assert set(answers) == {
        "61", "63", "65", "67", "70", "73", "75", "77", "83", "85",
        "87", "89", "95", "97", "99", "103", "105", "107", "109",
        # 本文ページ（単語の意味だけ）
        "60", "62", "64", "66", "72", "74", "76", "82", "84", "86",
        "88", "94", "96", "98", "102", "104", "106", "108",
    }
    assert answers["61"]["Practice A"] == ["neutral", "negatively", "positively", "imbalance"]
    assert "imbalance［インバランス］（名）：不均衡、アンバランス" in answers["60"]["本文の単語（出てくる順）"]
