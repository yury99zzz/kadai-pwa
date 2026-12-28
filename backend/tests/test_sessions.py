"""ログインしている端末の一覧と、遠くからのログアウト（spec「セキュリティ・プライバシー」）。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.me import device_name
from app.db import get_db
from app.main import app
from app.models import IosDevice, PushSubscription, User, UserSession
from app.security import SESSION_COOKIE, hash_token

IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Safari/604.1"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"


@pytest.fixture
def two(db: Session, session_factory: object) -> Iterator[dict]:
    me, other = User(display_name="自分"), User(display_name="他人")
    db.add_all([me, other])
    db.flush()
    rows = {}
    for key, user, ua in (("phone", me, IPHONE), ("pc", me, WINDOWS), ("other", other, IPHONE)):
        rows[key] = UserSession(user_id=user.id, token_hash=hash_token(key), user_agent=ua)
        db.add(rows[key])
    db.commit()
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    try:
        yield {"db": db, "me": me, **rows}
    finally:
        app.dependency_overrides.clear()


def client(token: str) -> TestClient:
    c = TestClient(app)
    c.cookies.set(SESSION_COOKIE, token)
    return c


def test_自分の端末だけが今の端末を先頭に並ぶ(two: dict) -> None:
    rows = client("pc").get("/api/me/sessions").json()
    assert [(r["device"], r["is_current"]) for r in rows] == [("Windows（Chrome）", True), ("iPhone（Safari）", False)]
    assert "token" not in str(rows) and "user_agent" not in str(rows)


def test_別の端末をログアウトさせると通知も止まる(two: dict) -> None:
    db = two["db"]
    phone = client("phone")
    body = {"endpoint": "https://push.example/phone", "p256dh": "k", "auth": "a", "user_agent": IPHONE}
    assert phone.post("/api/push/subscriptions", json=body).status_code == 204
    db.add(PushSubscription(user_id=two["me"].id, endpoint="https://push.example/pc", p256dh="k", auth="a",
                            user_agent=WINDOWS, session_id=two["pc"].id))
    db.add(IosDevice(user_id=two["me"].id, session_id=two["phone"].id))
    db.commit()

    pc = client("pc")
    assert pc.delete(f"/api/me/sessions/{two['phone'].id}").status_code == 204
    assert phone.get("/api/me").status_code == 401
    assert pc.get("/api/me").status_code == 200
    left = db.execute(select(PushSubscription.endpoint)).scalars().all()
    assert left == ["https://push.example/pc"]
    assert db.execute(select(IosDevice)).scalars().all() == []


def test_つながりを記録する前の送り先は同じ名乗りの分を消す(two: dict) -> None:
    db = two["db"]
    for name, ua in (("old-phone", IPHONE), ("old-pc", WINDOWS)):
        db.add(PushSubscription(user_id=two["me"].id, endpoint=f"https://push.example/{name}", p256dh="k", auth="a", user_agent=ua))
    db.commit()
    assert client("pc").delete(f"/api/me/sessions/{two['phone'].id}").status_code == 204
    assert db.execute(select(PushSubscription.endpoint)).scalars().all() == ["https://push.example/old-pc"]


def test_他人の端末は消せない(two: dict) -> None:
    assert client("pc").delete(f"/api/me/sessions/{two['other'].id}").status_code == 404
    assert client("other").get("/api/me").status_code == 200


def test_1年使っていない端末は無効になる(two: dict) -> None:
    two["phone"].last_seen_at = datetime.now(timezone.utc) - timedelta(days=366)
    two["db"].commit()
    assert client("phone").get("/api/me").status_code == 401


@pytest.mark.parametrize(
    ("ua", "expected"),
    [(None, "不明な端末"), ("KadaiApp/1 CFNetwork/1", "iPhone のアプリ"), (IPHONE, "iPhone（Safari）")],
)
def test_端末の名前(ua: str | None, expected: str) -> None:
    assert device_name(ua) == expected


@pytest.fixture(autouse=True)
def push_key(monkeypatch):
    from cryptography.fernet import Fernet
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "canvas_token_key", Fernet.generate_key().decode())
