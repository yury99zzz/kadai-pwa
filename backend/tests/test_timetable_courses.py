"""コース一覧に、学部時間割の曜日時限と教室が載る（講義コードで照合）。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import get_db
from app.jobs import timetable_sync as ts
from app.google_sheets import SheetData
from app.main import app
from app.models import Course, Invite
from app.security import register_limiter

NOW = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)
HEADER = [
    "学科", "講義コード", "時間割連番", "授業名", "時間割担当教員", "開講期間",
    "曜日時限", "設置\n学年", "キャンパス", "使用教室", "コース・\n履修制限", "更新日",
]


def r(code: str, seq: int, slot: str, rooms: str, period: str = "4Q") -> list[str]:
    return ["土木", code, str(seq), "科目", "先生", period, slot, "２年", "津田沼", rooms, "", ""]


@pytest.fixture(autouse=True)
def _reset() -> Iterator[None]:
    register_limiter.reset()
    yield
    register_limiter.reset()


@pytest.fixture
def client(db: Session, session_factory: object) -> Iterator[TestClient]:
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def _login(client: TestClient, db: Session) -> None:
    db.add(Invite(code="ABC123", max_uses=5))
    db.flush()
    assert client.post("/api/register", json={"invite_code": "ABC123", "display_name": "太郎"}).status_code == 201


def _import(db: Session, *rows: list[str]) -> None:
    ts.sync_timetable(db, lambda: SheetData("令和８年度時間割_学部", "学部", [HEADER, *rows]), NOW)
    db.flush()


def _courses(client: TestClient) -> dict[str, dict]:
    res = client.get("/api/courses")
    assert res.status_code == 200, res.text
    return {c["name"]: c for c in res.json()}


def test_教室と曜日時限が載る(client: TestClient, db: Session) -> None:
    db.add(Course(id=1, name="水理学及び演習Ⅱ(4Q)", course_code="nu085-1-2026-1232026", first_synced_at=NOW))
    _import(db, r("1232026", 1, "月３", "39302"), r("1232026", 2, "月４", "39302"), r("1232026", 3, "木３", "39302"))
    _login(client, db)
    tt = _courses(client)["水理学及び演習Ⅱ(4Q)"]["timetable"]
    assert [(s["slot"], s["rooms"], s["certain"]) for s in tt] == [
        ("月3", "39号館302", True), ("月4", "39号館302", True), ("木3", "39号館302", True),
    ]


def test_回ごとに違う教室と複数教室の候補(client: TestClient, db: Session) -> None:
    db.add(Course(id=1, name="構造力学及び演習Ⅰ(1Q)", course_code="nu085-1-2026-1232009", first_synced_at=NOW))
    db.add(Course(id=2, name="科学基礎実験Ａ［土木］(4Q)", course_code="nu085-1-2026-1106036", first_synced_at=NOW))
    _import(
        db,
        r("1232009", 1, "火１", "39308", "1Q"), r("1232009", 2, "火２", "39308", "1Q"),
        r("1232009", 3, "金３", "39408", "1Q"), r("1232009", 4, "金４", "39408", "1Q"),
        r("1106036", 1, "水３", "53101 53102"),
    )
    _login(client, db)
    cs = _courses(client)
    assert [s["rooms"] for s in cs["構造力学及び演習Ⅰ(1Q)"]["timetable"]] == ["39号館308", "39号館308", "39号館408", "39号館408"]
    lab = cs["科学基礎実験Ａ［土木］(4Q)"]["timetable"][0]
    assert (lab["rooms"], lab["certain"]) == ("53号館101 または 53号館102", False)


def test_同じ名前でも講義コードが違えばクラスごとの教室(client: TestClient, db: Session) -> None:
    db.add(Course(id=1, name="水理学及び演習Ⅱ(4Q)", course_code="nu085-1-2026-1232026", first_synced_at=NOW))
    db.add(Course(id=2, name="水理学及び演習Ⅱ(4Q) B", course_code="nu085-1-2026-1232027", first_synced_at=NOW))
    _import(db, r("1232026", 1, "月３", "39302"), r("1232027", 1, "月３", "39307"))
    _login(client, db)
    cs = _courses(client)
    assert cs["水理学及び演習Ⅱ(4Q)"]["timetable"][0]["rooms"] == "39号館302"
    assert cs["水理学及び演習Ⅱ(4Q) B"]["timetable"][0]["rooms"] == "39号館307"


def test_時間割にないコースは空(client: TestClient, db: Session) -> None:
    db.add(Course(id=1, name="土木工学科", course_code="xu-08-2026-03001", first_synced_at=NOW))
    db.add(Course(id=2, name="コードなし", course_code=None, first_synced_at=NOW))
    db.add(Course(id=3, name="表にない", course_code="nu085-1-2026-9999999", first_synced_at=NOW))
    _import(db, r("1232026", 1, "月３", "39302"))
    _login(client, db)
    assert all(c["timetable"] == [] for c in _courses(client).values())


def test_シートから消えた科目は出さない(client: TestClient, db: Session) -> None:
    db.add(Course(id=1, name="測量学(3Q)", course_code="nu085-1-2026-1232020", first_synced_at=NOW))
    _import(db, r("1232020", 1, "月２", "39301"), r("1232021", 1, "月３", "39302"))
    _import(db, r("1232021", 1, "月３", "39302"))  # 1232020 が消えた（前回の行は is_active=False で残る）
    _login(client, db)
    assert _courses(client)["測量学(3Q)"]["timetable"] == []
