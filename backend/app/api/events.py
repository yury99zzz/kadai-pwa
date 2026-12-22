"""カレンダーの予定（spec「カレンダー」第2段階）。

- 自分だけの予定（personal）、メンバーを選んだ予定（members）、コースの予定（course：中間・期末・休講・その他）
- 見えるのは：自分だけ＝作った人、メンバー＝作った人と選ばれた人、コース＝そのコースを選んでいる人
- 変えたり消したりできるのは作った人だけ（コースの予定は運用者も消せる）。選ばれた人は「抜ける」ができる
- 他のメンバーの名前を出すのは、メンバーの予定の参加者と、予定を作る時のメンバーの一覧だけ（表示名だけ。
  CLAUDE.md の例外）。コースの予定は、作った人の名前を出さない
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import CalendarEvent, CalendarEventMember, Course, User, UserCourse
from .deps import get_current_user

router = APIRouter(prefix="/api/calendar", tags=["calendar"])

MAX_MEMBERS = 50
TAG_TITLES = {"midterm": "中間テスト", "final": "期末テスト", "cancel": "休講", "other": "授業の予定"}
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class EventIn(BaseModel):
    kind: Literal["personal", "members", "course"]
    title: str = Field(default="", max_length=60)
    day: date
    start_time: str | None = None
    end_time: str | None = None
    place: str = Field(default="", max_length=60)
    memo: str = Field(default="", max_length=2000)
    member_ids: list[int] = Field(default_factory=list, max_length=MAX_MEMBERS)
    course_id: int | None = None
    tag: Literal["midterm", "final", "cancel", "other"] | None = None
    period_no: int | None = Field(default=None, ge=1, le=7)
    # シラバスの試験の目安から確定・直した中間・期末の時、その目安の回
    exam_lesson: int | None = Field(default=None, ge=1, le=60)

    @model_validator(mode="after")
    def _check(self) -> "EventIn":
        self.title = self.title.strip()
        self.place = self.place.strip()
        self.memo = self.memo.strip()
        if not 2000 <= self.day.year <= 2100:
            raise ValueError("日付が正しくありません")
        for t in (self.start_time, self.end_time):
            if t is not None and not _TIME.match(t):
                raise ValueError("時刻は 9:00 のように入れてください")
        if self.start_time is None and self.end_time is not None:
            raise ValueError("終わりの時刻だけは入れられません")
        if self.start_time and self.end_time and self.end_time < self.start_time:
            raise ValueError("終わりの時刻が始まりより前です")
        if self.kind == "course":
            if self.course_id is None:
                raise ValueError("コースを選んでください")
            self.tag = self.tag or "other"
            if not self.title:
                self.title = TAG_TITLES[self.tag]
            if self.tag != "cancel":
                self.period_no = None
            if self.tag not in ("midterm", "final"):
                self.exam_lesson = None
        else:
            self.course_id = None
            self.tag = None
            self.period_no = None
            self.exam_lesson = None
        if self.kind == "members":
            self.member_ids = sorted(set(self.member_ids))
            if not self.member_ids:
                raise ValueError("メンバーを選んでください")
        else:
            self.member_ids = []
        if not self.title:
            raise ValueError("タイトルを入れてください")
        return self


class PersonOut(BaseModel):
    id: int
    display_name: str


class EventOut(BaseModel):
    id: int
    kind: str
    title: str
    day: date
    start_time: str | None
    end_time: str | None
    place: str
    memo: str
    mine: bool
    # メンバーの予定：作った人と、選ばれた人（自分も含む）。コースの予定・自分だけの予定では空
    creator_name: str | None = None
    members: list[PersonOut] = []
    course_id: int | None = None
    course_name: str | None = None
    tag: str | None = None
    period_no: int | None = None
    exam_lesson: int | None = None


def my_course_ids(db: Session, user: User) -> set[int]:
    return set(db.execute(select(UserCourse.course_id).where(UserCourse.user_id == user.id)).scalars())


def visible_events(db: Session, user: User, start: date, end: date) -> list[CalendarEvent]:
    """自分に見える予定（日付の範囲）。"""
    invited = select(CalendarEventMember.event_id).where(CalendarEventMember.user_id == user.id)
    courses = my_course_ids(db, user)
    cond = [
        CalendarEvent.creator_id == user.id,
        CalendarEvent.id.in_(invited),
    ]
    if courses:
        cond.append((CalendarEvent.kind == "course") & CalendarEvent.course_id.in_(courses))
    rows = db.execute(
        select(CalendarEvent)
        .where(CalendarEvent.day >= start, CalendarEvent.day <= end, or_(*cond))
        .order_by(CalendarEvent.day, CalendarEvent.start_time.is_not(None), CalendarEvent.start_time, CalendarEvent.id)
    ).scalars()
    # 作った人が自分でも、コースを選んでいなければコースの予定は見えない（コースを外した時）
    return [e for e in rows if e.kind != "course" or e.course_id in courses]


def events_out(db: Session, user: User, events: list[CalendarEvent]) -> list[EventOut]:
    ids = [e.id for e in events if e.kind == "members"]
    members: dict[int, list[int]] = defaultdict(list)
    if ids:
        for eid, uid in db.execute(
            select(CalendarEventMember.event_id, CalendarEventMember.user_id).where(CalendarEventMember.event_id.in_(ids))
        ).all():
            members[eid].append(uid)
    user_ids = {uid for v in members.values() for uid in v} | {e.creator_id for e in events if e.kind == "members"}
    names = (
        dict(db.execute(select(User.id, User.display_name).where(User.id.in_(user_ids))).all()) if user_ids else {}
    )
    course_ids = {e.course_id for e in events if e.course_id is not None}
    course_names = (
        {c.id: c.display_name or c.name for c in db.execute(select(Course).where(Course.id.in_(course_ids))).scalars()}
        if course_ids
        else {}
    )
    out: list[EventOut] = []
    for e in events:
        o = EventOut(
            id=e.id,
            kind=e.kind,
            title=e.title,
            day=e.day,
            start_time=e.start_time,
            end_time=e.end_time,
            place=e.place,
            memo=e.memo,
            mine=e.creator_id == user.id,
        )
        if e.kind == "members":
            o.creator_name = names.get(e.creator_id, "")
            o.members = sorted(
                (PersonOut(id=uid, display_name=names.get(uid, "")) for uid in members.get(e.id, [])),
                key=lambda p: (p.id != user.id, p.display_name),
            )
        if e.kind == "course":
            o.course_id = e.course_id
            o.course_name = course_names.get(e.course_id or 0)
            o.tag = e.tag
            o.period_no = e.period_no
            o.exam_lesson = e.exam_lesson
        out.append(o)
    return out


def _get_visible(db: Session, user: User, event_id: int) -> CalendarEvent:
    e = db.get(CalendarEvent, event_id)
    if e is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "予定が見つかりません")
    if e.creator_id == user.id:
        return e
    if e.kind == "members" and db.get(CalendarEventMember, (e.id, user.id)) is not None:
        return e
    if e.kind == "course" and e.course_id in my_course_ids(db, user):
        return e
    raise HTTPException(status.HTTP_404_NOT_FOUND, "予定が見つかりません")


def _check_targets(db: Session, user: User, body: EventIn) -> None:
    if body.kind == "course" and body.course_id not in my_course_ids(db, user):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "選んでいるコースから選んでください")
    if body.kind == "members":
        ids = [i for i in body.member_ids if i != user.id]
        if not ids:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "自分以外のメンバーを選んでください")
        found = set(db.execute(select(User.id).where(User.id.in_(ids))).scalars())
        if found != set(ids):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "選んだメンバーが見つかりません")
        body.member_ids = ids


def _apply(e: CalendarEvent, body: EventIn) -> None:
    e.title = body.title
    e.day = body.day
    e.start_time = body.start_time
    e.end_time = body.end_time
    e.place = body.place
    e.memo = body.memo
    e.course_id = body.course_id
    e.tag = body.tag
    e.period_no = body.period_no
    e.exam_lesson = body.exam_lesson


@router.get("/people", response_model=list[PersonOut])
def people(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[PersonOut]:
    """予定に選べるメンバー（自分以外。表示名だけ）。"""
    rows = db.execute(select(User.id, User.display_name).where(User.id != user.id).order_by(User.display_name, User.id))
    return [PersonOut(id=i, display_name=n) for i, n in rows.all()]


@router.get("/events", response_model=list[EventOut])
def list_events(
    start: date, end: date, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[EventOut]:
    if end < start or (end - start).days > 400:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "期間が正しくありません")
    return events_out(db, user, visible_events(db, user, start, end))


@router.post("/events", response_model=EventOut, status_code=status.HTTP_201_CREATED)
def create_event(body: EventIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> EventOut:
    _check_targets(db, user, body)
    now = datetime.now(timezone.utc)
    e = CalendarEvent(kind=body.kind, creator_id=user.id, created_at=now, updated_at=now)
    _apply(e, body)
    db.add(e)
    db.flush()
    for uid in body.member_ids:
        db.add(CalendarEventMember(event_id=e.id, user_id=uid, created_at=now))
    db.commit()
    return events_out(db, user, [e])[0]


@router.put("/events/{event_id}", response_model=EventOut)
def update_event(
    event_id: int, body: EventIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> EventOut:
    e = _get_visible(db, user, event_id)
    if e.creator_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "変えられるのは作った人だけです")
    if body.kind != e.kind:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "予定の種類は変えられません")
    _check_targets(db, user, body)
    now = datetime.now(timezone.utc)
    _apply(e, body)
    e.updated_at = now
    if e.kind == "members":
        current = set(
            db.execute(select(CalendarEventMember.user_id).where(CalendarEventMember.event_id == e.id)).scalars()
        )
        wanted = set(body.member_ids)
        if current - wanted:
            db.execute(
                delete(CalendarEventMember).where(
                    CalendarEventMember.event_id == e.id, CalendarEventMember.user_id.in_(current - wanted)
                )
            )
        for uid in sorted(wanted - current):
            db.add(CalendarEventMember(event_id=e.id, user_id=uid, created_at=now))
    db.commit()
    return events_out(db, user, [e])[0]


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def delete_event(event_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Response:
    e = _get_visible(db, user, event_id)
    if e.creator_id != user.id and not (e.kind == "course" and user.is_admin):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "消せるのは作った人だけです")
    db.delete(e)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/events/{event_id}/leave", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def leave_event(event_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Response:
    """選ばれた予定から抜ける。"""
    e = _get_visible(db, user, event_id)
    row = db.get(CalendarEventMember, (e.id, user.id))
    if row is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "抜けられるのは選ばれた予定だけです")
    db.delete(row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
