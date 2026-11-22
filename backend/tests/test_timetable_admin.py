"""時間割の運営者向け API（状態の確認と「今すぐ取得」）、取り込みの警告、スケジューラへの登録。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import admin as admin_api
from app.config import Settings
from app.db import get_db
from app.google_sheets import GoogleAuthError, GoogleError, SheetData
from app.jobs import state
from app.jobs import timetable_sync as ts
from app.main import app
from app.models import Invite, Notification, PushSubscription, TimetableChange, User
from app.security import register_limiter

HEADER = [
    "学科", "講義コード", "時間割連番", "授業名", "時間割担当教員", "開講期間",
    "曜日時限", "設置\n学年", "キャンパス", "使用教室", "コース・\n履修制限", "更新日",
]
T0 = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)


def _sheet(rooms: str = "39302") -> SheetData:
    row = ["土木", "1232026", "1", "水理学及び演習Ⅱ", "先生", "4Q", "月３", "２年", "津田沼", rooms, "", ""]
    return SheetData("令和８年度時間割_学部", "学部", [HEADER, row])


class Fetcher:
    def __init__(self) -> None:
        self.data: SheetData = _sheet()
        self.error: Exception | None = None

    def __call__(self) -> SheetData:
        if self.error:
            raise self.error
        return self.data


@pytest.fixture
def fetcher() -> Fetcher:
    return Fetcher()


@pytest.fixture
def client(db: Session, session_factory: object, fetcher: Fetcher, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(
        admin_api,
        "get_settings",
        lambda: Settings(google_oauth_client_id="c", google_oauth_client_secret="s", google_refresh_token="r", timetable_sheet_id="X"),
    )
    register_limiter.reset()
    db.add(Invite(code="ABC123", max_uses=10))
    db.flush()
    app.state.session_factory = session_factory
    app.state.timetable_fetch = fetcher
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    app.state.timetable_fetch = None
    register_limiter.reset()


def _register(client: TestClient, db: Session, name: str, *, admin: bool = False) -> int:
    client.cookies.clear()
    res = client.post("/api/register", json={"invite_code": "ABC123", "display_name": name})
    assert res.status_code == 201, res.text
    uid = res.json()["id"]
    if admin:
        db.get(User, uid).is_admin = True
        db.commit()
    return uid


def test_運用者でなければ使えない(client: TestClient, db: Session) -> None:
    _register(client, db, "最初の登録者")  # 最初の登録者は自動で運用者
    _register(client, db, "友人")
    assert client.get("/api/admin/timetable").status_code == 403
    assert client.post("/api/admin/timetable/sync").status_code == 403


def test_今すぐ取得と状態(client: TestClient, db: Session, fetcher: Fetcher) -> None:
    _register(client, db, "運用者", admin=True)
    before = client.get("/api/admin/timetable").json()
    assert before["enabled"] is True and before["last_ok_at"] is None and before["row_count"] == 0

    res = client.post("/api/admin/timetable/sync")
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "ok" and res.json()["summary"]["total"] == 1

    st = client.get("/api/admin/timetable").json()
    assert st["year"] == 2026 and st["row_count"] == 1 and st["active_row_count"] == 1
    assert st["last_ok_at"] is not None and st["fail_count"] == 0 and st["pending_change_count"] == 0

    fetcher.data = _sheet("39308")
    assert client.post("/api/admin/timetable/sync").json()["summary"]["changed"] == 1
    assert client.get("/api/admin/timetable").json()["pending_change_count"] == 1


def test_今すぐ取得は同じ内容でも読み直す(client: TestClient, db: Session) -> None:
    _register(client, db, "運用者", admin=True)
    client.post("/api/admin/timetable/sync")
    again = client.post("/api/admin/timetable/sync").json()
    assert again["status"] == "ok" and again["summary"]["changed"] == 0  # unchanged にならず、解析し直す


def test_失敗は状態に出て成功で消える(client: TestClient, db: Session, fetcher: Fetcher) -> None:
    _register(client, db, "運用者", admin=True)
    fetcher.error = GoogleError("Sheets API HTTP 503")
    res = client.post("/api/admin/timetable/sync").json()
    assert res["status"] == "failed" and "503" in res["message"]
    st = client.get("/api/admin/timetable").json()
    assert st["fail_count"] == 1 and "503" in st["last_error"] and st["next_retry_at"] is not None

    fetcher.error = None
    assert client.post("/api/admin/timetable/sync").json()["status"] == "ok"
    st = client.get("/api/admin/timetable").json()
    assert st["fail_count"] == 0 and st["last_error"] is None and st["next_retry_at"] is None


def test_認可が無効なら状態に出て今すぐ取得で戻せる(client: TestClient, db: Session, fetcher: Fetcher) -> None:
    _register(client, db, "運用者", admin=True)
    fetcher.error = GoogleAuthError("更新トークンが使えない（invalid_grant）")
    assert client.post("/api/admin/timetable/sync").json()["status"] == "auth_invalid"
    assert client.get("/api/admin/timetable").json()["auth_invalid"] is True
    fetcher.error = None  # 再認可した
    assert client.post("/api/admin/timetable/sync").json()["status"] == "ok"
    assert client.get("/api/admin/timetable").json()["auth_invalid"] is False


def test_設定が無ければ409(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    _register(client, db, "運用者", admin=True)
    app.state.timetable_fetch = None
    monkeypatch.setattr(admin_api, "get_settings", lambda: Settings())
    res = client.post("/api/admin/timetable/sync")
    assert res.status_code == 409 and "GOOGLE_" in res.json()["detail"]
    assert client.get("/api/admin/timetable").json()["enabled"] is False


# ---- 運営者への警告 ---------------------------------------------------------------


def _admin_with_push(db: Session) -> int:
    admin = User(display_name="運用者", is_admin=True)
    db.add(admin)
    db.flush()
    db.add(PushSubscription(user_id=admin.id, endpoint="https://push.example/1", p256dh="p", auth="a"))
    db.flush()
    return admin.id


def _sender(sent: list[dict[str, Any]]):
    def send(_db: Session, user_id: int, **kw: Any) -> tuple[int, int]:
        sent.append({"user_id": user_id, **kw})
        return 1, 0

    return send


def test_警告は3回続けて失敗してから1日1回(db: Session) -> None:
    admin_id = _admin_with_push(db)
    sent: list[dict[str, Any]] = []
    boom = lambda: (_ for _ in ()).throw(GoogleError("Sheets API HTTP 503"))  # noqa: E731
    for i in range(2):
        ts.sync_timetable(db, boom, T0 + timedelta(hours=i))
        assert ts.notify_timetable_problem(db, T0 + timedelta(hours=i), _sender(sent)) == 0  # まだ 2 回
    ts.sync_timetable(db, boom, T0 + timedelta(hours=3))
    assert ts.notify_timetable_problem(db, T0 + timedelta(hours=3), _sender(sent)) == 1
    assert sent[0]["user_id"] == admin_id and "3回" in sent[0]["body"] and sent[0]["url"] == "/admin"
    # 同じ日の再警告はしない。24 時間たてば出る
    assert ts.notify_timetable_problem(db, T0 + timedelta(hours=10), _sender(sent)) == 0
    assert ts.notify_timetable_problem(db, T0 + timedelta(hours=28), _sender(sent)) == 1
    kinds = db.execute(select(Notification.kind)).scalars().all()
    assert kinds == ["admin", "admin"]


def test_認可の失敗はすぐ警告する(db: Session) -> None:
    _admin_with_push(db)
    sent: list[dict[str, Any]] = []
    out = ts.sync_timetable(db, lambda: (_ for _ in ()).throw(GoogleAuthError("invalid_grant")), T0)
    assert out.status == "auth_invalid"
    assert ts.notify_timetable_problem(db, T0, _sender(sent)) == 1
    assert "google_auth.py" in sent[0]["body"]


def test_成功していれば警告しない(db: Session) -> None:
    _admin_with_push(db)
    ts.sync_timetable(db, lambda: _sheet(), T0)
    assert ts.notify_timetable_problem(db, T0, _sender([])) == 0


# ---- スケジューラ ----------------------------------------------------------------


def test_設定があるときだけスケジューラに登録する(session_factory: object, monkeypatch: pytest.MonkeyPatch) -> None:
    import app.main as main

    def jobs_with(settings: Settings) -> set[str]:
        monkeypatch.setattr(main, "get_settings", lambda: settings)
        app.state.session_factory = session_factory
        with TestClient(app) as c:
            ids = {j.id for j in c.app.state.scheduler.get_jobs()}
        return ids

    assert "timetable" not in jobs_with(Settings())
    enabled = Settings(google_oauth_client_id="c", google_oauth_client_secret="s", google_refresh_token="r", timetable_sheet_id="X")
    assert "timetable" in jobs_with(enabled)


def test_ジョブは取る時刻でなければGoogleに触らない(session_factory: Any) -> None:
    calls: list[int] = []

    def fetch() -> SheetData:
        calls.append(1)
        return _sheet()

    assert ts.run_timetable_job(session_factory, T0, fetch=fetch).status == "ok"
    for minutes in (10, 20, 30, 60, 600):  # 10 分ごとに呼ばれても、同じ日は取りに行かない
        assert ts.run_timetable_job(session_factory, T0 + timedelta(minutes=minutes), fetch=fetch) is None
    assert len(calls) == 1
    assert ts.run_timetable_job(session_factory, T0 + timedelta(days=1, minutes=3), fetch=fetch).status == "unchanged"
    assert len(calls) == 2
    with session_factory() as db:
        assert state.get_dt(db, ts.LAST_OK_AT) == T0 + timedelta(days=1, minutes=3)
        assert db.execute(select(TimetableChange)).first() is None
