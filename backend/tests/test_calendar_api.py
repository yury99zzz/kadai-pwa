"""カレンダー（GET /api/calendar）と、運用者の授業日程の登録（/api/admin/academic-days）。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import Assignment, User, UserAssignmentState
from tests.test_timetable_week import _reset, client, course, r, setup  # noqa: F401  (fixture の再利用)

NOW = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)


def cal(client: TestClient, start: str, end: str) -> dict[str, dict]:
    res = client.get("/api/calendar", params={"start": start, "end": end})
    assert res.status_code == 200, res.text
    return {d["date"]: d for d in res.json()}


def _setup(client: TestClient, db: Session) -> int:
    return setup(
        client, db,
        [
            r("1232026", 1, "水理学", "月３", "39302"),
            r("1232026", 2, "水理学", "月４", "39302"),
            r("1232030", 1, "構造力学", "金１", "39301", "後学期"),
        ],
        [
            course(1, "水理学(4Q)", "nu085-1-2026-1232026", quarter=4, term_half="後"),
            course(2, "構造力学", "nu085-1-2026-1232030", term_half="後"),
        ],
    )


def test_classes_with_lesson_numbers_and_holiday_with_class(client: TestClient, db: Session) -> None:
    _setup(client, db)
    days = cal(client, "2026-11-20", "2026-11-30")
    mon = days["2026-11-23"]  # 勤労感謝の日・授業あり。4Q の月曜 1 回目
    assert mon["status"] == "class" and mon["holiday"] == "勤労感謝の日"
    assert mon["label"] == "勤労感謝の日・授業あり"
    assert [(c["period_no"], c["name"], c["lesson"]) for c in mon["classes"]] == [
        (3, "水理学(4Q)", "①・②"),
        (4, "水理学(4Q)", "①・②"),
    ]
    fri = days["2026-11-20"]  # 後学期の授業は学期の中の回（金曜 8 回目）
    assert [(c["name"], c["lesson"], c["start"]) for c in fri["classes"]] == [("構造力学", "⑧", "9:00")]
    assert days["2026-11-21"]["status"] == "off" and days["2026-11-21"]["classes"] == []
    assert days["2026-11-30"]["classes"][0]["lesson"] == "③・④"


def test_no_class_days_have_no_classes(client: TestClient, db: Session) -> None:
    _setup(client, db)
    days = cal(client, "2026-12-28", "2027-01-11")
    assert days["2026-12-28"]["status"] == "no_class" and days["2026-12-28"]["label"] == "冬休み"
    assert days["2026-12-28"]["classes"] == []
    assert days["2027-01-11"]["label"] == "成人の日" and days["2027-01-11"]["classes"] == []
    assert days["2027-01-01"]["holiday"] == "元日"


def test_deadlines_are_mine_grouped_by_jst_date(client: TestClient, db: Session) -> None:
    uid = _setup(client, db)
    # 11/24 23:59 JST = 11/24 14:59 UTC、11/25 0:30 JST = 11/24 15:30 UTC
    db.add(Assignment(id="a1", course_id=1, type="assignment", title="レポート1",
                      due_at=datetime(2026, 11, 24, 14, 59, tzinfo=timezone.utc), first_seen_at=NOW))
    db.add(Assignment(id="a2", course_id=1, type="quiz", title="小テスト",
                      due_at=datetime(2026, 11, 24, 15, 30, tzinfo=timezone.utc), first_seen_at=NOW))
    db.add(Assignment(id="a3", course_id=1, type="assignment", title="ミュート",
                      due_at=datetime(2026, 11, 24, 10, 0, tzinfo=timezone.utc), first_seen_at=NOW))
    db.flush()
    db.add(UserAssignmentState(user_id=uid, assignment_id="a3", muted_at=NOW))
    db.add(UserAssignmentState(user_id=uid, assignment_id="a1", done_at=NOW, done_source="manual"))
    db.flush()
    days = cal(client, "2026-11-24", "2026-11-25")
    assert [(d["id"], d["done"]) for d in days["2026-11-24"]["deadlines"]] == [("a1", True)]
    assert [(d["id"], d["type"]) for d in days["2026-11-25"]["deadlines"]] == [("a2", "quiz")]


def test_range_is_limited(client: TestClient, db: Session) -> None:
    _setup(client, db)
    assert client.get("/api/calendar", params={"start": "2026-01-01", "end": "2026-12-31"}).status_code == 422
    assert client.get("/api/calendar", params={"start": "2026-02-01", "end": "2026-01-01"}).status_code == 422


def test_admin_academic_days(client: TestClient, db: Session) -> None:
    uid = _setup(client, db)
    db.get(User, uid).is_admin = False  # 最初に登録した人は運用者になるので外す
    db.flush()
    assert client.get("/api/admin/academic-days").status_code == 403
    db.get(User, uid).is_admin = True
    db.flush()
    seeded = client.get("/api/admin/academic-days").json()
    assert any(d["title"] == "冬休み" for d in seeded)

    # 11/30（月）を休講日にすると、その日の授業が消え、次の月曜の回が繰り上がる
    res = client.post("/api/admin/academic-days", json={"start_date": "2026-11-30", "kind": "no_class", "title": "臨時休業"})
    assert res.status_code == 201, res.text
    new_id = res.json()["id"]
    days = cal(client, "2026-11-30", "2026-12-07")
    assert days["2026-11-30"]["status"] == "no_class" and days["2026-11-30"]["label"] == "臨時休業"
    assert days["2026-12-07"]["classes"][0]["lesson"] == "③・④"

    bad = client.post("/api/admin/academic-days", json={"start_date": "2026-12-01", "kind": "event", "title": "x", "as_weekday": 0})
    assert bad.status_code == 422
    assert client.delete(f"/api/admin/academic-days/{new_id}").status_code == 204
    assert cal(client, "2026-11-30", "2026-11-30")["2026-11-30"]["status"] == "class"
