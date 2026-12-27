"""課題の一覧・詳細と、提出済み・ミュートの操作（spec「API設計」）。

提出済みとミュートは人ごとに記録する。他のメンバーの状況は一切返さない。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..canvas.urls import assignment_url
from ..config import get_settings
from ..db import get_db
from ..jobs.notify import canvas_unsubmitted
from ..models import Assignment, Course, User, UserAssignmentState, UserCourse
from ..schemas import AssignmentDetailOut, AssignmentOut
from ..terms import CurrentQuarter, course_term, current_quarter_from_db, is_past
from .deps import get_current_user

router = APIRouter(prefix="/api", tags=["assignments"])

Status = Literal["pending", "done", "muted"]


def _form_urls(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [u for u in value if isinstance(u, str)] if isinstance(value, list) else []


def _course_name(course: Course | None) -> str:
    if course is None:
        return "(不明なコース)"
    return course.display_name or course.name


def _accepts_upload(assignment: Assignment) -> bool | None:
    """ファイルのアップロードで提出する課題か。提出方法をまだ取っていなければ None。"""
    if assignment.submission_types is None:
        return None
    try:
        types = json.loads(assignment.submission_types)
    except json.JSONDecodeError:
        return None
    return assignment.type == "assignment" and isinstance(types, list) and "online_upload" in types


def _to_out(
    assignment: Assignment,
    course: Course | None,
    state: UserAssignmentState | None,
    unsubmitted: bool = False,
    cur: CurrentQuarter | None = None,
) -> AssignmentOut:
    return AssignmentOut(
        id=assignment.id,
        course_id=assignment.course_id,
        course_name=_course_name(course),
        type=assignment.type,
        title=assignment.title,
        due_at=assignment.due_at,
        unlock_at=assignment.unlock_at,
        html_url=assignment_url(assignment.html_url, assignment.course_id, assignment.id, get_settings().canvas_base_url_clean),
        form_urls=_form_urls(assignment.form_urls),
        done=state is not None and state.done_at is not None,
        done_by_canvas=state is not None
        and state.done_at is not None
        and state.done_source == "canvas",
        canvas_unsubmitted=unsubmitted,
        muted=state is not None and state.muted_at is not None,
        is_past=course is not None and cur is not None and is_past(course_term(course), cur),
        quiz_kind=assignment.quiz_kind if assignment.quiz_kind in ("new", "classic") else None,
    )


def _my_state(db: Session, user_id: int, assignment_id: str) -> UserAssignmentState | None:
    return db.get(UserAssignmentState, {"user_id": user_id, "assignment_id": assignment_id})


@router.get("/assignments", response_model=list[AssignmentOut])
def list_assignments(
    status_filter: Status = Query("pending", alias="status"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[AssignmentOut]:
    """自分が選んだコースの課題を、締切が近い順に返す。締切なしは末尾。"""
    rows = db.execute(
        select(Assignment, Course, UserAssignmentState)
        .join(Course, Course.id == Assignment.course_id)
        .join(UserCourse, UserCourse.course_id == Assignment.course_id)
        .outerjoin(
            UserAssignmentState,
            (UserAssignmentState.assignment_id == Assignment.id)
            & (UserAssignmentState.user_id == user.id),
        )
        .where(
            UserCourse.user_id == user.id,
            Assignment.deleted_at.is_(None),
            Course.is_hidden.is_(False),
        )
    ).all()

    cur = current_quarter_from_db(db)
    result: list[AssignmentOut] = []
    for assignment, course, state in rows:
        done = state is not None and state.done_at is not None
        muted = state is not None and state.muted_at is not None
        if status_filter == "pending" and (done or muted):
            continue
        if status_filter == "done" and not done:
            continue
        if status_filter == "muted" and not muted:
            continue
        result.append(
            _to_out(assignment, course, state, canvas_unsubmitted(db, user, assignment, state), cur)
        )

    # 締切が近い順。締切なしは末尾に回す
    result.sort(key=lambda a: (a.due_at is None, a.due_at or datetime.max.replace(tzinfo=timezone.utc)))
    if status_filter == "done":
        # 提出済みは新しい順（締切が最近のものが上）。古い順だと、最近出した課題が一番下で見づらい。
        # 締切なしは末尾のまま
        dated = [a for a in result if a.due_at is not None]
        undated = [a for a in result if a.due_at is None]
        result = dated[::-1] + undated
    return result


@router.get("/assignments/{assignment_id}", response_model=AssignmentDetailOut)
def get_assignment(
    assignment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AssignmentDetailOut:
    assignment = db.get(Assignment, assignment_id)
    if assignment is None or assignment.deleted_at is not None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")

    # 一覧と同じく、自分が選んだコースの課題だけ見せる（ID を知っていれば誰でも開ける、をなくす）
    if db.get(UserCourse, {"user_id": user.id, "course_id": assignment.course_id}) is None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")

    course = db.get(Course, assignment.course_id)
    state = _my_state(db, user.id, assignment_id)
    base = _to_out(
        assignment, course, state, canvas_unsubmitted(db, user, assignment, state),
        current_quarter_from_db(db),
    )
    return AssignmentDetailOut(
        **base.model_dump(), quiz_version=assignment.quiz_version, canvas_updated_at=assignment.canvas_updated_at,
        description=assignment.description, accepts_upload=_accepts_upload(assignment)
    )


def _set_flag(
    db: Session, user: User, assignment_id: str, field: str, value: datetime | None
) -> None:
    if db.get(Assignment, assignment_id) is None:
        raise HTTPException(status_code=404, detail="課題が見つかりません")

    state = _my_state(db, user.id, assignment_id)
    if state is None:
        state = UserAssignmentState(user_id=user.id, assignment_id=assignment_id)
        db.add(state)
    undo_manual = field == "done_at" and value is None and state.done_source == "manual"
    setattr(state, field, value)
    if field == "done_at":
        # 手で付けた・外した記録は、Canvas の提出状況による自動判定より優先する。
        # ただし、自分で付けた印を外しただけなら自動判定に戻す（押し間違いを直した後、
        # Canvas で提出しても未提出のまま通知が続くのを防ぐ）
        state.done_source = None if undo_manual else "manual"
    db.commit()


@router.put("/assignments/{assignment_id}/done", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def mark_done(
    assignment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    _set_flag(db, user, assignment_id, "done_at", datetime.now(timezone.utc))


@router.delete("/assignments/{assignment_id}/done", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def unmark_done(
    assignment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    _set_flag(db, user, assignment_id, "done_at", None)


@router.put("/assignments/{assignment_id}/mute", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def mute(
    assignment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    _set_flag(db, user, assignment_id, "muted_at", datetime.now(timezone.utc))


@router.delete("/assignments/{assignment_id}/mute", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def unmute(
    assignment_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    _set_flag(db, user, assignment_id, "muted_at", None)
