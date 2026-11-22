"""週の時間割表（GET /api/timetable/week）。自分が選んだコースだけを、曜日×時限に並べる。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import get_db
from app.google_sheets import SheetData
from app.jobs import timetable_sync as ts
from app.main import app
from app.models import Course, Invite, QuarterPeriod, User, UserCourse
from app.security import register_limiter

NOW = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)
HEADER = [
    "学科", "講義コード", "時間割連番", "授業名", "時間割担当教員", "開講期間",
    "曜日時限", "設置\n学年", "キャンパス", "使用教室", "コース・\n履修制限", "更新日",
]
PERIODS = [
    (date(2026, 4, 13), date(2026, 6, 3)),
    (date(2026, 6, 8), date(2026, 7, 24)),
    (date(2026, 9, 24), date(2026, 11, 11)),
    (date(2026, 11, 20), date(2027, 1, 25)),
]


def r(code: str, seq: int, name: str, slot: str, rooms: str, period: str = "4Q", teachers: str = "先生") -> list[str]:
    return ["土木", code, str(seq), name, teachers, period, slot, "２年", "津田沼", rooms, "", ""]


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


def setup(
    client: TestClient, db: Session, rows: list[list[str]], courses: list[Course],
    *, select_ids: list[int] | None = None,
) -> int:
    for q, (s, e) in enumerate(PERIODS, start=1):
        db.merge(QuarterPeriod(year=2026, quarter=q, start_date=s, end_date=e))
    for c in courses:
        db.add(c)
    db.add(Invite(code="ABC123", max_uses=5))
    db.flush()
    ts.sync_timetable(db, lambda: SheetData("令和８年度時間割_学部", "学部", [HEADER, *rows]), NOW)
    res = client.post("/api/register", json={"invite_code": "ABC123", "display_name": "太郎"})
    assert res.status_code == 201, res.text
    uid = res.json()["id"]
    # 登録の時に、今のQのコースが自動で選ばれる。テストでは選択を決め直す
    for uc in db.query(UserCourse).filter(UserCourse.user_id == uid).all():
        db.delete(uc)
    db.flush()
    for cid in select_ids if select_ids is not None else [c.id for c in courses]:
        db.add(UserCourse(user_id=uid, course_id=cid))
    db.flush()
    return uid


def course(cid: int, name: str, code: str | None, **kw) -> Course:
    return Course(id=cid, name=name, course_code=code, first_synced_at=NOW, term_year=2026, **kw)


def get(client: TestClient, **params: int) -> dict:
    res = client.get("/api/timetable/week", params=params)
    assert res.status_code == 200, res.text
    return res.json()


def names_in(w: dict) -> set[str]:
    return {c["name"] for day in w["cells"] for cell in day for c in cell}


def test_cells_are_laid_out_by_weekday_and_period(client: TestClient, db: Session) -> None:
    setup(
        client, db,
        [r("1232026", 1, "水理学", "月３", "39302"), r("1232026", 2, "水理学", "月４", "39302"), r("1232026", 3, "水理学", "木３", "39302")],
        [course(1, "水理学及び演習Ⅱ(4Q)", "nu085-1-2026-1232026", quarter=4, term_half="後")],
    )
    w = get(client, quarter=4)
    assert w["weekdays"] == ["月", "火", "水", "木", "金"] and w["quarter"] == 4 and w["year"] == 2026
    assert [p["no"] for p in w["periods"]] == [1, 2, 3, 4, 5, 6]
    assert (w["periods"][0]["start"], w["periods"][0]["end"]) == ("9:00", "10:40")
    assert (w["periods"][5]["start"], w["periods"][5]["end"]) == ("19:05", "20:45")
    assert [(c["name"], c["rooms"], c["certain"]) for c in w["cells"][0][2]] == [("水理学及び演習Ⅱ(4Q)", "39号館302", True)]
    assert w["cells"][0][3][0]["rooms"] == "39号館302"  # 月 4 限
    assert w["cells"][3][2][0]["name"] == "水理学及び演習Ⅱ(4Q)"  # 木 3 限
    assert w["cells"][1][0] == []  # 火 1 限は空
    assert w["missing_count"] == 0 and w["unscheduled"] == []


def test_only_my_selected_courses_and_only_the_chosen_quarter(client: TestClient, db: Session) -> None:
    setup(
        client, db,
        [
            r("1232026", 1, "水理学", "月３", "39302"),
            r("1232020", 1, "測量学", "月２", "39301", "3Q"),
            r("1232099", 1, "他人のクラス", "月１", "39305"),
        ],
        [
            course(1, "水理学(4Q)", "nu085-1-2026-1232026", quarter=4),
            course(2, "測量学(3Q)", "nu085-1-2026-1232020", quarter=3),
            course(3, "他人のクラス", "nu085-1-2026-1232099", quarter=4),
        ],
        select_ids=[1, 2],  # 3 は選んでいない
    )
    assert names_in(get(client, quarter=4)) == {"水理学(4Q)"}  # 3Q の測量学・選んでいない科目は出ない
    assert names_in(get(client, quarter=3)) == {"測量学(3Q)"}


def test_default_quarter_is_the_current_one(client: TestClient, db: Session) -> None:
    setup(client, db, [r("1232026", 1, "水理学", "月３", "39302")], [course(1, "水理学(4Q)", "nu085-1-2026-1232026", quarter=4)])
    w = client.get("/api/timetable/week").json()
    assert w["current_quarter"] is not None and w["quarter"] == w["current_quarter"]


def test_candidates_and_per_quarter_rooms(client: TestClient, db: Session) -> None:
    setup(
        client, db,
        [
            r("1106036", 1, "科学基礎実験Ａ", "水３", "53101 53102"),
            r("1213001", 1, "生産実習", "金５", "1Q 37803\n2Q 39508\n3Q 37404\n4Q 37604", "通年"),
        ],
        [
            course(1, "科学基礎実験Ａ［土木］(4Q)", "nu085-1-2026-1106036", quarter=4),
            course(2, "生産実習", "nu085-1-2026-1213001", term_half="通年"),
        ],
    )
    w = get(client, quarter=4)
    lab = w["cells"][2][2][0]
    assert (lab["rooms"], lab["certain"]) == ("53号館101 または 53号館102", False)
    prac = w["cells"][4][4][0]
    assert (prac["rooms"], prac["certain"]) == ("37号館604", True)  # 通年はそのQの教室だけを出す
    assert get(client, quarter=2)["cells"][4][4][0]["rooms"] == "39号館508"


def test_intensive_courses_are_listed_separately(client: TestClient, db: Session) -> None:
    setup(
        client, db,
        [r("1101999", 1, "日本を考える", "その他", "オンライン", "前学期集中")],
        [course(1, "日本を考える", "nu085-1-2026-1101999", term_half="前")],
    )
    w = get(client, quarter=1)
    assert all(not cell for day in w["cells"] for cell in day)
    assert [(u["name"], u["period_text"], u["rooms"]) for u in w["unscheduled"]] == [("日本を考える", "前学期集中", "オンライン")]
    assert get(client, quarter=4)["unscheduled"] == []  # 後学期のQには出ない


def test_courses_without_timetable_are_counted(client: TestClient, db: Session) -> None:
    setup(
        client, db, [r("1232026", 1, "水理学", "月３", "39302")],
        [
            course(1, "水理学(4Q)", "nu085-1-2026-1232026", quarter=4),
            course(2, "表にない(4Q)", "nu085-1-2026-9999999", quarter=4),
            course(3, "学科の連絡用", "xu-08-2026-03001"),
            course(4, "3Qの科目(3Q)", "nu085-1-2026-8888888", quarter=3),
        ],
    )
    assert get(client, quarter=4)["missing_count"] == 1  # 4Q で時間割が無いのは「表にない」だけ
    assert get(client, quarter=3)["missing_count"] == 1


def test_same_course_twice_in_one_slot_is_shown_once(client: TestClient, db: Session) -> None:
    setup(
        client, db,
        [r("1232026", 1, "水理学", "月３", "39302"), r("1232026", 2, "水理学", "月３", "39302")],
        [course(1, "水理学(4Q)", "nu085-1-2026-1232026", quarter=4)],
    )
    assert len(get(client, quarter=4)["cells"][0][2]) == 1


def test_requires_login_and_validates_quarter(client: TestClient, db: Session) -> None:
    assert client.get("/api/timetable/week").status_code == 401
    setup(client, db, [], [])
    assert client.get("/api/timetable/week", params={"quarter": 5}).status_code == 422
    assert get(client)["cells"] == [[[] for _ in range(6)] for _ in range(5)]


def test_other_peoples_selection_does_not_appear(client: TestClient, db: Session) -> None:
    uid = setup(
        client, db, [r("1232026", 1, "水理学", "月３", "39302")],
        [course(1, "水理学(4Q)", "nu085-1-2026-1232026", quarter=4)], select_ids=[],
    )
    other = User(display_name="他の人")
    db.add(other)
    db.flush()
    db.add(UserCourse(user_id=other.id, course_id=1))
    db.flush()
    assert uid != other.id
    assert names_in(get(client, quarter=4)) == set()  # 自分は何も選んでいない
