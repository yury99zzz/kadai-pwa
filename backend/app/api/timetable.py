"""週の時間割表（自分が選んだコースだけ）。学部時間割の行を、Canvas の講義コードで結び付けて並べる。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Course, TimetableRow, User, UserCourse
from ..schemas import WeekCellOut, WeekPeriodOut, WeekTimetableOut, WeekUnscheduledOut
from ..terms import course_term, current_quarter_from_db, half_of_quarter
from ..timetable import PERIOD_TIMES, WEEKDAYS, RoomSpec, display_rooms, is_room_certain
from ..timetable_lookup import rows_for_courses
from .deps import get_current_user

router = APIRouter(prefix="/api", tags=["timetable"])

# 月〜金（土曜の授業はシートに無い）
SHOWN_WEEKDAYS = WEEKDAYS[:5]


def row_in_quarter(row: TimetableRow, quarter: int) -> bool:
    """その行（1 コマ）が、指定のQに開かれるか。Q 表記のない前学期・後学期・通年は学期単位で見る。"""
    if row.quarter is not None:
        return row.quarter == quarter
    if row.half == "通年":
        return True
    return row.half is not None and row.half == half_of_quarter(quarter)


@router.get("/timetable/week", response_model=WeekTimetableOut)
def week_timetable(
    quarter: int | None = Query(default=None, ge=1, le=4),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> WeekTimetableOut:
    cur = current_quarter_from_db(db)
    q = quarter or (cur.quarter if cur else 1)

    courses = list(
        db.execute(
            select(Course)
            .join(UserCourse, UserCourse.course_id == Course.id)
            .where(UserCourse.user_id == user.id, Course.is_active.is_(True))
            .order_by(Course.name)
        ).scalars()
    )
    rows_by_course = rows_for_courses(db, courses)

    cells: list[list[list[WeekCellOut]]] = [
        [[] for _ in PERIOD_TIMES] for _ in SHOWN_WEEKDAYS
    ]
    unscheduled: list[WeekUnscheduledOut] = []
    unscheduled_seen: set[int] = set()
    year: int | None = cur.year if cur else None
    missing = 0

    for c in courses:
        name = c.display_name or c.name
        rows = rows_by_course.get(c.id)
        term = course_term(c)
        if not rows:
            # 授業のコース（年度と学期が分かる）で、選んだQに開かれるのに時間割が無いものを数える
            in_q = term.is_term_course and (
                term.quarter == q or (term.quarter is None and term.half in (half_of_quarter(q), "通年"))
            )
            if in_q:
                missing += 1
            continue
        for r in rows:
            if not row_in_quarter(r, q):
                continue
            if year is None:
                year = r.year
            spec = RoomSpec.from_json(r.rooms_json)
            rooms = display_rooms(spec, q)
            if r.weekday in SHOWN_WEEKDAYS and r.period_no in PERIOD_TIMES:
                cells[SHOWN_WEEKDAYS.index(r.weekday)][r.period_no - 1].append(
                    WeekCellOut(
                        course_id=c.id,
                        name=name,
                        rooms=rooms,
                        certain=is_room_certain(spec, q),
                        teachers=r.teachers,
                        year=r.year,
                        code=r.code,
                    )
                )
            elif c.id not in unscheduled_seen:
                unscheduled_seen.add(c.id)
                unscheduled.append(
                    WeekUnscheduledOut(course_id=c.id, name=name, period_text=r.period_text, rooms=rooms)
                )

    # 同じ科目が同じコマに重複して入らないようにする（連番が違っても曜日時限が同じ行がある）
    for day in cells:
        for i, cell in enumerate(day):
            seen: set[int] = set()
            day[i] = [x for x in cell if not (x.course_id in seen or seen.add(x.course_id))]

    return WeekTimetableOut(
        year=year,
        quarter=q,
        current_quarter=cur.quarter if cur else None,
        weekdays=list(SHOWN_WEEKDAYS),
        periods=[WeekPeriodOut(no=n, start=s, end=e) for n, (s, e) in PERIOD_TIMES.items()],
        cells=cells,
        unscheduled=unscheduled,
        missing_count=missing,
    )
