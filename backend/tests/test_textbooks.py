"""PDFを配信せず、教材一覧と紙面別の補助データだけを返す。"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import textbooks as textbooks_api
from app.db import get_db
from app.main import app
from conftest import existing_login
from app.models import Invite, User
from app.security import register_limiter
from app.textbook_answers import SCIENCE_ENGLISH_TITLE


@pytest.fixture
def client(
    db: Session, session_factory: Any, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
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
    assert set(answers) == {
        "61", "63", "65", "67", "70", "73", "75", "77", "83", "85",
        "87", "89", "95", "97", "99", "103", "105", "107", "109",
        # 本文ページ（単語の意味だけ）
        "60", "62", "64", "66", "72", "74", "76", "82", "84", "86",
        "88", "94", "96", "98", "102", "104", "106", "108",
    }
    assert answers["61"]["Practice A"] == ["neutral", "negatively", "positively", "imbalance"]
    assert "imbalance［インバランス］（名）：不均衡、アンバランス" in answers["60"]["本文の単語（出てくる順）"]
