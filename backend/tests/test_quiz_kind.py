"""小テストの種類（assignments.quiz_kind）：詳細の取得で決まり、取っていない課題は少しずつ埋まる。"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest
from sqlalchemy.orm import Session

from app.canvas.client import PlannerItem
from app.jobs.sync import SyncResult, _needs_detail, collect_details, quiz_kind_of, store_details
from app.models import Assignment, Course

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)


def item(n: int, type_: str = "assignment") -> PlannerItem:
    return PlannerItem(
        assignment_id=f"{type_}:{n}", canvas_id=n, type=type_, course_id=1, title=f"課題{n}",
        due_at=None, html_url=None, canvas_updated_at=NOW, submitted=False,
    )


@pytest.mark.parametrize(
    ("item_type", "detail", "expected"),
    [
        ("quiz", {}, "classic"),  # Planner が quiz として返すものはクラシッククイズ
        ("assignment", {"is_quiz_assignment": True}, "classic"),
        ("assignment", {"is_quiz_lti_assignment": True}, "new"),
        ("assignment", {"is_quiz_lti_assignment": False, "is_quiz_assignment": False}, "none"),
        ("assignment", {}, "none"),
    ],
)
def test_詳細から小テストの種類を決める(item_type: str, detail: dict, expected: str) -> None:
    assert quiz_kind_of(item_type, detail) == expected


def test_詳細を取ると種類が入る(db: Session) -> None:
    db.add(Course(id=1, name="c", first_synced_at=NOW))
    db.flush()
    items = [item(1), item(2), item(3, "quiz")]
    for it in items:
        db.add(Assignment(id=it.assignment_id, course_id=1, type=it.type, title="t", first_seen_at=NOW))
    db.flush()

    details = {1: {"is_quiz_lti_assignment": True, "submission_types": ["external_tool"]}, 2: {"submission_types": ["online_upload"]}}

    class C:
        async def fetch_assignment_detail(self, _c: int, n: int) -> dict:
            return {"description": "", "unlock_at": None, **details[n]}

        async def fetch_quiz_detail(self, _c: int, n: int) -> dict:
            return {"description": "", "unlock_at": None}

    store_details(db, asyncio.run(collect_details(db, C(), items)), SyncResult())  # type: ignore[arg-type]
    db.flush()
    kinds = {a.id: a.quiz_kind for a in db.query(Assignment).all()}
    assert kinds == {"assignment:1": "new", "assignment:2": "none", "quiz:3": "classic"}


def test_種類が未取得の課題は詳細を取り直し_取れたら取り直さない(db: Session) -> None:
    db.add(Course(id=1, name="c", first_synced_at=NOW))
    db.flush()
    row = Assignment(
        id="assignment:1", course_id=1, type="assignment", title="t", first_seen_at=NOW,
        description="説明", form_urls="[]", submission_types='["online_upload"]', canvas_updated_at=NOW,
    )
    db.add(row)
    db.flush()
    it = item(1)
    assert _needs_detail(row, it) is True  # quiz_kind が NULL（この項目を足す前に取った課題）
    row.quiz_kind = "none"
    assert _needs_detail(row, it) is False


def test_一覧と詳細に出る種類はnewとclassicだけ(db: Session) -> None:
    from app.api.assignments import _to_out

    for stored, shown in (("new", "new"), ("classic", "classic"), ("none", None), (None, None)):
        a = Assignment(id=f"assignment:{stored}", course_id=1, type="assignment", title="t", first_seen_at=NOW, quiz_kind=stored)
        assert _to_out(a, None, None).quiz_kind == shown
