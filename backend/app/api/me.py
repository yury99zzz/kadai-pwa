"""自分の情報・通知設定・コース選択・登録の削除（spec「API設計」）。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import scheduled
from ..config import get_settings
from ..db import get_db
from ..jobs.member_sync import remove_link
from ..models import Course, IosDevice, PushSubscription, TimetableRow, User, UserCourse
from ..schemas import CourseOut, CourseSlotOut, CoursesIn, MeOut, MePatch
from ..security import SESSION_COOKIE, clear_session_cookie, cookie_secure, set_session_cookie
from ..terms import course_term, current_quarter_from_db, is_in_quarter, is_past, term_label
from ..timetable import RoomSpec, display_rooms, is_room_certain
from ..timetable_lookup import rows_for_courses
from .deps import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["me"])


def build_me(db: Session, user: User) -> MeOut:
    course_count = db.execute(
        select(func.count()).select_from(UserCourse).where(UserCourse.user_id == user.id)
    ).scalar_one()
    web_push_count = db.execute(
        select(func.count()).select_from(PushSubscription).where(PushSubscription.user_id == user.id)
    ).scalar_one()
    ios_push_count = db.execute(
        select(func.count())
        .select_from(IosDevice)
        .where(
            IosDevice.user_id == user.id,
            IosDevice.bark_enabled.is_(True),
            IosDevice.bark_device_key_enc.is_not(None),
            IosDevice.bark_cipher_key_enc.is_not(None),
        )
    ).scalar_one()
    push_count = web_push_count + ios_push_count
    settings = get_settings()
    return MeOut(
        quiz_auto_submit=user.quiz_auto_submit,
        quiz_auto_available=settings.quiz_sharing_enabled and settings.quiz_in_app_enabled
        and (user.is_admin or not settings.quiz_in_app_admin_only),
        id=user.id,
        display_name=user.display_name,
        is_admin=user.is_admin,
        notify_24h=user.notify_24h,
        notify_3h=user.notify_3h,
        notify_1h=user.notify_1h,
        notify_new=user.notify_new,
        notify_feedback=user.notify_feedback,
        notify_patch=user.notify_patch,
        notify_calendar=user.notify_calendar,
        quiet_start=user.quiet_start,
        quiet_end=user.quiet_end,
        course_count=course_count,
        push_count=push_count,
    )


@router.get("/me", response_model=MeOut)
def get_me(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MeOut:
    # アプリを開くたびに Cookie の期限を1年先に延ばす。延ばさないと、登録からちょうど1年で
    # 使っている最中の人もログインが外れる（トークンは同じまま。DB には書かない）
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        set_session_cookie(response, token, secure=cookie_secure())
    return build_me(db, user)


@router.patch("/me", response_model=MeOut)
def patch_me(
    payload: MePatch,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MeOut:
    """表示名と通知設定を変える。送られてきた項目だけ更新する。"""
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(user, field, value.strip() if field == "display_name" else value)
    db.commit()
    return build_me(db, user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_me(
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> None:
    """登録と関連データをすべて消す。

    sessions / user_courses / user_assignment_state / push_subscriptions /
    device_codes / notifications は外部キーの ON DELETE CASCADE で一緒に消える。
    """
    # Canvas 連携のトークン・取得元の記録も消す（取得元の記録は外部キーでつながっていない）
    uid, name = user.id, user.display_name
    remove_link(db, user.id)
    scheduled.purge_user(db, get_settings(), user.id)  # 予約提出のPDFも消す
    db.delete(user)
    db.commit()
    logger.info("本人が登録を削除した: user_id=%s（%s）", uid, name)
    clear_session_cookie(response)


def timetable_for_courses(rows_by_course: dict[int, list[TimetableRow]]) -> dict[int, list[CourseSlotOut]]:
    """コース ID → 時間割の各コマ（コース選択画面用）。rows_by_course は rows_for_courses の結果。"""
    out: dict[int, list[CourseSlotOut]] = {}
    for course_id, rows in rows_by_course.items():
        out[course_id] = [
            CourseSlotOut(
                slot=r.slot_text or "未定",
                rooms=display_rooms(RoomSpec.from_json(r.rooms_json), r.quarter),
                certain=is_room_certain(RoomSpec.from_json(r.rooms_json), r.quarter),
            )
            for r in rows
        ]
    return out


@router.get("/courses", response_model=list[CourseOut])
def list_courses(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[CourseOut]:
    """表示中のコース一覧と、自分の選択状態。運用者が非表示にしたコースは出さない。"""
    selected = {
        row[0]
        for row in db.execute(
            select(UserCourse.course_id).where(UserCourse.user_id == user.id)
        ).all()
    }
    courses = db.execute(
        select(Course)
        .where(Course.is_hidden.is_(False), Course.is_active.is_(True))
        .order_by(Course.name)
    ).scalars()
    courses = list(courses)
    rows_by_course = rows_for_courses(db, courses)
    timetable = timetable_for_courses(rows_by_course)
    cur = current_quarter_from_db(db)
    out = []
    for c in courses:
        term = course_term(c)
        out.append(
            CourseOut(
                id=c.id,
                name=c.display_name or c.name,
                selected=c.id in selected,
                term_label=term_label(term),
                is_current=cur is not None and is_in_quarter(term, cur),
                is_past=cur is not None and is_past(term, cur),
                timetable=timetable.get(c.id, []),
                syllabus_year=rows_by_course[c.id][0].year if rows_by_course.get(c.id) else None,
                syllabus_code=rows_by_course[c.id][0].code if rows_by_course.get(c.id) else None,
            )
        )
    # 今のQを上に、終わったQ・前年度以前を下に。同じ段の中は名前順のまま
    out.sort(key=lambda c: (not c.is_current, c.is_past))
    return out


@router.put("/me/courses", response_model=list[CourseOut])
def put_my_courses(
    payload: CoursesIn,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[CourseOut]:
    """選んだコースを保存する。非表示のコースは選べない。"""
    allowed = {
        row[0]
        for row in db.execute(
            select(Course.id).where(Course.is_hidden.is_(False), Course.is_active.is_(True))
        ).all()
    }
    wanted = {cid for cid in payload.course_ids if cid in allowed}

    current = {
        row.course_id: row
        for row in db.execute(
            select(UserCourse).where(UserCourse.user_id == user.id)
        ).scalars()
    }
    for course_id in wanted - current.keys():
        db.add(UserCourse(user_id=user.id, course_id=course_id))
    for course_id in current.keys() - wanted:
        db.delete(current[course_id])
    db.commit()
    return list_courses(db, user)
