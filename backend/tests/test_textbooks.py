"""教科書（運用者だけが見られる PDF）。"""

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
from app.models import Invite, User
from app.security import register_limiter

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
    db.flush()
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        c.uid = c.post("/api/register", json={"invite_code": "ABC123", "display_name": "a"}).json()["id"]  # type: ignore[attr-defined]
        yield c
    app.dependency_overrides.clear()


def make_admin(db: Session, uid: int) -> None:
    db.get(User, uid).is_admin = True  # type: ignore[union-attr]
    db.flush()


def test_運用者以外には見せない(client: TestClient, db: Session) -> None:
    db.get(User, client.uid).is_admin = False  # type: ignore[attr-defined,union-attr]  # 最初の登録者は運用者になる
    db.flush()
    assert client.get("/api/textbooks").status_code == 403
    assert client.get("/api/textbooks/file", params={"name": "Unlock 2"}).status_code == 403


def test_一覧はPDFだけ(client: TestClient, db: Session) -> None:
    make_admin(db, client.uid)  # type: ignore[attr-defined]
    assert client.get("/api/textbooks").json() == [{"name": "Unlock 2", "size": len(DATA)}]


def test_PDFを返し_Range要求に応える(client: TestClient, db: Session) -> None:
    make_admin(db, client.uid)  # type: ignore[attr-defined]
    res = client.get("/api/textbooks/file", params={"name": "Unlock 2"})
    assert res.status_code == 200 and res.content == DATA
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"].startswith("inline;")
    assert res.headers["x-content-type-options"] == "nosniff"
    part = client.get("/api/textbooks/file", params={"name": "Unlock 2"}, headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == DATA[10:20]


def test_一覧にない名前は開けない(client: TestClient, db: Session) -> None:
    make_admin(db, client.uid)  # type: ignore[attr-defined]
    for bad in ("../app", "memo", "Unlock 2.pdf", "missing"):
        assert client.get("/api/textbooks/file", params={"name": bad}).status_code == 404
