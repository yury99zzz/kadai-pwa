"""終わったQの課題・コースに印を付けて返す（表示で折りたたむため。データは消さない）。"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import get_db
from app.main import app
from app.models import Assignment, Course, Invite, QuarterPeriod, UserCourse
from app.security import register_limiter
from app.terms import today_jst

NOW = datetime.now(timezone.utc)
YEAR = today_jst(NOW).year
TODAY = today_jst(NOW)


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


@pytest.fixture
def world(client: TestClient, db: Session) -> dict[str, int]:
    """今日が YEAR 年度の3Q。コース：今の3Q / 終わった2Q / 前年度の3Q / 学期なし。"""
    db.query(QuarterPeriod).delete()  # マイグレーションが入れる2026年度の初期値を外す
    db.flush()
    db.add(QuarterPeriod(year=YEAR, quarter=3, start_date=TODAY - timedelta(days=10), end_date=TODAY + timedelta(days=10)))
    db.add(Invite(code="ABC123", max_uses=5))
    specs = [
        (1, "今のQ", YEAR, 3), (2, "終わったQ", YEAR, 2), (3, "前年度", YEAR - 1, 3), (4, "学科の連絡", None, None),
    ]
    for cid, name, year, q in specs:
        db.add(Course(id=cid, name=name, first_synced_at=NOW, term_year=year, quarter=q,
                      term_half=None if q is None else ("前" if q <= 2 else "後")))
    db.flush()
    for cid, *_ in specs:
        db.add(Assignment(id=f"assignment:{cid}", course_id=cid, type="assignment", title=f"課題{cid}",
                          due_at=NOW - timedelta(days=3), first_seen_at=NOW))
    db.flush()
    res = client.post("/api/register", json={"invite_code": "ABC123", "display_name": "太郎"})
    assert res.status_code == 201, res.text
    uid = res.json()["id"]
    for uc in db.query(UserCourse).filter(UserCourse.user_id == uid).all():
        db.delete(uc)
    db.flush()
    for cid, *_ in specs:
        db.add(UserCourse(user_id=uid, course_id=cid))
    db.flush()
    return {"uid": uid}


def test_課題は終わったQと前年度のコースだけis_pastが付く(client: TestClient, world: dict) -> None:
    got = {a["title"]: a["is_past"] for a in client.get("/api/assignments?status=pending").json()}
    assert got == {"課題1": False, "課題2": True, "課題3": True, "課題4": False}


def test_提出済みにしても記録は残りis_pastで見分けられる(client: TestClient, world: dict) -> None:
    for i in (1, 2, 3):
        assert client.put(f"/api/assignments/assignment:{i}/done").status_code in (200, 204)
    done = {a["title"]: a["is_past"] for a in client.get("/api/assignments?status=done").json()}
    # 過去のQの提出済みも消えずに返る（画面が折りたたむ）
    assert done == {"課題1": False, "課題2": True, "課題3": True}


def test_ミュートも同じく印が付く(client: TestClient, world: dict) -> None:
    for i in (1, 2):
        assert client.put(f"/api/assignments/assignment:{i}/mute").status_code in (200, 204)
    muted = {a["title"]: a["is_past"] for a in client.get("/api/assignments?status=muted").json()}
    assert muted == {"課題1": False, "課題2": True}


def test_Qの日程が未入力なら過去扱いにしない(client: TestClient, db: Session, world: dict) -> None:
    db.query(QuarterPeriod).delete()
    db.flush()
    assert not any(a["is_past"] for a in client.get("/api/assignments?status=pending").json())


def test_管理画面のコース一覧にもis_pastが付く(client: TestClient, db: Session, world: dict) -> None:
    from app.models import User

    db.get(User, world["uid"]).is_admin = True
    db.flush()
    got = {c["name"]: c["is_past"] for c in client.get("/api/admin/courses").json()}
    assert got == {"今のQ": False, "終わったQ": True, "前年度": True, "学科の連絡": False}
