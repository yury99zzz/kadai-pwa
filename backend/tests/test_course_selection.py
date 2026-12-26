"""受講コースの自動判別（spec「受講コースの自動判別」）。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.course_selection import AUTO_SELECT_QUARTER, run_auto_selection
from app.db import get_db
from app.jobs import state
from app.jobs.sync import upsert_courses
from app.main import app
from app.models import CanvasLink, CanvasLinkCourse, Course, Invite, User, UserCourse
from app.security import register_limiter
from app.terms import current_quarter_from_db

# 2026年度 3Q の中（日本時間 9/29 10:00）
IN_Q3 = datetime(2026, 9, 29, 1, 0, tzinfo=timezone.utc)
# 3Qと4Qの間の休み（日本時間 11/15）→ 今のQは4Q
IN_BREAK = datetime(2026, 11, 15, 1, 0, tzinfo=timezone.utc)


def _course(cid: int, quarter: int | None, *, year: int = 2026, admin: bool = True) -> Course:
    half = None if quarter is None else ("前" if quarter <= 2 else "後")
    return Course(
        id=cid,
        name=f"コース{cid}",
        first_synced_at=IN_Q3,
        term_year=year if quarter else None,
        term_half=half,
        quarter=quarter,
        admin_enrolled=admin,
    )


def _selected(db: Session, user_id: int) -> set[int]:
    return set(
        db.execute(select(UserCourse.course_id).where(UserCourse.user_id == user_id)).scalars()
    )


@pytest.fixture
def courses(db: Session) -> None:
    """3Q が2つ、4Q が1つ、2Q が1つ、学科の連絡用が1つ、前年度の3Qが1つ。"""
    db.add_all(
        [
            _course(31, 3),
            _course(32, 3),
            _course(41, 4),
            _course(21, 2),
            _course(90, None),
            _course(2531, 3, year=2025),
        ]
    )
    db.flush()


@pytest.fixture
def user(db: Session) -> User:
    u = User(display_name="友人")
    db.add(u)
    db.flush()
    return u


def test_初回は終わっていないコースが入る(db: Session, courses: None, user: User) -> None:
    added = run_auto_selection(db, IN_Q3)
    # 今のQ・これからのQ・期間のないコース。終わったQと前年度は入らない
    assert _selected(db, user.id) == {31, 32, 41, 90}
    assert added == 4
    assert state.get_value(db, AUTO_SELECT_QUARTER) == "2:2026-3"


def test_手で外したコースは同じQの間は戻らない(db: Session, courses: None, user: User) -> None:
    run_auto_selection(db, IN_Q3)
    db.execute(UserCourse.__table__.delete().where(UserCourse.course_id == 32))
    run_auto_selection(db, IN_Q3)
    run_auto_selection(db, IN_Q3)
    assert _selected(db, user.id) == {31, 41, 90}


def test_Qが切り替わったら次のQを足し終わったQは外さない(
    db: Session, courses: None, user: User
) -> None:
    run_auto_selection(db, IN_Q3)
    run_auto_selection(db, IN_BREAK)
    assert _selected(db, user.id) == {31, 32, 41, 90}
    assert state.get_value(db, AUTO_SELECT_QUARTER) == "2:2026-4"


def test_新しく見つかった今のQのコースを足す(db: Session, courses: None, user: User) -> None:
    run_auto_selection(db, IN_Q3)
    db.add(_course(33, 3))
    db.add(_course(42, 4))
    db.flush()
    run_auto_selection(db, IN_Q3, changed_course_ids={33, 42})
    assert _selected(db, user.id) == {31, 32, 33, 41, 42, 90}


def test_非表示のコースは入れない(db: Session, courses: None, user: User) -> None:
    db.get(Course, 32).is_hidden = True
    db.flush()
    run_auto_selection(db, IN_Q3)
    assert _selected(db, user.id) == {31, 41, 90}


def test_連携していない人には運用者のコースだけ(db: Session, courses: None, user: User) -> None:
    db.add(_course(35, 3, admin=False))  # 友人のトークンでだけ見えるコース
    db.flush()
    run_auto_selection(db, IN_Q3)
    assert _selected(db, user.id) == {31, 32, 41, 90}


def test_連携している人には本人が受講しているコースだけ(
    db: Session, courses: None, user: User
) -> None:
    db.add(_course(35, 3, admin=False))
    db.add(CanvasLink(user_id=user.id, token_enc="x", canvas_user_id=1))
    db.flush()
    db.add_all([CanvasLinkCourse(user_id=user.id, course_id=c) for c in (32, 35, 41)])
    db.flush()
    run_auto_selection(db, IN_Q3)
    assert _selected(db, user.id) == {32, 35, 41}


# --- コース一覧の取得での年度・学期・Qの解析 ---


def test_コース一覧の学期からQを解析し_初めて分かったコースを返す(db: Session) -> None:
    # 移行前からあるコース（年度・学期・Qが空）
    db.add(Course(id=1, name="測量学(3Q)", first_synced_at=IN_Q3))
    db.flush()
    raw = [
        {"id": 1, "name": "測量学(3Q)", "course_code": "nu085-1-2026-1", "term": {"name": "2026後学期"}},
        {"id": 2, "name": "技術者倫理(1Q)", "course_code": "nu085-1-2026-2", "term": {"name": "2026前学期"}},
        {"id": 3, "name": "土木工学科", "course_code": "xu-08-2026-3", "term": {"name": "デフォルトの期間"}},
    ]
    classified: list[int] = []
    new_ids = upsert_courses(db, raw, IN_Q3, classified=classified)
    assert new_ids == [2, 3]
    assert classified == [1]
    c1 = db.get(Course, 1)
    assert (c1.term_year, c1.term_half, c1.quarter, c1.admin_enrolled) == (2026, "後", 3, True)
    assert db.get(Course, 3).quarter is None

    # 2回目はもう「初めて分かった」にならない
    classified2: list[int] = []
    upsert_courses(db, raw, IN_Q3, classified=classified2)
    assert classified2 == []


# --- API ---


@pytest.fixture(autouse=True)
def _reset_rate_limit() -> Iterator[None]:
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


def _register(client: TestClient, name: str = "そういち") -> dict:
    res = client.post("/api/register", json={"invite_code": "ABC123", "display_name": name})
    assert res.status_code == 201, res.text
    return res.json()


def test_運用者が登録すると受講コースが最初から入る(client: TestClient, db: Session) -> None:
    # API は実際の今日で判定するので、今日の Q に合わせてコースを作る
    cur = current_quarter_from_db(db)
    assert cur is not None
    db.add(Invite(code="ABC123", max_uses=5))
    db.add(_course(1, cur.quarter, year=cur.year))
    db.add(_course(2, cur.quarter, year=cur.year - 1))  # 前年度の授業は入らない
    c3 = _course(3, None)
    c3.is_default = True  # 運用者の初期選択も引き続き効く
    db.add(c3)
    db.flush()

    me = _register(client)
    assert _selected(db, me["id"]) == {1, 3}

    listed = client.get("/api/courses").json()
    # 今のQが先頭
    assert listed[0]["id"] == 1
    assert listed[0]["is_current"] is True
    assert listed[0]["term_label"] == f"{cur.year}年度 {cur.quarter}Q"
    by_id = {c["id"]: c for c in listed}
    assert by_id[3]["term_label"] is None
    assert 2 not in by_id  # 一覧は自分のコースだけ


def test_運用者はQの期間を見て年度ごとに入れ替えられる(client: TestClient, db: Session) -> None:
    db.add(Invite(code="ABC123", max_uses=5))
    db.flush()
    _register(client)  # 最初の人が運用者

    got = client.get("/api/admin/quarters").json()
    assert [p["quarter"] for p in got["periods"] if p["year"] == 2026] == [1, 2, 3, 4]
    assert got["current"] is not None

    body = {
        "year": 2027,
        "periods": [
            {"quarter": 1, "start_date": "2027-04-12", "end_date": "2027-06-02"},
            {"quarter": 2, "start_date": "2027-06-07", "end_date": "2027-07-23"},
            {"quarter": 3, "start_date": "2027-09-24", "end_date": "2027-11-10"},
            {"quarter": 4, "start_date": "2027-11-19", "end_date": "2028-01-24"},
        ],
    }
    res = client.put("/api/admin/quarters", json=body)
    assert res.status_code == 200, res.text
    assert len([p for p in res.json()["periods"] if p["year"] == 2027]) == 4

    # 重なりは弾く
    bad = {**body, "periods": [dict(p) for p in body["periods"]]}
    bad["periods"][1]["start_date"] = "2027-06-01"
    assert client.put("/api/admin/quarters", json=bad).status_code == 400
    # 同じQが2つは弾く
    dup = {**body, "periods": [dict(p) for p in body["periods"]]}
    dup["periods"][3]["quarter"] = 3
    assert client.put("/api/admin/quarters", json=dup).status_code == 400


def test_メンバーはQの期間を変えられない(client: TestClient, db: Session) -> None:
    db.add(Invite(code="ABC123", max_uses=5))
    db.flush()
    _register(client, "運用者")
    client.cookies.clear()
    _register(client, "友人")
    assert client.get("/api/admin/quarters").status_code == 403
