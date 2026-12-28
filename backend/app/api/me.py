"""自分の情報・通知設定・コース選択・登録の削除（spec「API設計」）。"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..apns_push import push_target_filter
from .. import scheduled
from ..config import get_settings
from ..db import get_db
from ..jobs.member_sync import remove_link
from ..models import (QUIZ_CONSENT_VERSION, Course, IosDevice, PushSubscription, RoomChoice,
                      TimetableRow, User, UserCourse, UserSession, utcnow)
from ..room_choices import SEPARATOR, apply_choice, load_choices
from ..schemas import CourseOut, CourseSlotOut, MeOut, MePatch, SessionOut
from ..security import SESSION_COOKIE, clear_session_cookie, cookie_secure, set_session_cookie
from ..terms import course_term, current_quarter_from_db, is_in_quarter, is_past, term_label
from ..timetable import RoomSpec, display_rooms, is_room_certain
from ..timetable_lookup import rows_for_courses
from .deps import bearer_token, get_current_user, get_current_user_and_session, needs_canvas_link

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["me"])


def build_me(db: Session, user: User, *, ios: bool = False) -> MeOut:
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
            push_target_filter(),
        )
    ).scalar_one()
    push_count = web_push_count + ios_push_count
    settings = get_settings()
    return MeOut(
        library_key=f"{user.id}-{int(user.created_at.timestamp() * 1_000_000)}",
        quiz_auto_submit=user.quiz_auto_submit,
        quiz_auto_available=settings.quiz_auto_available_for(user.is_admin),
        quiz_share_answers=user.quiz_sharing_allowed,
        quiz_data_consent=user.quiz_sharing_allowed,
        quiz_consent_available=settings.quiz_sharing_enabled,
        quiz_consent_required=(
            settings.quiz_sharing_enabled and not user.quiz_choice_current
            and (ios or not user.quiz_sharing_allowed)
        ),
        quiz_share_available=settings.quiz_sharing_enabled and settings.quiz_answer_sharing_enabled,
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
        canvas_required=needs_canvas_link(db, user),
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
    return build_me(db, user, ios=bool(bearer_token(request)))


@router.patch("/me", response_model=MeOut)
def patch_me(
    request: Request,
    payload: MePatch,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MeOut:
    """表示名と通知設定を変える。送られてきた項目だけ更新する。"""
    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    version = changes.pop("quiz_consent_version", None)
    # 旧版の掲載スイッチだけでは、再利用まで許可したことにしない。停止は旧版でも受け付ける。
    legacy = changes.pop("quiz_share_answers", None)
    if legacy is False and "quiz_data_consent" not in changes:
        # 旧画面での停止は尊重し、新しい説明文を確認した記録にはしない。
        user.quiz_share_inherited = False
        user.quiz_share_answers = False
        user.quiz_data_consent = False
        user.quiz_consent_version = None
        user.quiz_consent_at = None
    elif legacy is True and "quiz_data_consent" not in changes:
        raise HTTPException(status_code=409, detail="最新版で回答の提供範囲を確認してください")
    if "quiz_data_consent" in changes:
        if version != QUIZ_CONSENT_VERSION:
            raise HTTPException(status_code=409, detail="最新版で回答の提供範囲を確認してください")
        user.quiz_share_inherited = False
        user.quiz_consent_at = utcnow()
        user.quiz_consent_version = version
        changes["quiz_share_answers"] = changes["quiz_data_consent"]
    for field, value in changes.items():
        setattr(user, field, value.strip() if field == "display_name" else value)
    db.commit()
    return build_me(db, user, ios=bool(bearer_token(request)))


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


def device_name(user_agent: str | None) -> str:
    """端末の一覧に出す名前（ブラウザの名乗りから、機種とブラウザだけを読む）。"""
    ua = user_agent or ""
    if ua.startswith("Kadai") or "CFNetwork" in ua:
        return "iPhone のアプリ"
    kind = next(
        (name for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                                ("Windows", "Windows"), ("Macintosh", "Mac"), ("CrOS", "Chromebook"),
                                ("Linux", "Linux")) if key in ua),
        "不明な端末",
    )
    browser = next(
        (name for key, name in (("Edg", "Edge"), ("CriOS", "Chrome"), ("FxiOS", "Firefox"),
                                ("Firefox", "Firefox"), ("Chrome", "Chrome"), ("Safari", "Safari")) if key in ua),
        "",
    )
    return f"{kind}（{browser}）" if browser else kind


def end_session(db: Session, row: UserSession) -> None:
    """1つの端末のログインを終わらせ、その端末への通知も止める。commit は呼び出し側で行う。"""
    subs = db.execute(select(PushSubscription).where(PushSubscription.user_id == row.user_id)).scalars().all()
    for sub in subs:
        # つながりを記録する前の古い送り先は、ブラウザの名乗りが同じものを消す
        # （まだ使っている端末の分なら、次にアプリを開いた時に自動で登録し直される）
        if sub.session_id == row.id or (sub.session_id is None and sub.user_agent == row.user_agent):
            db.delete(sub)
    for dev in db.execute(select(IosDevice).where(IosDevice.session_id == row.id)).scalars():
        db.delete(dev)
    db.flush()
    db.delete(row)


@router.get("/me/sessions", response_model=list[SessionOut])
def list_sessions(
    db: Session = Depends(get_db),
    auth: tuple[User, UserSession] = Depends(get_current_user_and_session),
) -> list[SessionOut]:
    """ログインしている端末の一覧。今の端末を先頭に、最近使った順。"""
    user, current = auth
    rows = db.execute(select(UserSession).where(UserSession.user_id == user.id)).scalars().all()
    rows = sorted(rows, key=lambda r: (r.id != current.id, -(r.last_seen_at or r.created_at).timestamp()))
    return [
        SessionOut(
            id=r.id, device=device_name(r.user_agent), created_at=r.created_at,
            last_seen_at=r.last_seen_at, is_current=r.id == current.id,
        )
        for r in rows
    ]


@router.delete("/me/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_session(
    session_id: int,
    response: Response,
    db: Session = Depends(get_db),
    auth: tuple[User, UserSession] = Depends(get_current_user_and_session),
) -> None:
    """端末をログアウトさせる（自分の端末だけ。失くした端末を遠くから止める時にも使う）。"""
    user, current = auth
    row = db.get(UserSession, session_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(status_code=404, detail="端末が見つかりません")
    is_current = row.id == current.id
    end_session(db, row)
    db.commit()
    logger.info("端末をログアウトさせた: user_id=%s session_id=%s 自分=%s", user.id, session_id, is_current)
    if is_current:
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
    """自分のコースの一覧。選ぶ画面はなく、受講に合わせて自動で決まる（course_selection）。

    運用者が非表示にしたコースは出さない。
    """
    selected = {
        row[0]
        for row in db.execute(
            select(UserCourse.course_id).where(UserCourse.user_id == user.id)
        ).all()
    }
    courses = db.execute(
        select(Course)
        .where(
            Course.id.in_(selected), Course.is_hidden.is_(False), Course.is_active.is_(True)
        )
        .order_by(Course.name)
    ).scalars()
    courses = list(courses)
    rows_by_course = rows_for_courses(db, courses)
    timetable = timetable_for_courses(rows_by_course)
    choices = load_choices(db, user.id)
    for course_id, slots in timetable.items():
        for s in slots:
            s.rooms, s.certain, s.options = apply_choice(choices, course_id, s.rooms, s.certain)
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


class RoomChoiceIn(BaseModel):
    # 画面に出ていた候補の文字列（「A または B」）
    options: str = Field(max_length=255)
    # None は選び直し（未選択に戻す）
    room: str | None = Field(default=None, max_length=128)


@router.put("/courses/{course_id}/room", status_code=status.HTTP_204_NO_CONTENT)
def put_room_choice(
    course_id: int, body: RoomChoiceIn, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> None:
    """分かれる授業の、自分の教室を選ぶ。本人の表示にだけ使う。"""
    if db.get(UserCourse, (user.id, course_id)) is None:
        raise HTTPException(status_code=404, detail="コースが見つかりません")
    options = body.options.split(SEPARATOR)
    if len(options) < 2 or (body.room is not None and body.room not in options):
        raise HTTPException(status_code=400, detail="その教室は選べません")
    row = db.get(RoomChoice, (user.id, course_id, body.options))
    if body.room is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(RoomChoice(user_id=user.id, course_id=course_id, options=body.options, room=body.room))
    else:
        row.room = body.room
    db.commit()
