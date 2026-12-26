"""週の時間割表（自分が選んだコースだけ）。学部時間割の行を、Canvas の講義コードで結び付けて並べる。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Course, TimetableRow, User, UserCourse
from ..schemas import WeekCellOut, WeekPeriodOut, WeekTimetableOut, WeekUnscheduledOut
from ..terms import course_term, current_quarter_from_db, half_of_quarter, load_periods
from ..timetable import PERIOD_TIMES, WEEKDAYS, RoomSpec, display_rooms, is_room_certain
from ..timetable_lookup import rows_for_courses
from ..room_choices import apply_choice, load_choices
from ..portal_overlay import is_certain, load_notices, today_jst, upcoming_for_cell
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


@dataclass
class Cells:
    """選んだQの、曜日×時限のコマ。per_quarter は、Qの授業（前・後学期や通年の授業でない）か。"""

    cells: list[list[list[tuple[WeekCellOut, bool]]]]
    unscheduled: list[WeekUnscheduledOut]
    missing: int
    year: int | None


def my_courses(db: Session, user: User) -> list[Course]:
    return list(
        db.execute(
            select(Course)
            .join(UserCourse, UserCourse.course_id == Course.id)
            .where(UserCourse.user_id == user.id, Course.is_active.is_(True))
            .order_by(Course.name)
        ).scalars()
    )


def quarter_cells(db: Session, courses: list[Course], q: int, year: int | None = None) -> Cells:
    rows_by_course = rows_for_courses(db, courses)
    cells: list[list[list[tuple[WeekCellOut, bool]]]] = [
        [[] for _ in PERIOD_TIMES] for _ in SHOWN_WEEKDAYS
    ]
    unscheduled: list[WeekUnscheduledOut] = []
    unscheduled_seen: set[int] = set()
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
                    (
                        WeekCellOut(
                            course_id=c.id,
                            name=name,
                            rooms=rooms,
                            certain=is_room_certain(spec, q),
                            teachers=r.teachers,
                            year=r.year,
                            code=r.code,
                        ),
                        r.quarter is not None,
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
            day[i] = [x for x in cell if not (x[0].course_id in seen or seen.add(x[0].course_id))]
    return Cells(cells, unscheduled, missing, year)


def annotate_with_portal(db: Session, built: Cells, q: int, now: datetime) -> None:
    """大学ポータルの休講・補講・教室変更を、Qの表のコマに重ねる（これからのものだけ）。

    次の授業の日に教室が変わっていれば、表の教室もその教室にする。それ以外は注記にする。
    """
    today = today_jst(now)
    q_range = next(
        ((p.start, p.end) for p in load_periods(db) if p.quarter == q and (built.year is None or p.year == built.year)),
        None,
    )
    start = max(today, q_range[0]) if q_range else today
    end = q_range[1] if q_range else today + timedelta(days=120)
    if end < start:
        return
    codes = {c.code for day in built.cells for cell in day for c, _ in cell if c.code}
    notices = load_notices(db, codes, start, end)
    if not notices:
        return
    for di, day in enumerate(built.cells):
        for pi, cell in enumerate(day):
            for c, _per_q in cell:
                ns = notices.get(c.code or "")
                if not ns:
                    continue
                rooms, notes = upcoming_for_cell(ns, today, di, pi + 1, c.year)
                if rooms:
                    c.rooms = rooms
                    c.certain = is_certain(rooms)
                    c.room_changed = True
                c.notes = notes


def apply_room_choices(db: Session, user_id: int, built: Cells) -> None:
    """分かれる授業は、本人が選んだ教室にする（ポータルの変更を重ねた後で呼ぶ）。"""
    choices = load_choices(db, user_id)
    for day in built.cells:
        for cell in day:
            for c, _per_q in cell:
                c.rooms, c.certain, c.options = apply_choice(choices, c.course_id, c.rooms, c.certain)


@router.get("/timetable/week", response_model=WeekTimetableOut)
def week_timetable(
    quarter: int | None = Query(default=None, ge=1, le=4),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> WeekTimetableOut:
    cur = current_quarter_from_db(db)
    q = quarter or (cur.quarter if cur else 1)
    built = quarter_cells(db, my_courses(db, user), q, cur.year if cur else None)
    annotate_with_portal(db, built, q, datetime.now(timezone.utc))
    apply_room_choices(db, user.id, built)

    return WeekTimetableOut(
        year=built.year,
        quarter=q,
        current_quarter=cur.quarter if cur else None,
        weekdays=list(SHOWN_WEEKDAYS),
        periods=[WeekPeriodOut(no=n, start=s, end=e) for n, (s, e) in PERIOD_TIMES.items()],
        cells=[[[x[0] for x in cell] for cell in day] for day in built.cells],
        unscheduled=built.unscheduled,
        missing_count=built.missing,
    )
