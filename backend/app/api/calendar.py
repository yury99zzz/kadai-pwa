"""カレンダー（spec「カレンダー」）：日ごとの授業の有無・祝日・行事・自分の授業・自分の締切。

授業の有無は大学の授業日程（academic_days と quarter_periods）と祝日から決める（app.academic_calendar）。
締切は自分が選んだコースの課題だけ。他のメンバーの状況は一切返さない。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..academic_calendar import (
    STATUS_CLASS,
    Entry,
    LessonCounter,
    circled,
    days_between,
)
from ..db import get_db
from ..models import (
    AcademicDay,
    Assignment,
    CalendarEvent,
    Course,
    ExamHintDismissal,
    SyllabusCourse,
    User,
    UserAssignmentState,
    UserCourse,
)
from ..portal_overlay import WEEKDAY_CHARS, is_certain, load_notices, makeups_on, override_for
from ..exam_schedule import course_slots, exam_slots
from ..syllabus_exams import ExamLesson, ExamPlan, exam_plan
from ..terms import JST, Period, course_term, load_periods
from ..timetable import PERIOD_TIMES, WEEKDAYS, course_code_from_canvas
from ..room_choices import apply_choice, load_choices
from ..timetable_lookup import rows_for_courses
from .deps import get_current_user, require_admin
from .events import EventOut, events_out, my_course_ids, visible_events
from .timetable import Cells, my_courses, quarter_cells

router = APIRouter(prefix="/api", tags=["calendar"])

MAX_DAYS = 92


class CalendarClassOut(BaseModel):
    course_id: int
    name: str
    period_no: int
    start: str
    end: str
    rooms: str
    certain: bool
    year: int | None = None
    code: str | None = None
    # 授業の回（例：「⑦・⑧」「⑤」）。分からなければ null
    lesson: str | None = None
    # 大学ポータルの掲示：normal / cancelled（休講）/ makeup（補講）
    status: Literal["normal", "cancelled", "makeup"] = "normal"
    room_changed: bool = False
    note: str | None = None
    # シラバスの授業計画で試験らしい回（例：「第7回 中間試験」）。目安。中間・期末の予定でその回が確定していれば出さない
    exam_hint: str | None = None
    # 目安の回（第何回）と、確定する時の予定の種類（midterm / final）
    exam_lesson: int | None = None
    exam_tag: Literal["midterm", "final"] | None = None
    # 「試験はない」として消された目安（元に戻せるように、画面の日の詳細にだけ出す）
    exam_dismissed: bool = False


class CalendarDeadlineOut(BaseModel):
    id: str
    title: str
    course_name: str
    type: str
    due_at: datetime
    done: bool


class CalendarDayOut(BaseModel):
    date: date
    weekday: int  # 0=月〜6=日
    holiday: str | None
    status: Literal["class", "no_class", "off"]
    label: str | None
    quarter: int | None
    events: list[str]
    classes: list[CalendarClassOut]
    deadlines: list[CalendarDeadlineOut]
    # 手入力の予定（自分だけ・メンバーと・コースの予定）
    items: list[EventOut] = []


def _entries(db: Session, start: date, end: date) -> list[Entry]:
    rows = db.execute(
        select(AcademicDay).where(AcademicDay.start_date <= end, AcademicDay.end_date >= start)
    ).scalars()
    return [Entry(r.start_date, r.end_date, r.kind, r.title, r.as_weekday) for r in rows]


def _deadlines(db: Session, user: User, start: date, end: date) -> dict[date, list[CalendarDeadlineOut]]:
    lo = datetime.combine(start, time.min, JST).astimezone(timezone.utc)
    hi = datetime.combine(end + timedelta(days=1), time.min, JST).astimezone(timezone.utc)
    rows = db.execute(
        select(Assignment, Course, UserAssignmentState)
        .join(Course, Course.id == Assignment.course_id)
        .join(UserCourse, UserCourse.course_id == Assignment.course_id)
        .outerjoin(
            UserAssignmentState,
            (UserAssignmentState.assignment_id == Assignment.id) & (UserAssignmentState.user_id == user.id),
        )
        .where(
            UserCourse.user_id == user.id,
            Assignment.deleted_at.is_(None),
            Course.is_hidden.is_(False),
            Assignment.due_at.is_not(None),
            Assignment.due_at >= lo,
            Assignment.due_at < hi,
        )
    ).all()
    out: dict[date, list[CalendarDeadlineOut]] = {}
    for a, c, st in rows:
        if st is not None and st.muted_at is not None:
            continue
        due = a.due_at if a.due_at.tzinfo else a.due_at.replace(tzinfo=timezone.utc)
        out.setdefault(due.astimezone(JST).date(), []).append(
            CalendarDeadlineOut(
                id=a.id,
                title=a.title,
                course_name=c.display_name or c.name,
                type=a.type,
                due_at=due,
                done=st is not None and st.done_at is not None,
            )
        )
    for items in out.values():
        items.sort(key=lambda x: x.due_at)
    return out


# 目安から確定したのでない中間・期末の予定（手で入れたもの）は、前後この日数の中で一番近い目安の回を確定したとみる
EXAM_OVERRIDE_DAYS = 21


def _exam_plans(db: Session, courses: list[Course]) -> dict[tuple[int | None, str], ExamPlan]:
    """(年度, 講義コード) → 試験の回。シラバスの授業計画（と、小テストを試験とする評価の欄）から。"""
    codes = {course_code_from_canvas(c.course_code) for c in courses} - {None}
    if not codes:
        return {}
    out: dict[tuple[int | None, str], ExamPlan] = {}
    for year, code, plan, grading in db.execute(
        select(SyllabusCourse.year, SyllabusCourse.code, SyllabusCourse.plan_json, SyllabusCourse.grading).where(
            SyllabusCourse.code.in_(codes)
        )
    ).all():
        exams = exam_plan(plan, year, grading)
        if exams:
            out[(year, code)] = exams
    return out


# 学期 → その学期のQ
_TERM_QUARTERS: dict[str, tuple[int, ...]] = {"前": (1, 2), "後": (3, 4), "通年": (1, 2, 3, 4)}


def _exam_cells(
    db: Session, courses: list[Course], plans: dict[tuple[int | None, str], ExamPlan], periods: list[Period]
) -> dict[int, dict[tuple[date, int], tuple[ExamLesson, str]]]:
    """コース ID → {(日, 時限): (試験の回, 確定する時の予定の種類)}。シラバスの試験の回を、その授業のコマに当てる（app/exam_schedule.py）。

    集中講義・曜日や時限のない行・土曜の行がある授業は、コマを並べられないので出さない。"""
    out: dict[int, dict[tuple[date, int], tuple[ExamLesson, str]]] = {}
    days_cache: dict[tuple[int, tuple[int, ...]], list | None] = {}
    for c, rows in rows_for_courses(db, courses).items():
        groups: dict[tuple[int, str, tuple[int, ...]], dict[int, set[int]]] = {}
        ok = True
        for r in rows:
            qs = (r.quarter,) if r.quarter else _TERM_QUARTERS.get(r.half or "")
            if r.intensive or qs is None or r.weekday not in WEEKDAYS[:5] or r.period_no not in PERIOD_TIMES:
                ok = False
                break
            groups.setdefault((r.year, r.code, qs), {}).setdefault(WEEKDAYS.index(r.weekday), set()).add(r.period_no)
        if not ok:
            continue
        cells: dict[tuple[date, int], tuple[ExamLesson, str]] = {}
        for (year, code, qs), by_weekday in groups.items():
            plan = plans.get((year, code))
            if not plan:
                continue
            key = (year, qs)
            if key not in days_cache:
                ps = [p for p in periods if p.year == year and p.quarter in qs]
                if len(ps) != len(qs):
                    days_cache[key] = None
                else:
                    lo, hi = min(p.start for p in ps), max(p.end for p in ps)
                    days_cache[key] = days_between(lo, hi, periods, _entries(db, lo, hi))
            days = days_cache[key]
            if days is None:
                continue
            for s, ex in exam_slots(plan, course_slots(days, by_weekday)).items():
                cells.setdefault((s.day, s.period), (ex, ex.tag(plan.total)))
        if cells:
            out[c] = cells
    return out


def _exam_hint_state(
    db: Session, exam_cells: dict[int, dict[tuple[date, int], tuple[ExamLesson, str]]]
) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
    """(確定した目安の回, 「試験はない」と消された目安の回)。どちらも (コース ID, 回)。

    確定：目安から確定・直した中間・期末の予定はその回。手で入れた中間・期末は、前後21日の中で一番近い目安の回。"""
    if not exam_cells:
        return set(), set()
    ids = list(exam_cells)
    lesson_days: dict[int, dict[int, date]] = {}
    for cid, cells in exam_cells.items():
        days = lesson_days.setdefault(cid, {})
        for (d, _p), (ex, _tag) in cells.items():
            days[ex.no] = min(d, days.get(ex.no, d))
    confirmed: set[tuple[int, int]] = set()
    for cid, lesson, d in db.execute(
        select(CalendarEvent.course_id, CalendarEvent.exam_lesson, CalendarEvent.day).where(
            CalendarEvent.kind == "course",
            CalendarEvent.tag.in_(("midterm", "final")),
            CalendarEvent.course_id.in_(ids),
        )
    ).all():
        if lesson is not None:
            confirmed.add((cid, lesson))
            continue
        near = min(
            ((abs((ld - d).days), n) for n, ld in lesson_days.get(cid, {}).items() if abs((ld - d).days) <= EXAM_OVERRIDE_DAYS),
            default=None,
        )
        if near is not None:
            confirmed.add((cid, near[1]))
    dismissed = {
        (cid, n)
        for cid, n in db.execute(
            select(ExamHintDismissal.course_id, ExamHintDismissal.lesson_no).where(ExamHintDismissal.course_id.in_(ids))
        ).all()
    }
    return confirmed, dismissed


class ExamHintIn(BaseModel):
    course_id: int
    lesson: int = Field(ge=1, le=60)


@router.post("/calendar/exam-hints/dismiss", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def dismiss_exam_hint(body: ExamHintIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Response:
    """シラバスの試験の目安を「試験はない」として消す。そのコースを選んでいる全員に効く。"""
    if body.course_id not in my_course_ids(db, user):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "選んでいるコースから選んでください")
    if db.get(ExamHintDismissal, (body.course_id, body.lesson)) is None:
        db.add(
            ExamHintDismissal(
                course_id=body.course_id, lesson_no=body.lesson, created_by=user.id, created_at=datetime.now(timezone.utc)
            )
        )
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/calendar/exam-hints/dismiss", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def restore_exam_hint(
    course_id: int, lesson: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> Response:
    """消した目安を元に戻す。そのコースを選んでいる人なら誰でも。"""
    if course_id not in my_course_ids(db, user):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "選んでいるコースから選んでください")
    row = db.get(ExamHintDismissal, (course_id, lesson))
    if row is not None:
        db.delete(row)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/calendar", response_model=list[CalendarDayOut])
def calendar(
    start: date = Query(...),
    end: date = Query(...),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[CalendarDayOut]:
    if end < start or (end - start).days >= MAX_DAYS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"期間は{MAX_DAYS}日までです")

    periods = load_periods(db)
    # 授業の回を数えるため、その期間を含む学期の頭から読む
    lo = min([p.start for p in periods if p.end >= start] + [start])
    hi = max([p.end for p in periods if p.start <= end] + [end])
    entries = _entries(db, lo, hi)
    counter = LessonCounter(periods, entries)
    deadlines = _deadlines(db, user, start, end)
    courses = my_courses(db, user)
    choices = load_choices(db, user.id)
    cells_by_q: dict[tuple[int, int], Cells] = {}
    course_by_code: dict[str, Course] = {}
    for c in courses:
        code = course_code_from_canvas(c.course_code)
        if code and code not in course_by_code:
            course_by_code[code] = c
    notices = load_notices(db, set(course_by_code), start, end)

    # 手入力の予定。コースの休講はその授業に線を引く。中間・期末が入っていれば、近くのシラバスの目安は出さない
    events = visible_events(db, user, start, end)
    items_by_day: dict[date, list[EventOut]] = {}
    for e, o in zip(events, events_out(db, user, events)):
        items_by_day.setdefault(e.day, []).append(o)
    member_cancels: dict[tuple[int, date], list[int | None]] = {}
    for e in events:
        if e.kind == "course" and e.tag == "cancel" and e.course_id is not None:
            member_cancels.setdefault((e.course_id, e.day), []).append(e.period_no)
    plans = _exam_plans(db, courses)
    exam_cells = _exam_cells(db, courses, plans, periods) if plans else {}
    confirmed, dismissed = _exam_hint_state(db, exam_cells)

    out: list[CalendarDayOut] = []
    for info in days_between(start, end, periods, entries):
        classes: list[CalendarClassOut] = []
        w = info.class_weekday
        if info.status == STATUS_CLASS and w is not None and w < 5 and info.quarter is not None:
            key = (info.year or 0, info.quarter)
            if key not in cells_by_q:
                cells_by_q[key] = quarter_cells(db, courses, info.quarter, info.year)
            q_lessons = counter.quarter_lessons(info)
            h_lesson = counter.half_lesson(info)
            for pi, cell in enumerate(cells_by_q[key].cells[w]):
                for c, per_quarter in cell:
                    if per_quarter:
                        lesson = f"{circled(q_lessons[0])}・{circled(q_lessons[1])}" if q_lessons else None
                    else:
                        lesson = circled(h_lesson) if h_lesson else None
                    s, e = PERIOD_TIMES[pi + 1]
                    ov = override_for(notices.get(c.code or "", []), info.day, WEEKDAY_CHARS[w], pi + 1, c.year)
                    rooms, certain, _ = apply_choice(
                        choices, c.course_id, ov.rooms or c.rooms, is_certain(ov.rooms) if ov.rooms else c.certain
                    )
                    cancelled = ov.cancelled
                    note = ov.note
                    marks = member_cancels.get((c.course_id, info.day))
                    if not cancelled and marks and (None in marks or pi + 1 in marks):
                        cancelled = True
                        note = "休講（メンバーが入れた予定）"
                    hint = exam_cells.get(c.course_id, {}).get((info.day, pi + 1))
                    if hint is not None and (c.course_id, hint[0].no) in confirmed:
                        hint = None
                    classes.append(
                        CalendarClassOut(
                            course_id=c.course_id,
                            name=c.name,
                            period_no=pi + 1,
                            start=s,
                            end=e,
                            rooms=rooms,
                            certain=certain,
                            year=c.year,
                            code=c.code,
                            lesson=lesson,
                            status="cancelled" if cancelled else "normal",
                            room_changed=ov.rooms is not None,
                            note=note,
                            exam_hint=hint[0].text if hint else None,
                            exam_lesson=hint[0].no if hint else None,
                            exam_tag=hint[1] if hint else None,
                            exam_dismissed=hint is not None and (c.course_id, hint[0].no) in dismissed,
                        )
                    )
        # 補講（授業のない日・土曜にもある）
        for code, ns in notices.items():
            course = course_by_code.get(code)
            if course is None:
                continue
            for n in makeups_on(ns, info.day, course_term(course).year):
                p = n.new_period or n.period_no
                s, e = PERIOD_TIMES.get(p, ("", "")) if p else ("", "")
                classes.append(
                    CalendarClassOut(
                        course_id=course.id,
                        name=course.display_name or course.name,
                        period_no=p or 0,
                        start=s,
                        end=e,
                        rooms=n.new_rooms,
                        certain=is_certain(n.new_rooms),
                        year=n.year,
                        code=code,
                        status="makeup",
                        note="補講" + (f"（{n.remark[:60]}）" if n.remark else ""),
                    )
                )
        classes.sort(key=lambda x: (x.period_no, x.status == "makeup"))
        out.append(
            CalendarDayOut(
                date=info.day,
                weekday=info.day.weekday(),
                holiday=info.holiday,
                status=info.status,  # type: ignore[arg-type]
                label=info.label,
                quarter=info.quarter,
                events=info.events,
                classes=classes,
                deadlines=deadlines.get(info.day, []),
                items=items_by_day.get(info.day, []),
            )
        )
    return out


# --- 運用者：大学の授業日程の登録 ---

admin_router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


class AcademicDayIn(BaseModel):
    start_date: date
    end_date: date | None = None
    kind: Literal["no_class", "class", "event"]
    title: str = Field(min_length=1, max_length=60)
    as_weekday: int | None = Field(default=None, ge=0, le=4)

    @model_validator(mode="after")
    def _check(self) -> "AcademicDayIn":
        self.title = self.title.strip()
        if not self.title:
            raise ValueError("名前を入れてください")
        end = self.end_date or self.start_date
        if end < self.start_date:
            raise ValueError("終わりの日が始まりの日より前です")
        if (end - self.start_date).days > 366:
            raise ValueError("期間が長すぎます")
        if self.as_weekday is not None and self.kind != "class":
            raise ValueError("振替の曜日は「授業あり」の時だけ指定できます")
        return self


class AcademicDayOut(BaseModel):
    id: int
    start_date: date
    end_date: date
    kind: str
    title: str
    as_weekday: int | None


def _day_out(r: AcademicDay) -> AcademicDayOut:
    return AcademicDayOut(
        id=r.id, start_date=r.start_date, end_date=r.end_date, kind=r.kind, title=r.title, as_weekday=r.as_weekday
    )


@admin_router.get("/academic-days", response_model=list[AcademicDayOut])
def list_academic_days(db: Session = Depends(get_db)) -> list[AcademicDayOut]:
    rows = db.execute(select(AcademicDay).order_by(AcademicDay.start_date, AcademicDay.id)).scalars()
    return [_day_out(r) for r in rows]


@admin_router.post("/academic-days", response_model=AcademicDayOut, status_code=status.HTTP_201_CREATED)
def add_academic_day(body: AcademicDayIn, db: Session = Depends(get_db)) -> AcademicDayOut:
    row = AcademicDay(
        start_date=body.start_date,
        end_date=body.end_date or body.start_date,
        kind=body.kind,
        title=body.title,
        as_weekday=body.as_weekday,
    )
    db.add(row)
    db.commit()
    return _day_out(row)


@admin_router.delete("/academic-days/{day_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_academic_day(day_id: int, db: Session = Depends(get_db)) -> Response:
    row = db.get(AcademicDay, day_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "見つかりません")
    db.delete(row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
