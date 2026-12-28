"""共通教材一覧とWeb専用の配信。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pymupdf

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import textbooks as textbooks_api
from app.config import Settings
from app.db import get_db
from app.main import app
from conftest import existing_login
from app.models import Invite, User
from app.security import SESSION_COOKIE, register_limiter
from app.textbook_answers import SCIENCE_ENGLISH_TITLE


@pytest.fixture
def client(
    db: Session, session_factory: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    settings = Settings(materials_dir=str(tmp_path))
    monkeypatch.setattr(textbooks_api, "get_settings", lambda: settings)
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
        yield c


def test_未ログインでは見られない(client: TestClient) -> None:
    client.cookies.clear()
    assert client.get("/api/textbooks/file?id=400").status_code == 401
    assert client.get("/api/textbooks/export?id=400").status_code == 401
    assert client.get("/api/textbooks").status_code == 401
    assert client.get("/api/textbooks/answers?id=400").status_code == 401


def test_catalog_without_files(client: TestClient) -> None:
    books = client.get("/api/textbooks").json()
    assert [b["template_id"] for b in books] == [
        100, 200, 303, 304, 305, 306, 308, 309, 310, 311, 312, 313, 400
    ]
    assert books[-1]["name"] == SCIENCE_ENGLISH_TITLE
    for path in ("cover?id=abc", "file?name=test"):
        assert client.get("/api/textbooks/" + path, headers={"Range": "bytes=0-99"}).status_code == 404


def test_companion_without_files(client: TestClient) -> None:
    url = "/api/textbooks/answers"
    assert client.get(url, params={"id": 100}).json() == {}
    response = client.get(url, params={"id": 400})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    answers = response.json()
    for name in (SCIENCE_ENGLISH_TITLE, "理工系学生のための基礎英語Ⅰ", "理工系学生のための基礎英語Ⅰ.pdf"):
        assert client.get(url, params={"name": name}).json() == answers
    assert client.get(url, params={"name": "未知の書名"}).json() == {}
    assert client.get(url, params={"id": 100, "name": SCIENCE_ENGLISH_TITLE}).json() == {}
    assert set(answers) == {
        "61", "63", "65", "67", "70", "73", "75", "77", "83", "85",
        "87", "89", "95", "97", "99", "103", "105", "107", "109",
        # 本文ページ（単語の意味だけ）
        "60", "62", "64", "66", "72", "74", "76", "82", "84", "86",
        "88", "94", "96", "98", "102", "104", "106", "108",
    }
    assert answers["61"]["Practice A"] == ["neutral", "negatively", "positively", "imbalance"]
    assert "imbalance［インバランス］（名）：不均衡、アンバランス" in answers["60"]["本文の単語（出てくる順）"]


def test_web_download_and_native_catalog(client: TestClient, tmp_path: Path) -> None:
    folder = tmp_path / "textbooks"
    folder.mkdir()
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40, 50), "Original lesson")
        data = pdf.tobytes()
    title = "やさしい基礎生物学 第03回（11月30日）"
    (folder / (title + ".pdf")).write_bytes(data)
    (folder / (SCIENCE_ENGLISH_TITLE + ".PDF")).write_bytes(data)
    (folder / "unlisted.pdf").write_bytes(data)
    books = client.get("/api/textbooks").json()
    assert books[2]["name"] == title and books[2]["size"] == len(data)
    assert len(books) == 13 and books[-1]["size"] == len(data)
    url = "/api/textbooks/file"
    part = client.get(url, params={"id": 400}, headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == data[10:20]
    assert part.headers["content-disposition"].startswith("inline")
    res = client.get(url, params={"id": 303, "download": 1})
    assert res.content == data and res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"].startswith("attachment")
    assert title + ".pdf" in unquote(res.headers["content-disposition"])
    package = client.get("/api/textbooks/export?id=303")
    assert package.status_code == 200
    assert title + ".strokebook" in unquote(package.headers["content-disposition"])
    assert package.content[:8] == b"STROKE02"
    assert int.from_bytes(package.content[8:12], "big") == 303
    assert int.from_bytes(package.content[12:20], "big") == len(data)
    assert package.content[20:24] == (2).to_bytes(4, "big")
    assert package.content[24:] == b"{}" + data
    english = client.get("/api/textbooks/export?id=400")
    assert int(english.headers["content-length"]) == len(english.content)
    assert int.from_bytes(english.content[8:12], "big") == 400
    offset = 24 + int.from_bytes(english.content[20:24], "big")
    assert json.loads(english.content[24:offset]) == client.get("/api/textbooks/answers?id=400").json()
    assert english.content[offset:] == data
    assert client.get("/api/textbooks/export?id=999").status_code == 404
    assert client.get(url, params={"name": title}).content == data
    for name in ("unlisted", "../unlisted", "missing"):
        assert client.get(url, params={"name": name}).status_code == 404
    native = {"Authorization": "Bearer " + client.cookies[SESSION_COOKIE]}
    assert client.get(url, params={"id": 400}, headers=native).status_code == 403
    assert client.get("/api/textbooks/export?id=303", headers=native).status_code == 403
    assert client.get("/api/textbooks", headers=native).json()[2]["size"] == 0
    assert client.get("/api/textbooks/answers?id=400", headers=native).json()["60"]
