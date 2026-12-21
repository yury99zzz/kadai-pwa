"""取得ジョブの差分反映（spec「Canvas連携仕様」の差分の扱い）。

現在時刻は引数で渡し、時計に依存しないようにする。
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.canvas.client import PlannerItem
from app.db import create_db_engine
from app.jobs.sync import apply_planner_items, sync_once, upsert_courses
from app.models import Assignment, Base, Course

NOW = datetime(2026, 9, 28, 12, 0, tzinfo=timezone.utc)
COURSE_ID = 108166


def item(
    canvas_id: int = 1,
    *,
    due_at: datetime | None = NOW + timedelta(days=1),
    ptype: str = "assignment",
    title: str = "課題No.1",
    course_id: int = COURSE_ID,
    updated_at: datetime | None = NOW,
) -> PlannerItem:
    return PlannerItem(
        assignment_id=f"{ptype}:{canvas_id}",
        canvas_id=canvas_id,
        type=ptype,
        course_id=course_id,
        title=title,
        due_at=due_at,
        html_url=f"https://nu.instructure.com/courses/{course_id}/assignments/{canvas_id}",
        canvas_updated_at=updated_at,
        submitted=False,
    )


def _add_course(db: Session, course_id: int = COURSE_ID, first_synced_at: datetime = NOW) -> Course:
    course = Course(
        id=course_id, name=f"コース {course_id}", first_synced_at=first_synced_at, is_active=True
    )
    db.add(course)
    db.flush()
    return course


def test_新しい課題が入る(db: Session) -> None:
    _add_course(db, first_synced_at=NOW - timedelta(days=30))
    result = apply_planner_items(db, [item()], NOW)

    assert result.created == ["assignment:1"]
    row = db.get(Assignment, "assignment:1")
    assert row is not None
    assert row.course_id == COURSE_ID
    assert row.due_at == NOW + timedelta(days=1)
    assert row.first_seen_at == NOW
    assert row.deleted_at is None


def test_コースが未登録なら作る(db: Session) -> None:
    result = apply_planner_items(db, [item(course_id=999)], NOW)
    assert 999 in result.new_courses
    assert db.get(Course, 999) is not None


def test_締切の変更が反映される(db: Session) -> None:
    _add_course(db, first_synced_at=NOW - timedelta(days=30))
    apply_planner_items(db, [item()], NOW)

    new_due = NOW + timedelta(days=3)
    result = apply_planner_items(db, [item(due_at=new_due)], NOW + timedelta(minutes=1))

    assert result.due_changed == ["assignment:1"]
    assert result.created == []
    assert db.get(Assignment, "assignment:1").due_at == new_due


def test_締切が同じなら変更にしない(db: Session) -> None:
    _add_course(db, first_synced_at=NOW - timedelta(days=30))
    apply_planner_items(db, [item()], NOW)
    result = apply_planner_items(db, [item(title="題名だけ変更")], NOW + timedelta(minutes=1))

    assert result.due_changed == []
    assert db.get(Assignment, "assignment:1").title == "題名だけ変更"


def test_返ってこなくなった課題に削除フラグが立つ(db: Session) -> None:
    _add_course(db, first_synced_at=NOW - timedelta(days=30))
    apply_planner_items(db, [item(1), item(2)], NOW)

    later = NOW + timedelta(minutes=1)
    result = apply_planner_items(db, [item(1)], later)

    assert result.deleted == ["assignment:2"]
    assert db.get(Assignment, "assignment:2").deleted_at == later
    # 物理削除はしない
    assert db.get(Assignment, "assignment:2") is not None
    assert db.get(Assignment, "assignment:1").deleted_at is None


def test_取得範囲より前の課題は削除しない(db: Session) -> None:
    """Planner は start_date より前の締切を返さないので、消えたとは判断しない。"""
    _add_course(db, first_synced_at=NOW - timedelta(days=30))
    old_due = NOW - timedelta(days=10)
    db.add(
        Assignment(
            id="assignment:99",
            course_id=COURSE_ID,
            type="assignment",
            title="ずっと前の課題",
            due_at=old_due,
            first_seen_at=old_due,
        )
    )
    db.flush()

    result = apply_planner_items(db, [item(1)], NOW)

    assert "assignment:99" not in result.deleted
    assert db.get(Assignment, "assignment:99").deleted_at is None


def test_締切なしの課題は削除しない(db: Session) -> None:
    _add_course(db, first_synced_at=NOW - timedelta(days=30))
    db.add(
        Assignment(
            id="assignment:98",
            course_id=COURSE_ID,
            type="assignment",
            title="締切なし",
            due_at=None,
            first_seen_at=NOW,
        )
    )
    db.flush()

    result = apply_planner_items(db, [item(1)], NOW)
    assert result.deleted == []


def test_戻ってきた課題は復活する(db: Session) -> None:
    _add_course(db, first_synced_at=NOW - timedelta(days=30))
    apply_planner_items(db, [item(1)], NOW)
    apply_planner_items(db, [], NOW + timedelta(minutes=1))
    assert db.get(Assignment, "assignment:1").deleted_at is not None

    result = apply_planner_items(db, [item(1)], NOW + timedelta(minutes=2))
    assert result.restored == ["assignment:1"]
    assert db.get(Assignment, "assignment:1").deleted_at is None


def test_新しいコースの初回取得は新着扱いにしない(db: Session) -> None:
    """spec：そのコースの課題を全部「新着」にしない。

    印として first_seen_at を courses.first_synced_at と同じ値にする。
    """
    course = _add_course(db, first_synced_at=NOW)
    result = apply_planner_items(db, [item(1)], NOW, new_course_ids={COURSE_ID})

    row = db.get(Assignment, "assignment:1")
    assert result.created == ["assignment:1"]
    assert row.first_seen_at == course.first_synced_at

    # 2回目以降に出た課題は新着扱い（first_seen_at が first_synced_at と違う）
    later = NOW + timedelta(hours=1)
    apply_planner_items(db, [item(1), item(2)], later)
    assert db.get(Assignment, "assignment:2").first_seen_at == later


def test_quiz_と_assignment_は別物として扱う(db: Session) -> None:
    _add_course(db, first_synced_at=NOW - timedelta(days=30))
    result = apply_planner_items(db, [item(100), item(100, ptype="quiz")], NOW)
    assert sorted(result.created) == ["assignment:100", "quiz:100"]


def test_コース一覧の反映(db: Session) -> None:
    raw = [
        {"id": 1, "name": "測量学(3Q)", "course_code": "nu085-1"},
        {"id": 2, "name": "測量実習(3Q)", "course_code": "nu085-2"},
    ]
    new_ids = upsert_courses(db, raw, NOW)
    assert sorted(new_ids) == [1, 2]

    # 運用者が付けた表示名・非表示・初期選択は上書きしない
    course = db.get(Course, 1)
    course.display_name = "測量"
    course.is_hidden = True
    course.is_default = True
    db.flush()

    upsert_courses(db, [{"id": 1, "name": "測量学(3Q) 改", "course_code": "nu085-1"}], NOW)
    course = db.get(Course, 1)
    assert course.display_name == "測量"
    assert course.is_hidden is True
    assert course.is_default is True
    assert course.name == "測量学(3Q) 改"
    # 一覧から消えたコースは非アクティブにする
    assert db.get(Course, 2).is_active is False


class FakeClient:
    """Canvas の代わり。詳細を聞かれるたびに on_detail を呼ぶ。"""

    def __init__(self, items: list[PlannerItem], on_detail=None) -> None:  # noqa: ANN001
        self.items = items
        self.on_detail = on_detail
        self.asked: list[int] = []

    async def fetch_courses(self) -> list[dict]:
        return [{"id": COURSE_ID, "name": "構造力学", "course_code": "X"}]

    async def fetch_planner_items(self, **_k: object) -> list[PlannerItem]:
        return self.items

    async def fetch_assignment_detail(self, _c: int, n: int) -> dict:
        self.asked.append(n)
        if self.on_detail:
            self.on_detail()
        return {"description": f"説明{len(self.asked)}", "unlock_at": None, "submission_types": ["online_upload"]}


def test_Canvasを待っている間はDBの書き込みの錠を持たない(tmp_path) -> None:  # noqa: ANN001
    """取得の途中でも、画面の操作（別の接続の書き込み）が待たされずに通る。"""
    engine = create_db_engine(f"sqlite:///{(tmp_path / 'lock.db').as_posix()}")
    Base.metadata.create_all(engine)
    wrote: list[bool] = []

    def write_from_screen() -> None:
        with engine.connect() as other:
            other.exec_driver_sql("PRAGMA busy_timeout=0")  # 錠があればすぐ失敗する
            other.exec_driver_sql("INSERT INTO sync_state(key, value, updated_at) VALUES (?, 'x', '2026-01-01')", (f"k{len(wrote)}",))
            other.commit()
        wrote.append(True)

    with Session(engine, autoflush=False) as db:
        asyncio.run(sync_once(db, FakeClient([item(1), item(2)], write_from_screen), NOW))  # type: ignore[arg-type]
        db.commit()
        assert len(wrote) == 2
        assert db.get(Assignment, "assignment:2").description is not None
    engine.dispose()


def test_Canvas側で更新された課題は詳細を取り直し_変わらなければ取らない(db: Session) -> None:
    def run(updated_at: datetime, now: datetime) -> list[int]:
        c = FakeClient([item(1, updated_at=updated_at)])
        asyncio.run(sync_once(db, c, now, sync_courses=False))  # type: ignore[arg-type]
        return c.asked

    assert run(NOW, NOW) == [1]
    assert run(NOW, NOW + timedelta(minutes=1)) == []
    assert run(NOW + timedelta(hours=1), NOW + timedelta(hours=1)) == [1]
    assert run(NOW + timedelta(hours=1), NOW + timedelta(hours=2)) == []


def test_一度に取りきれなかった更新は次の回に取る(db: Session) -> None:
    items = [item(n) for n in range(1, 13)]
    for k in range(2):
        asyncio.run(sync_once(db, FakeClient(items), NOW + timedelta(minutes=k), sync_courses=False))  # type: ignore[arg-type]
    later = [item(n, updated_at=NOW + timedelta(hours=1)) for n in range(1, 13)]
    asked: list[int] = []
    for k in range(3):
        c = FakeClient(later)
        asyncio.run(sync_once(db, c, NOW + timedelta(hours=1, minutes=k), sync_courses=False))  # type: ignore[arg-type]
        asked.append(len(c.asked))
    assert asked == [10, 2, 0]
