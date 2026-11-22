"""シラバスの検索と詳細（ログインしたメンバーだけ）。

シラバスは大学の資料の複製で、アプリの外には出さない。教員の連絡先は詳細にだけ出し、検索の結果には出さない。
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import SyllabusCourse, TimetableRow, User
from ..schemas import (
    CourseSlotOut,
    SyllabusDetailOut,
    SyllabusFiltersOut,
    SyllabusPlanItem,
    SyllabusSearchOut,
)
from ..syllabus import SearchParams, search
from ..timetable import RoomSpec, display_rooms, is_room_certain
from .deps import get_current_user

router = APIRouter(prefix="/api/syllabus", tags=["syllabus"])


def _loads(raw: str, default: Any) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return default


@router.get("", response_model=SyllabusSearchOut)
def search_syllabus(
    q: str = Query(default="", max_length=100),
    quarter: int | None = Query(default=None, ge=1, le=4),
    weekday: str | None = Query(default=None, max_length=1),
    period: int | None = Query(default=None, ge=1, le=7),
    grade: str | None = Query(default=None, max_length=10),
    dept: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=100000),
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
) -> SyllabusSearchOut:
    total, items = search(
        db,
        SearchParams(q=q, quarter=quarter, weekday=weekday, period=period, grade=grade, dept=dept, limit=limit, offset=offset),
    )
    return SyllabusSearchOut(total=total, items=items)


@router.get("/filters", response_model=SyllabusFiltersOut)
def syllabus_filters(db: Session = Depends(get_db), _user: User = Depends(get_current_user)) -> SyllabusFiltersOut:
    """絞り込みの選択肢（学部・学科等、学年）。"""
    depts = [r[0] for r in db.execute(select(SyllabusCourse.dept).where(SyllabusCourse.dept != "").distinct().order_by(SyllabusCourse.dept))]
    grades = [r[0] for r in db.execute(select(SyllabusCourse.grade).where(SyllabusCourse.grade != "").distinct().order_by(SyllabusCourse.grade))]
    count = db.execute(select(func.count()).select_from(SyllabusCourse)).scalar_one()
    return SyllabusFiltersOut(depts=depts, grades=grades, count=count)


@router.get("/{year}/{code}", response_model=SyllabusDetailOut)
def syllabus_detail(
    year: int, code: str, db: Session = Depends(get_db), _user: User = Depends(get_current_user)
) -> SyllabusDetailOut:
    row = db.execute(
        select(SyllabusCourse).where(SyllabusCourse.year == year, SyllabusCourse.code == code.lower())
    ).scalar_one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="シラバスが見つかりません")

    rooms = db.execute(
        select(TimetableRow)
        .where(TimetableRow.year == year, TimetableRow.code == row.code, TimetableRow.is_active.is_(True))
        .order_by(TimetableRow.seq, TimetableRow.nth)
    ).scalars()
    classrooms = []
    for r in rooms:
        spec = RoomSpec.from_json(r.rooms_json)
        classrooms.append(
            CourseSlotOut(slot=r.slot_text or "未定", rooms=display_rooms(spec, r.quarter), certain=is_room_certain(spec, r.quarter))
        )

    return SyllabusDetailOut(
        year=row.year,
        code=row.code,
        name=row.name,
        name_en=row.name_en,
        teachers=row.teachers,
        dept=row.dept,
        grade=row.grade,
        credits=row.credits,
        term_text=row.term_text,
        slots_text=row.slots_text,
        purpose=row.purpose,
        position=row.position,
        goals=row.goals,
        grading=row.grading,
        notes=row.notes,
        plan=[SyllabusPlanItem(**{k: str(v) for k, v in i.items() if k in ("no", "teacher", "body")}) for i in _loads(row.plan_json, []) if isinstance(i, dict)],
        textbooks=[{k: str(v) for k, v in b.items()} for b in _loads(row.textbooks_json, []) if isinstance(b, dict)],
        references=[{k: str(v) for k, v in b.items()} for b in _loads(row.references_json, []) if isinstance(b, dict)],
        contact=row.contact,
        extra={k: str(v) for k, v in _loads(row.extra_json, {}).items()},
        classrooms=classrooms,
    )
