"""iOS ネイティブアプリ専用 API（docs/ios_design.md 第3〜4章）。

- POST /api/ios/register, POST /api/ios/device-login : Bearer トークンを JSON で返す認証入口
- GET/PUT /api/ios/devices/me, POST /api/ios/devices/test-push : Bark E2EE ペアリング・通知モード設定
- GET /api/ios/sync : Local-First DB 用の一括同期（SQLite のみ参照・Canvas 通信ゼロ）
- GET /api/ios/widget-summary : WidgetKit 用の超軽量要約（SQLite のみ参照・Canvas 通信ゼロ）
- GET /api/ios/syllabus-bundle : 端末内 FTS5 構築用のシラバス一括バンドル（ETag / 304 対応）
- GET /api/ios/gbox-repo.json, GET /api/ios/releases/{filename} : GBox プライベート更新ソース
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from .. import apns_push
from ..bark_push import is_valid_bark_cipher_key, send_bark_one
from ..canvas.token_crypto import TokenCryptoUnavailable, encrypt_token
from ..config import get_settings
from ..course_selection import auto_select_for_user
from ..db import get_db
from ..jobs.notify import JST, canvas_unsubmitted, compute_pending_state_hash
from ..models import (
    Assignment,
    CanvasLink,
    Course,
    DeviceCode,
    Invite,
    IosDevice,
    ScheduledSubmission,
    SyllabusCourse,
    User,
    UserAssignmentState,
    UserCourse,
    UserSession,
)
from ..patch_notes import load_notes
from ..portal_overlay import today_jst
from ..push import TAG_TEST
from ..schemas import AssignmentOut, CourseOut, DeviceLoginIn, MeOut, RegisterIn, WeekTimetableOut
from ..security import (
    client_ip,
    hash_token,
    new_session_token,
    normalize_code,
    register_limiter,
)
from ..terms import current_quarter_from_db
from .assignments import _to_out
from .calendar import MAX_DAYS, CalendarDayOut, calendar as build_calendar_days
from .deps import get_current_user, get_current_user_and_session, needs_canvas_link
from .me import build_me, list_courses
from .portal import ClassNoticeOut, MessageOut, list_messages, my_class_notices
from .timetable import annotate_with_portal, apply_room_choices, my_courses, quarter_cells, SHOWN_WEEKDAYS, PERIOD_TIMES, WeekPeriodOut

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ios", tags=["ios"])

NotifMode = Literal["bark_all", "hybrid", "local_only"]
_VALID_MODES: set[str] = {"bark_all", "hybrid", "local_only"}
_IPA_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.ipa$")


class IosAuthOut(BaseModel):
    session_token: str
    me: MeOut


class IosDeviceOut(BaseModel):
    registered: bool
    device_name: str
    notif_mode: NotifMode
    bark_enabled: bool
    has_bark_keys: bool
    # サーバーから APNs で通知を送れる状態（鍵が設定済みで、この端末の通知先がある）
    apns_active: bool = False
    mute_web_push: bool
    bark_server_url: str
    local_horizon_at: datetime | None
    local_state_hash: str | None
    app_version: str | None
    last_push_at: datetime | None


class IosAssignmentItem(AssignmentOut):
    quiz_version: int = 0
    canvas_updated_at: datetime | None = None
    status: Literal["pending", "done", "muted"]
    description: str | None = None
    scheduled_status: str | None = None


class IosSyncOut(BaseModel):
    server_now: datetime
    me: MeOut
    canvas_linked: bool
    canvas_status: str | None
    pending_state_hash: str
    courses: list[CourseOut]
    assignments: list[IosAssignmentItem]
    timetable: WeekTimetableOut
    calendar_days: list[CalendarDayOut]
    class_notices: list[ClassNoticeOut]
    portal_messages: list[MessageOut]
    patch_notes: list[dict[str, Any]]
    syllabus_etag: str


class WidgetAssignmentItem(BaseModel):
    id: str
    title: str
    course_name: str
    due_at: datetime | None
    unlock_at: datetime | None
    quiz_kind: str | None
    urgency: Literal["red", "amber", "normal", "none"]


class WidgetClassItem(BaseModel):
    day: str
    period_no: int
    start: str
    end: str
    course_id: int
    name: str
    rooms: str
    status: Literal["normal", "cancelled", "makeup"]
    room_changed: bool
    exam_hint: str | None = None


class WidgetSummaryOut(BaseModel):
    generated_at: datetime
    pending_total: int
    urgent_count_24h: int
    upcoming_assignments: list[WidgetAssignmentItem]
    today_status: Literal["class", "no_class", "off"]
    today_label: str | None
    upcoming_classes: list[WidgetClassItem]


class SyllabusBundleItem(BaseModel):
    year: int
    code: str
    name: str
    name_en: str
    teachers: str
    dept: str
    grade: str
    credits: str
    term_text: str
    slots_text: str
    quarters: str
    purpose: str
    goals: str
    grading: str
    notes: str
    plan_json: str
    textbooks_json: str


class SyllabusBundleOut(BaseModel):
    etag: str
    count: int
    items: list[SyllabusBundleItem]


def _create_bearer_session(db: Session, user: User, request: Request) -> str:
    token = new_session_token()
    db.add(
        UserSession(
            user_id=user.id,
            token_hash=hash_token(token),
            user_agent=request.headers.get("User-Agent"),
        )
    )
    db.commit()
    return token


def _bark_public_url() -> str:
    domain = (get_settings().domain or "localhost").strip()
    scheme = "http" if domain in {"localhost", "127.0.0.1", ""} else "https"
    host = domain or "localhost"
    return f"{scheme}://{host}/bark"


def compute_syllabus_etag(db: Session) -> str:
    count, max_fetched = db.execute(
        select(func.count(SyllabusCourse.id), func.max(SyllabusCourse.fetched_at))
    ).one()
    raw = f"{count}:{max_fetched.isoformat() if max_fetched is not None else 'none'}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@router.post("/register", response_model=IosAuthOut, status_code=status.HTTP_201_CREATED)
def ios_register(
    payload: RegisterIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> IosAuthOut:
    """iOS アプリ用の新規登録。Cookie ではなく JSON 本文で Bearer トークンを返す。"""
    register_limiter.check(client_ip(request))
    response.headers["Cache-Control"] = "no-store"

    code = normalize_code(payload.invite_code)
    now = datetime.now(timezone.utc)
    invite = db.get(Invite, code)
    if invite is None or invite.revoked:
        raise HTTPException(status_code=400, detail="招待コードが正しくありません")
    if invite.expires_at is not None and invite.expires_at <= now:
        raise HTTPException(status_code=400, detail="招待コードの期限が切れています")
    if invite.max_uses is not None and invite.used_count >= invite.max_uses:
        raise HTTPException(status_code=400, detail="この招待コードは使用上限に達しています")

    is_first = db.execute(select(func.count()).select_from(User)).scalar_one() == 0
    user = User(display_name=payload.display_name, is_admin=is_first)
    db.add(user)
    db.flush()

    defaults = db.execute(
        select(Course.id).where(
            Course.is_default.is_(True), Course.is_hidden.is_(False), Course.is_active.is_(True)
        )
    ).scalars()
    for course_id in defaults:
        db.add(UserCourse(user_id=user.id, course_id=course_id))
    db.flush()
    auto_select_for_user(db, user, current_quarter_from_db(db, now))

    invite.used_count += 1
    token = _create_bearer_session(db, user, request)
    logger.info("iOS登録: user_id=%s admin=%s", user.id, user.is_admin)
    return IosAuthOut(session_token=token, me=build_me(db, user))


@router.post("/device-login", response_model=IosAuthOut)
def ios_device_login(
    payload: DeviceLoginIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> IosAuthOut:
    """iOS アプリ用のワンタイムコードログイン。既存の端末セッションは維持する。"""
    register_limiter.check(client_ip(request))
    response.headers["Cache-Control"] = "no-store"

    now = datetime.now(timezone.utc)
    row = db.get(DeviceCode, normalize_code(payload.code))
    if row is None or row.expires_at <= now:
        raise HTTPException(status_code=400, detail="コードが正しくないか、期限が切れています")

    user = db.get(User, row.user_id)
    if user is None:
        raise HTTPException(status_code=400, detail="登録が見つかりません")

    db.delete(row)
    token = _create_bearer_session(db, user, request)
    logger.info("iOS端末追加ログイン: user_id=%s", user.id)
    return IosAuthOut(session_token=token, me=build_me(db, user))


def _device_to_out(dev: IosDevice | None) -> IosDeviceOut:
    if dev is None:
        return IosDeviceOut(
            registered=False,
            device_name="iPhone",
            notif_mode="bark_all",
            bark_enabled=False,
            has_bark_keys=False,
            mute_web_push=True,
            bark_server_url=_bark_public_url(),
            local_horizon_at=None,
            local_state_hash=None,
            app_version=None,
            last_push_at=None,
        )
    has_keys = bool(dev.bark_device_key_enc and dev.bark_cipher_key_enc)
    return IosDeviceOut(
        registered=True,
        device_name=dev.device_name,
        notif_mode=dev.notif_mode,  # type: ignore[arg-type]
        bark_enabled=dev.bark_enabled and has_keys,
        has_bark_keys=has_keys,
        apns_active=apns_push.uses_apns(dev),
        mute_web_push=dev.mute_web_push,
        bark_server_url=_bark_public_url(),
        local_horizon_at=dev.local_horizon_at,
        local_state_hash=dev.local_state_hash,
        app_version=dev.app_version,
        last_push_at=dev.last_push_at,
    )


@router.get("/devices/me", response_model=IosDeviceOut)
def get_my_ios_device(
    response: Response,
    db: Session = Depends(get_db),
    auth: tuple[User, UserSession] = Depends(get_current_user_and_session),
) -> IosDeviceOut:
    response.headers["Cache-Control"] = "no-store"
    user, session_row = auth
    dev = db.execute(
        select(IosDevice).where(IosDevice.user_id == user.id, IosDevice.session_id == session_row.id)
    ).scalar_one_or_none()
    return _device_to_out(dev)


@router.put("/devices/me", response_model=IosDeviceOut)
async def upsert_my_ios_device(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    auth: tuple[User, UserSession] = Depends(get_current_user_and_session),
) -> IosDeviceOut:
    """iOS 端末の通知設定・Bark E2EE 鍵を更新する。

    Pydantic の 422 エラーが秘密鍵文字列をそのまま返してしまうのを防ぐため、自前で入力を検証する。
    """
    response.headers["Cache-Control"] = "no-store"
    user, session_row = auth

    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="JSON の形式が正しくありません") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="リクエスト本文はオブジェクトである必要があります")

    dev = db.execute(
        select(IosDevice).where(IosDevice.user_id == user.id, IosDevice.session_id == session_row.id)
    ).scalar_one_or_none()
    now = datetime.now(timezone.utc)

    # バリデーション失敗時に DB セッションを汚さないよう、すべての検証と暗号化を先に済ませてからモデルへ反映する
    updates: dict[str, Any] = {}

    if "device_name" in body and body["device_name"] is not None:
        if not isinstance(body["device_name"], str) or not (1 <= len(body["device_name"].strip()) <= 64):
            raise HTTPException(status_code=400, detail="端末名は1〜64文字で指定してください")
        updates["device_name"] = body["device_name"].strip()

    if "notif_mode" in body and body["notif_mode"] is not None:
        if not isinstance(body["notif_mode"], str) or body["notif_mode"] not in _VALID_MODES:
            raise HTTPException(status_code=400, detail="通知モードが不正です")
        updates["notif_mode"] = body["notif_mode"]

    if "mute_web_push" in body and body["mute_web_push"] is not None:
        if not isinstance(body["mute_web_push"], bool):
            raise HTTPException(status_code=400, detail="mute_web_push は真偽値で指定してください")
        updates["mute_web_push"] = body["mute_web_push"]

    if "app_version" in body:
        val = body["app_version"]
        if val is not None and (not isinstance(val, str) or len(val) > 32):
            raise HTTPException(status_code=400, detail="app_version が長すぎます")
        updates["app_version"] = val.strip() if isinstance(val, str) and val.strip() else None

    if "local_state_hash" in body:
        val = body["local_state_hash"]
        if val is not None and (not isinstance(val, str) or len(val) > 64):
            raise HTTPException(status_code=400, detail="local_state_hash が不正です")
        updates["local_state_hash"] = val.strip() if isinstance(val, str) and val.strip() else None

    if "local_horizon_at" in body:
        val = body["local_horizon_at"]
        if val is None or val == "":
            updates["local_horizon_at"] = None
        elif isinstance(val, str):
            try:
                parsed = datetime.fromisoformat(val.replace("Z", "+00:00"))
            except ValueError:
                raise HTTPException(status_code=400, detail="local_horizon_at の日時形式が不正です") from None
            updates["local_horizon_at"] = (
                parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
            )
        else:
            raise HTTPException(status_code=400, detail="local_horizon_at の形式が不正です")

    if "apns_token" in body:
        val = body["apns_token"]
        if val is None or val == "":
            updates["apns_token"] = None
        elif isinstance(val, str) and re.fullmatch(r"[0-9a-fA-F]{64,200}", val):
            updates["apns_token"] = val.lower()
            # 同じ iPhone で別の人・別のログインに替わった時、前の行に送り続けない
            stale = update(IosDevice).where(IosDevice.apns_token == val.lower())
            if dev is not None:
                stale = stale.where(IosDevice.id != dev.id)
            db.execute(stale.values(apns_token=None))
        else:
            raise HTTPException(status_code=400, detail="通知の宛先の形式が正しくありません")

    settings = get_settings()
    next_dk = dev.bark_device_key_enc if dev is not None else None
    next_ck = dev.bark_cipher_key_enc if dev is not None else None
    next_enabled = dev.bark_enabled if dev is not None else False

    if "bark_device_key" in body:
        raw_dk = body["bark_device_key"]
        if raw_dk is None or raw_dk == "":
            next_dk = None
            next_enabled = False
        elif isinstance(raw_dk, str) and 8 <= len(raw_dk.strip()) <= 128 and "/" not in raw_dk.strip():
            try:
                next_dk = encrypt_token(raw_dk.strip(), settings.canvas_token_key)
            except TokenCryptoUnavailable:
                raise HTTPException(status_code=503, detail="サーバーの暗号化鍵が未設定です") from None
        else:
            raise HTTPException(status_code=400, detail="Bark デバイスキーの形式が正しくありません")
        updates["bark_device_key_enc"] = next_dk

    if "bark_cipher_key" in body:
        raw_ck = body["bark_cipher_key"]
        if raw_ck is None or raw_ck == "":
            next_ck = None
            next_enabled = False
        elif isinstance(raw_ck, str) and is_valid_bark_cipher_key(raw_ck):
            try:
                next_ck = encrypt_token(raw_ck, settings.canvas_token_key)
            except TokenCryptoUnavailable:
                raise HTTPException(status_code=503, detail="サーバーの暗号化鍵が未設定です") from None
        else:
            raise HTTPException(status_code=400, detail="Bark 暗号鍵は32文字の英数字・記号で指定してください")
        updates["bark_cipher_key_enc"] = next_ck

    if "bark_enabled" in body and body["bark_enabled"] is not None:
        if not isinstance(body["bark_enabled"], bool):
            raise HTTPException(status_code=400, detail="bark_enabled は真偽値で指定してください")
        if body["bark_enabled"] and not (next_dk and next_ck):
            raise HTTPException(status_code=400, detail="Bark のデバイスキーと暗号鍵を先に設定してください")
        next_enabled = body["bark_enabled"]
    updates["bark_enabled"] = next_enabled

    if dev is None:
        dev = IosDevice(user_id=user.id, session_id=session_row.id, created_at=now)
        db.add(dev)
    for k, v in updates.items():
        setattr(dev, k, v)
    dev.last_seen_at = now
    db.commit()
    return _device_to_out(dev)


@router.post("/devices/test-push")
def test_my_ios_bark_push(
    db: Session = Depends(get_db),
    auth: tuple[User, UserSession] = Depends(get_current_user_and_session),
) -> dict[str, int]:
    """現在の iOS 端末へ E2EE テスト通知を1通送る。"""
    user, session_row = auth
    dev = db.execute(
        select(IosDevice).where(IosDevice.user_id == user.id, IosDevice.session_id == session_row.id)
    ).scalar_one_or_none()
    if dev is not None and apns_push.uses_apns(dev):
        ok, _disabled = apns_push.send_apns_one(
            dev,
            title="テスト通知",
            body="サーバーからの通知が届いています。",
            url="/settings",
            tag=TAG_TEST,
            ttl=3600,
        )
        db.commit()
        return {"sent": 1 if ok else 0}
    if dev is None or not (dev.bark_enabled and dev.bark_device_key_enc and dev.bark_cipher_key_enc):
        raise HTTPException(status_code=400, detail="サーバーからの通知がまだ有効になっていません")

    ok, _disabled = send_bark_one(
        db,
        dev,
        title="テスト通知（E2EE）",
        body="暗号化プッシュとディープリンクが正常に動作しています。",
        url="/settings",
        tag=TAG_TEST,
    )
    db.commit()
    return {"sent": 1 if ok else 0}


def build_ios_sync(
    db: Session,
    user: User,
    *,
    now: datetime | None = None,
    calendar_start: date | None = None,
    calendar_end: date | None = None,
    include_descriptions: bool = True,
) -> IosSyncOut:
    """SQLite のみから iOS アプリ用の全タブ一括スナップショットを組み立てる（Canvas 通信ゼロ）。"""
    now_utc = now or datetime.now(timezone.utc)
    today = today_jst(now_utc)
    c_start = calendar_start or (today - timedelta(days=today.weekday()))
    c_end = calendar_end or (c_start + timedelta(days=34))
    if c_end < c_start or (c_end - c_start).days >= MAX_DAYS:
        raise HTTPException(status_code=422, detail=f"カレンダー期間は{MAX_DAYS}日までです")

    cur = current_quarter_from_db(db, now_utc)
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
        )
    ).all()

    sched_map = dict(
        db.execute(
            select(ScheduledSubmission.assignment_id, ScheduledSubmission.status).where(
                ScheduledSubmission.user_id == user.id,
                ScheduledSubmission.status.in_(("pending", "submitting")),
            )
        ).all()
    )

    items: list[IosAssignmentItem] = []
    for assignment, course, state in rows:
        done = state is not None and state.done_at is not None
        muted = state is not None and state.muted_at is not None
        item_status: Literal["pending", "done", "muted"] = (
            "done" if done else ("muted" if muted else "pending")
        )
        base = _to_out(
            assignment,
            course,
            state,
            canvas_unsubmitted(db, user, assignment, state),
            cur,
        )
        items.append(
            IosAssignmentItem(
                **base.model_dump(),
                status=item_status,
                description=assignment.description if include_descriptions else None,
                canvas_updated_at=assignment.canvas_updated_at,
                quiz_version=assignment.quiz_version,
                scheduled_status=sched_map.get(assignment.id),
            )
        )
    items.sort(key=lambda a: (a.due_at is None, a.due_at or datetime.max.replace(tzinfo=timezone.utc), a.id))

    q = cur.quarter if cur else 1
    built_tt = quarter_cells(db, my_courses(db, user), q, cur.year if cur else None)
    annotate_with_portal(db, built_tt, q, now_utc)
    apply_room_choices(db, user.id, built_tt)
    tt_out = WeekTimetableOut(
        year=built_tt.year,
        quarter=q,
        current_quarter=cur.quarter if cur else None,
        weekdays=list(SHOWN_WEEKDAYS),
        periods=[WeekPeriodOut(no=n, start=s, end=e) for n, (s, e) in PERIOD_TIMES.items()],
        cells=[[[x[0] for x in cell] for cell in day] for day in built_tt.cells],
        unscheduled=built_tt.unscheduled,
        missing_count=built_tt.missing,
    )

    link = db.get(CanvasLink, user.id)
    # 連携するまでは、課題も授業の情報も返さない（コースは選ばれていないので、上の一覧はもともと空）
    locked = needs_canvas_link(db, user)
    public_notes = [
        {k: v for k, v in n.items() if k != "notify"}
        for n in load_notes()[:20]
    ]

    return IosSyncOut(
        server_now=now_utc,
        me=build_me(db, user),
        canvas_linked=link is not None,
        canvas_status=link.status if link is not None else None,
        pending_state_hash=compute_pending_state_hash(db, user.id),
        courses=list_courses(db=db, user=user),
        assignments=items,
        timetable=tt_out,
        calendar_days=[] if locked else build_calendar_days(start=c_start, end=c_end, db=db, user=user),
        class_notices=[] if locked else my_class_notices(db=db, user=user),
        portal_messages=[] if locked else list_messages(db=db, user=user)[:50],
        patch_notes=public_notes,
        syllabus_etag=compute_syllabus_etag(db),
    )


@router.get("/sync", response_model=IosSyncOut)
def ios_sync(
    response: Response,
    calendar_start: date | None = Query(default=None),
    calendar_end: date | None = Query(default=None),
    include_descriptions: bool = Query(default=True),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> IosSyncOut:
    response.headers["Cache-Control"] = "no-store"
    return build_ios_sync(
        db,
        user,
        calendar_start=calendar_start,
        calendar_end=calendar_end,
        include_descriptions=include_descriptions,
    )


def _urgency_level(due_at: datetime | None, now_utc: datetime) -> Literal["red", "amber", "normal", "none"]:
    if due_at is None:
        return "none"
    diff = (due_at - now_utc).total_seconds()
    if diff <= 24 * 3600:
        return "red"
    if diff <= 3 * 86400:
        return "amber"
    return "normal"


def build_widget_summary(
    db: Session, user: User, *, now: datetime | None = None
) -> WidgetSummaryOut:
    """WidgetKit 用の超軽量要約（2KB 未満、SQLite のみ参照・Canvas 通信ゼロ）。"""
    now_utc = now or datetime.now(timezone.utc)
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
            UserAssignmentState.done_at.is_(None),
            UserAssignmentState.muted_at.is_(None),
        )
    ).all()

    pending_total = len(rows)
    urgent_count_24h = 0
    upcoming_candidates: list[tuple[Assignment, Course]] = []
    for assignment, course, _state in rows:
        if assignment.due_at is not None:
            rem = (assignment.due_at - now_utc).total_seconds()
            if 0 < rem <= 24 * 3600:
                urgent_count_24h += 1
            # これから締切が来る課題（または直近6時間以内に過ぎたばかりの未提出）を Widget 上位に出す
            if rem > -6 * 3600:
                upcoming_candidates.append((assignment, course))
        else:
            upcoming_candidates.append((assignment, course))

    upcoming_candidates.sort(
        key=lambda pair: (
            pair[0].due_at is None,
            pair[0].due_at or datetime.max.replace(tzinfo=timezone.utc),
            pair[0].id,
        )
    )

    upcoming_assignments = [
        WidgetAssignmentItem(
            id=a.id,
            title=a.title,
            course_name=c.display_name or c.name,
            due_at=a.due_at,
            unlock_at=a.unlock_at,
            quiz_kind=a.quiz_kind if a.quiz_kind in ("new", "classic") else None,
            urgency=_urgency_level(a.due_at, now_utc),
        )
        for a, c in upcoming_candidates[:5]
    ]

    today = today_jst(now_utc)
    now_hhmm = now_utc.astimezone(JST).strftime("%H:%M")
    cal_days = build_calendar_days(start=today, end=today + timedelta(days=1), db=db, user=user)
    today_day = cal_days[0]
    upcoming_classes: list[WidgetClassItem] = []

    for d in cal_days:
        is_today = d.date == today
        for cls in d.classes:
            # 今日のすでに終了時刻を過ぎた授業はスキップして次の教室を目立たせる
            if is_today and cls.end < now_hhmm:
                continue
            upcoming_classes.append(
                WidgetClassItem(
                    day=d.date.isoformat(),
                    period_no=cls.period_no,
                    start=cls.start,
                    end=cls.end,
                    course_id=cls.course_id,
                    name=cls.name,
                    rooms=cls.rooms,
                    status=cls.status,
                    room_changed=cls.room_changed,
                    exam_hint=cls.exam_hint if not cls.exam_dismissed else None,
                )
            )
            if len(upcoming_classes) >= 6:
                break
        if len(upcoming_classes) >= 6:
            break

    return WidgetSummaryOut(
        generated_at=now_utc,
        pending_total=pending_total,
        urgent_count_24h=urgent_count_24h,
        upcoming_assignments=upcoming_assignments,
        today_status=today_day.status,
        today_label=today_day.label or today_day.holiday,
        upcoming_classes=upcoming_classes,
    )


@router.get("/widget-summary", response_model=WidgetSummaryOut)
def ios_widget_summary(
    response: Response,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> WidgetSummaryOut:
    response.headers["Cache-Control"] = "no-store"
    return build_widget_summary(db, user)


@router.get("/syllabus-bundle", response_model=SyllabusBundleOut)
def ios_syllabus_bundle(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    _user: User = Depends(get_current_user),
):
    """端末内 FTS5 全文検索用のシラバス一括バンドル。If-None-Match が一致すれば 304 を返す。"""
    etag = compute_syllabus_etag(db)
    inm = (request.headers.get("If-None-Match") or "").strip().strip('"')
    if inm and inm == etag:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers={"ETag": f'"{etag}"'})

    rows = db.execute(
        select(SyllabusCourse).order_by(SyllabusCourse.year.desc(), SyllabusCourse.code)
    ).scalars().all()
    response.headers["ETag"] = f'"{etag}"'
    response.headers["Cache-Control"] = "private, no-cache"
    return SyllabusBundleOut(
        etag=etag,
        count=len(rows),
        items=[
            SyllabusBundleItem(
                year=r.year,
                code=r.code,
                name=r.name,
                name_en=r.name_en,
                teachers=r.teachers,
                dept=r.dept,
                grade=r.grade,
                credits=r.credits,
                term_text=r.term_text,
                slots_text=r.slots_text,
                quarters=r.quarters,
                purpose=r.purpose,
                goals=r.goals,
                grading=r.grading,
                notes=r.notes,
                plan_json=r.plan_json,
                textbooks_json=r.textbooks_json,
            )
            for r in rows
        ],
    )


def _verify_repo_key(key: str) -> None:
    expected = (get_settings().ios_repo_token or "").strip()
    if not expected or not key or not secrets.compare_digest(key, expected):
        raise HTTPException(status_code=404, detail="見つかりません")


@router.get("/gbox-repo.json")
def gbox_repo_manifest(request: Request, response: Response, key: str = Query(default="")) -> dict[str, Any]:
    """GBox / AltStore 互換のプライベート更新ソース JSON。IOS_REPO_TOKEN が一致した時だけ返す。"""
    _verify_repo_key(key)
    response.headers["Cache-Control"] = "no-store"

    settings = get_settings()
    domain = (settings.domain or request.url.hostname or "localhost").strip()
    scheme = "http" if domain in {"localhost", "127.0.0.1"} else "https"
    base_url = f"{scheme}://{domain}"

    notes = load_notes()
    latest = notes[0] if notes else {"date": "2026-12-17", "title": "初期リリース", "summary": ""}
    rel_dir = Path(settings.ios_release_dir)
    meta_file = rel_dir / "release.json"
    version = "0.1.0"
    ipa_name = "Kadai.ipa"
    if meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(meta, dict):
                version = str(meta.get("version") or version)
                cand = str(meta.get("filename") or ipa_name)
                if _IPA_FILENAME_RE.match(cand):
                    ipa_name = cand
        except ValueError:
            pass

    return {
        "name": "課題リマインダー Private Repo",
        "identifier": "jp.ac.nu.cit.kadai.repo",
        "apps": [
            {
                "name": "課題リマインダー",
                "bundleIdentifier": "jp.ac.nu.cit.kadai.app",
                "version": version,
                "versionDate": f"{latest['date']}T12:00:00+09:00",
                "versionDescription": f"{latest['title']}\n{latest.get('summary', '')}".strip(),
                "downloadURL": f"{base_url}/api/ios/releases/{ipa_name}?key={key}",
                "iconURL": f"{base_url}/pwa-512x512.png",
                "localizedDescription": "日大生産工学部 Canvas・時間割・ポータル統合 iOS ネイティブアプリ",
            }
        ],
    }


@router.get("/releases/{filename}")
def download_ios_release(filename: str, key: str = Query(default="")) -> FileResponse:
    """プライベート GBox ソース向けの IPA ファイル配信。"""
    _verify_repo_key(key)
    if not _IPA_FILENAME_RE.match(filename):
        raise HTTPException(status_code=404, detail="見つかりません")
    base_dir = Path(get_settings().ios_release_dir).resolve()
    target = (base_dir / filename).resolve()
    if target.parent != base_dir or not target.is_file():
        raise HTTPException(status_code=404, detail="見つかりません")
    return FileResponse(
        target,
        media_type="application/octet-stream",
        filename=filename,
        headers={"Cache-Control": "no-store"},
    )
