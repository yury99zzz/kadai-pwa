"""/healthz（spec「運用・監視」）。最終取得が15分以上前なら 503 を返す。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import get_db
from app.jobs import state
from app.main import app

NOW = datetime.now(timezone.utc)


@pytest.fixture
def client(db: Session, session_factory: object) -> Iterator[TestClient]:
    # テスト用の DB を使わせる
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_一度も取得していなければ503(client: TestClient) -> None:
    res = client.get("/healthz")
    assert res.status_code == 503
    assert res.json()["last_sync_age_sec"] is None


def test_直近に取得できていれば200(client: TestClient, db: Session) -> None:
    state.record_success(db, NOW - timedelta(minutes=1), 60)
    res = client.get("/healthz")
    assert res.status_code == 200
    assert res.json()["status"] == "ok"


def test_最終取得が15分以上前なら503(client: TestClient, db: Session) -> None:
    state.record_success(db, NOW - timedelta(minutes=16), 60)
    res = client.get("/healthz")
    assert res.status_code == 503
    assert res.json()["status"] == "stale"


def test_間隔を10分に延ばしていても誤警告しない(client: TestClient, db: Session) -> None:
    """延長は最大10分なので、14分前の取得なら 200 のまま。"""
    state.record_success(db, NOW - timedelta(minutes=14), 60)
    assert client.get("/healthz").status_code == 200


def test_トークンが無効なら503(client: TestClient, db: Session) -> None:
    state.record_success(db, NOW, 60)
    state.mark_token_invalid(db, True)
    res = client.get("/healthz")
    assert res.status_code == 503
    assert res.json()["token_invalid"] is True


def test_HEADでも答える(client: TestClient, db: Session) -> None:
    """UptimeRobot は既定で HEAD を投げる。405 を返すと落ちていると誤判定される。"""
    state.record_success(db, NOW - timedelta(minutes=1), 60)
    assert client.head("/healthz").status_code == 200

    state.record_success(db, NOW - timedelta(minutes=30), 60)
    assert client.head("/healthz").status_code == 503


def test_通知の判定が10分以上うまく終わっていなければ503(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import main

    state.record_success(db, NOW - timedelta(minutes=1), 60)
    monkeypatch.setattr(main.notify_health, "last_ok", datetime.now(timezone.utc) - timedelta(minutes=9))
    assert client.get("/healthz").status_code == 200
    monkeypatch.setattr(main.notify_health, "last_ok", datetime.now(timezone.utc) - timedelta(minutes=11))
    res = client.get("/healthz")
    assert res.status_code == 503
    assert res.json()["last_notify_age_sec"] >= 600


def test_通信のURLは記録に残さない() -> None:
    import logging

    import app.main  # noqa: F401

    for name in ("httpx", "httpcore"):
        assert not logging.getLogger(name).isEnabledFor(logging.INFO), name
