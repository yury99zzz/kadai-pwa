"""運用者だけが使えるAPI（spec「機能要件（MVP）」の管理画面）。

他のメンバーの提出状況は返さない。返すのは選択コースと登録の有無だけ。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..jobs import state
from ..models import Assignment, Course, Invite, PushSubscription, User, UserCourse
from ..schemas import (
    AdminCourseOut,
    AdminCoursePatch,
    AdminStatusOut,
    AdminUserOut,
    CoursesIn,
    InviteIn,
    InviteOut,
)
from ..security import new_code
from .deps import require_admin

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


@router.get("/status", response_model=AdminStatusOut)
def get_status(db: Session = Depends(get_db)) -> AdminStatusOut:
    now = datetime.now(timezone.utc)
    stale = state.stale_seconds(db, now)
    return AdminStatusOut(
        last_sync_at=state.get_dt(db, state.LAST_SYNC_AT),
        last_sync_age_sec=None if stale is None else int(stale),
        last_error=state.get_value(db, state.LAST_ERROR),
        last_error_at=state.get_dt(db, state.LAST_ERROR_AT),
        fail_count=state.get_int(db, state.FAIL_COUNT),
        interval_sec=state.current_interval(db, get_settings().sync_interval_sec),
        token_invalid=state.is_token_invalid(db),
        user_count=db.execute(select(func.count()).select_from(User)).scalar_one(),
        push_count=db.execute(select(func.count()).select_from(PushSubscription)).scalar_one(),
        course_count=db.execute(
            select(func.count()).select_from(Course).where(Course.is_active.is_(True))
        ).scalar_one(),
        assignment_count=db.execute(
            select(func.count()).select_from(Assignment).where(Assignment.deleted_at.is_(None))
        ).scalar_one(),
    )


@router.get("/courses", response_model=list[AdminCourseOut])
def list_all_courses(db: Session = Depends(get_db)) -> list[AdminCourseOut]:
    """非表示のコースも含めた全コースと、選択している人数。"""
    counts = dict(
        db.execute(
            select(UserCourse.course_id, func.count()).group_by(UserCourse.course_id)
        ).all()
    )
    courses = db.execute(select(Course).order_by(Course.name)).scalars()
    return [
        AdminCourseOut(
            id=c.id,
            name=c.name,
            course_code=c.course_code,
            display_name=c.display_name,
            is_hidden=c.is_hidden,
            is_default=c.is_default,
            is_active=c.is_active,
            selected_count=counts.get(c.id, 0),
        )
        for c in courses
    ]


@router.patch("/courses/{course_id}", response_model=AdminCourseOut)
def patch_course(
    course_id: int, payload: AdminCoursePatch, db: Session = Depends(get_db)
) -> AdminCourseOut:
    """表示名・表示/非表示・初期選択を変える。"""
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(status_code=404, detail="コースが見つかりません")

    for field, value in payload.model_dump(exclude_unset=True).items():
        if field == "display_name":
            # 空文字は「表示名なし」として扱う
            course.display_name = (value or "").strip() or None
        elif value is not None:
            setattr(course, field, value)
    db.commit()

    selected = db.execute(
        select(func.count()).select_from(UserCourse).where(UserCourse.course_id == course_id)
    ).scalar_one()
    return AdminCourseOut(
        id=course.id,
        name=course.name,
        course_code=course.course_code,
        display_name=course.display_name,
        is_hidden=course.is_hidden,
        is_default=course.is_default,
        is_active=course.is_active,
        selected_count=selected,
    )


@router.get("/users", response_model=list[AdminUserOut])
def list_users(db: Session = Depends(get_db)) -> list[AdminUserOut]:
    push_counts = dict(
        db.execute(
            select(PushSubscription.user_id, func.count()).group_by(PushSubscription.user_id)
        ).all()
    )
    course_ids: dict[int, list[int]] = {}
    for user_id, course_id in db.execute(
        select(UserCourse.user_id, UserCourse.course_id)
    ).all():
        course_ids.setdefault(user_id, []).append(course_id)

    users = db.execute(select(User).order_by(User.created_at)).scalars()
    return [
        AdminUserOut(
            id=u.id,
            display_name=u.display_name,
            is_admin=u.is_admin,
            created_at=u.created_at,
            last_seen_at=u.last_seen_at,
            push_count=push_counts.get(u.id, 0),
            course_ids=sorted(course_ids.get(u.id, [])),
        )
        for u in users
    ]


@router.put("/users/{user_id}/courses", response_model=AdminUserOut)
def put_user_courses(
    user_id: int, payload: CoursesIn, db: Session = Depends(get_db)
) -> AdminUserOut:
    """本人の代わりに選択コースを設定する。"""
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="メンバーが見つかりません")

    allowed = {
        row[0] for row in db.execute(select(Course.id).where(Course.is_active.is_(True))).all()
    }
    wanted = {cid for cid in payload.course_ids if cid in allowed}
    current = {
        row.course_id: row
        for row in db.execute(select(UserCourse).where(UserCourse.user_id == user_id)).scalars()
    }
    for course_id in wanted - current.keys():
        db.add(UserCourse(user_id=user_id, course_id=course_id))
    for course_id in current.keys() - wanted:
        db.delete(current[course_id])
    db.commit()

    return next(u for u in list_users(db) if u.id == user_id)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_user(
    user_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)
) -> None:
    """メンバーの登録を削除する。自分自身は消せない（設定画面から消す）。"""
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="自分の登録はこの画面からは削除できません")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="メンバーが見つかりません")
    db.delete(user)
    db.commit()


@router.get("/invites", response_model=list[InviteOut])
def list_invites(db: Session = Depends(get_db)) -> list[InviteOut]:
    invites = db.execute(select(Invite).order_by(Invite.created_at.desc())).scalars()
    return [
        InviteOut(
            code=i.code,
            expires_at=i.expires_at,
            max_uses=i.max_uses,
            used_count=i.used_count,
            revoked=i.revoked,
        )
        for i in invites
    ]


@router.post("/invites", response_model=InviteOut, status_code=status.HTTP_201_CREATED)
def create_invite(payload: InviteIn, db: Session = Depends(get_db)) -> InviteOut:
    code = new_code()
    while db.get(Invite, code) is not None:
        code = new_code()
    expires_at = (
        datetime.now(timezone.utc) + timedelta(days=payload.expires_in_days)
        if payload.expires_in_days
        else None
    )
    invite = Invite(code=code, expires_at=expires_at, max_uses=payload.max_uses)
    db.add(invite)
    db.commit()
    return InviteOut(
        code=invite.code,
        expires_at=invite.expires_at,
        max_uses=invite.max_uses,
        used_count=0,
        revoked=False,
    )


@router.delete("/invites/{code}", response_model=InviteOut)
def revoke_invite(code: str, db: Session = Depends(get_db)) -> InviteOut:
    """招待コードを無効化する（記録は残す）。"""
    invite = db.get(Invite, code.upper())
    if invite is None:
        raise HTTPException(status_code=404, detail="招待コードが見つかりません")
    invite.revoked = True
    db.commit()
    return InviteOut(
        code=invite.code,
        expires_at=invite.expires_at,
        max_uses=invite.max_uses,
        used_count=invite.used_count,
        revoked=invite.revoked,
    )
