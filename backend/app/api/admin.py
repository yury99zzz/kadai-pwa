"""運用者だけが使えるAPI（spec「機能要件（MVP）」の管理画面）。

運用者は例外として、予約提出と小テストの自動提出の状態（名前と課題名）も見られる（CLAUDE.md）。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..apns_push import push_target_filter
from .. import admin_health, scheduled
from ..canvas.client import CanvasAuthError, CanvasClient, CanvasError
from ..canvas.token_crypto import TokenDecryptError, decrypt_token
from ..config import get_settings
from ..course_selection import auto_select_for_all
from ..db import get_db
from ..google_sheets import SheetsClient
from ..jobs import state
from ..jobs import timetable_sync as ts
from ..jobs.member_sync import remove_link
from ..jobs.token_expiry import ADMIN_EXTEND_STATE, admin_expires_at, admin_last_extended_at
from ..models import (
    AdminViewLog,
    Assignment,
    CanvasLink,
    Course,
    CanvasBlock,
    CanvasIdentity,
    IosDevice,
    PushSubscription,
    QuarterPeriod,
    TimetableChange,
    TimetableRow,
    User,
    UserCourse,
)
from ..schemas import (
    AdminCanvasProfileOut,
    AdminCourseOut,
    AdminCoursePatch,
    AdminHealthOut,
    AdminStatusOut,
    AdminUserOut,
    AdminViewLogOut,
    CoursesIn,
    CurrentQuarterOut,
    DeviceCodeOut,
    QuarterPeriodOut,
    QuartersOut,
    QuarterYearIn,
    TimetableStatusOut,
    TimetableSyncOut,
)
from ..terms import (
    CurrentQuarter,
    course_term,
    current_quarter,
    current_quarter_from_db,
    is_in_quarter,
    is_past,
    load_periods,
    next_year_entered,
    term_label,
    today_jst,
)
from .deps import require_admin

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def _client_factory(request: Request) -> Any:
    """テストで偽の Canvas に差し替えられるようにする（canvas_link.py と同じ仕組み）。"""
    return getattr(request.app.state, "canvas_client_factory", None) or CanvasClient


class _ProfileFetchError(Exception):
    """復号・Canvasへの問い合わせの失敗。一覧表示ではその人だけスキップし、単体確認ではHTTPエラーにする。"""

    def __init__(self, status_code: int, detail: str) -> None:
        self.status_code = status_code
        self.detail = detail


async def _fetch_canvas_profile_dict(
    request: Request, link: CanvasLink, settings: Any
) -> dict[str, Any]:
    """本人のトークンを復号して users/self/profile を取るだけ。Canvas側の特別な権限は不要。"""
    try:
        token = decrypt_token(link.token_enc, settings.canvas_token_key)
    except TokenDecryptError:
        raise _ProfileFetchError(
            409, "トークンを復号できませんでした。連携し直してもらってください"
        ) from None

    try:
        async with _client_factory(request)(settings.canvas_base_url_clean, token) as client:
            return await client.fetch_profile()
    except CanvasAuthError:
        raise _ProfileFetchError(409, "Canvasのトークンが無効になっています") from None
    except CanvasError:
        raise _ProfileFetchError(
            502, "Canvasに接続できませんでした。少し待ってからやり直してください"
        ) from None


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
        push_count=(
            db.execute(select(func.count()).select_from(PushSubscription)).scalar_one()
            + db.execute(
                select(func.count())
                .select_from(IosDevice)
                .where(
                    push_target_filter(),
                )
            ).scalar_one()
        ),
        course_count=db.execute(
            select(func.count()).select_from(Course).where(Course.is_active.is_(True))
        ).scalar_one(),
        assignment_count=db.execute(
            select(func.count()).select_from(Assignment).where(Assignment.deleted_at.is_(None))
        ).scalar_one(),
        canvas_linked_count=db.execute(
            select(func.count()).select_from(CanvasLink).where(CanvasLink.status == "ok")
        ).scalar_one(),
        canvas_invalid_count=db.execute(
            select(func.count()).select_from(CanvasLink).where(CanvasLink.status == "invalid")
        ).scalar_one(),
        admin_token_expires_at=admin_expires_at(db),
        admin_token_last_extended_at=admin_last_extended_at(db),
        token_auto_extend_enabled=get_settings().token_auto_extend_enabled,
        admin_token_extend_state=state.get_value(db, ADMIN_EXTEND_STATE),
    )


@router.get("/health", response_model=AdminHealthOut)
def get_health(db: Session = Depends(get_db)) -> AdminHealthOut:
    now = datetime.now(timezone.utc)
    problems = admin_health.user_problems(db, now)
    names = db.execute(select(User.id, User.display_name).order_by(User.created_at)).all()
    return AdminHealthOut(
        attention=[
            {"user_id": uid, "display_name": name, "problems": problems[uid]}
            for uid, name in names if problems.get(uid)
        ],
        scheduled=admin_health.scheduled_rows(db),
        quiz_problems=admin_health.quiz_problem_rows(db, now),
        **admin_health.system_status(db, get_settings(), now),
    )


@router.get("/timetable", response_model=TimetableStatusOut)
def get_timetable_status(db: Session = Depends(get_db)) -> TimetableStatusOut:
    """学部時間割（Google スプレッドシート）の取り込み状況。"""
    summary: dict | None = None
    raw = state.get_value(db, ts.LAST_SUMMARY)
    if raw:
        try:
            summary = json.loads(raw)
        except ValueError:
            summary = None
    return TimetableStatusOut(
        enabled=get_settings().timetable_enabled,
        year=summary.get("year") if summary else None,
        last_ok_at=state.get_dt(db, ts.LAST_OK_AT),
        last_check_at=state.get_dt(db, ts.LAST_CHECK_AT),
        last_error=state.get_value(db, ts.LAST_ERROR),
        last_error_at=state.get_dt(db, ts.LAST_ERROR_AT),
        fail_count=state.get_int(db, ts.FAIL_COUNT),
        next_retry_at=state.get_dt(db, ts.NEXT_RETRY_AT),
        auth_invalid=state.get_value(db, ts.AUTH_INVALID) == "1",
        last_summary=summary,
        row_count=db.execute(select(func.count()).select_from(TimetableRow)).scalar_one(),
        active_row_count=db.execute(
            select(func.count()).select_from(TimetableRow).where(TimetableRow.is_active.is_(True))
        ).scalar_one(),
        pending_change_count=db.execute(
            select(func.count()).select_from(TimetableChange).where(TimetableChange.notified_at.is_(None))
        ).scalar_one(),
    )


@router.post("/timetable/sync", response_model=TimetableSyncOut)
def run_timetable_sync(request: Request, db: Session = Depends(get_db)) -> TimetableSyncOut:
    """「今すぐ取得」。取る時刻の判定とシート全体のハッシュを飛ばして、読み直して反映する。"""
    settings = get_settings()
    fetch = getattr(request.app.state, "timetable_fetch", None)
    client: SheetsClient | None = None
    if fetch is None:
        if not settings.timetable_enabled:
            raise HTTPException(status_code=409, detail="時間割の取り込みが設定されていません（.env の GOOGLE_*）")
        client = SheetsClient(
            settings.google_oauth_client_id, settings.google_oauth_client_secret, settings.google_refresh_token
        )
        fetch = lambda: client.fetch(settings.timetable_sheet_id, settings.timetable_sheet_gid)  # noqa: E731
    now = datetime.now(timezone.utc)
    try:
        outcome = ts.sync_timetable(db, fetch, now, force=True)
        if outcome.status in ("failed", "auth_invalid"):
            ts.notify_timetable_problem(db, now)
        db.commit()
    finally:
        if client is not None:
            client.close()
    return TimetableSyncOut(
        status=outcome.status,
        message=outcome.message,
        summary=json.loads(outcome.result.summary()) if outcome.result else None,
    )


def _course_out(c: Course, selected_count: int, cur: CurrentQuarter | None) -> AdminCourseOut:
    term = course_term(c)
    return AdminCourseOut(
        id=c.id,
        name=c.name,
        course_code=c.course_code,
        display_name=c.display_name,
        is_hidden=c.is_hidden,
        is_default=c.is_default,
        is_active=c.is_active,
        selected_count=selected_count,
        term_label=term_label(term),
        is_current=cur is not None and is_in_quarter(term, cur),
        is_past=cur is not None and is_past(term, cur),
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
    cur = current_quarter_from_db(db)
    return [_course_out(c, counts.get(c.id, 0), cur) for c in courses]


@router.patch("/courses/{course_id}", response_model=AdminCourseOut)
def patch_course(
    course_id: int, payload: AdminCoursePatch, db: Session = Depends(get_db)
) -> AdminCourseOut:
    """表示名・表示/非表示を変える。"""
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(status_code=404, detail="コースが見つかりません")

    for field, value in payload.model_dump(exclude_unset=True).items():
        if field == "display_name":
            # 空文字は「表示名なし」として扱う
            course.display_name = (value or "").strip() or None
        elif value is not None:
            setattr(course, field, value)
    db.flush()
    if payload.is_hidden is False:
        # 隠していた間に受講していた人は、まだ入っていないので入れる
        auto_select_for_all(db, current_quarter_from_db(db), only=[course_id])
    db.commit()

    selected = db.execute(
        select(func.count()).select_from(UserCourse).where(UserCourse.course_id == course_id)
    ).scalar_one()
    return _course_out(course, selected, current_quarter_from_db(db))


@router.get("/users", response_model=list[AdminUserOut])
def list_users(db: Session = Depends(get_db)) -> list[AdminUserOut]:
    push_counts = dict(
        db.execute(
            select(PushSubscription.user_id, func.count()).group_by(PushSubscription.user_id)
        ).all()
    )
    last_push = dict(
        db.execute(
            select(PushSubscription.user_id, func.max(PushSubscription.last_success_at)).group_by(
                PushSubscription.user_id
            )
        ).all()
    )
    for uid, cnt, mx in db.execute(
        select(IosDevice.user_id, func.count(), func.max(IosDevice.last_push_at))
        .where(
            push_target_filter(),
        )
        .group_by(IosDevice.user_id)
    ).all():
        push_counts[uid] = push_counts.get(uid, 0) + cnt
        prev = last_push.get(uid)
        if mx is not None and (prev is None or mx > prev):
            last_push[uid] = mx
    course_ids: dict[int, list[int]] = {}
    for user_id, course_id in db.execute(
        select(UserCourse.user_id, UserCourse.course_id)
    ).all():
        course_ids.setdefault(user_id, []).append(course_id)

    links = {
        row.user_id: row
        for row in db.execute(select(CanvasLink)).scalars()
    }

    settings = get_settings()
    devices = admin_health.devices_by_user(db)
    problems = admin_health.user_problems(db, datetime.now(timezone.utc))
    users = db.execute(select(User).order_by(User.created_at)).scalars()
    return [
        AdminUserOut(
            id=u.id,
            display_name=u.display_name,
            is_admin=u.is_admin,
            textbook_allowed=u.can_view_textbooks,
            created_at=u.created_at,
            last_seen_at=u.last_seen_at,
            push_count=push_counts.get(u.id, 0),
            last_push_at=last_push.get(u.id),
            course_ids=sorted(course_ids.get(u.id, [])),
            canvas_linked=u.id in links,
            canvas_status=links[u.id].status if u.id in links else None,
            canvas_expires_at=links[u.id].expires_at if u.id in links else None,
            canvas_auto_extend=links[u.id].auto_extend if u.id in links else True,
            canvas_last_extended_at=links[u.id].last_extended_at if u.id in links else None,
            canvas_extend_state=links[u.id].extend_state if u.id in links else None,
            quiz_auto_submit=u.quiz_auto_submit,
            quiz_auto_available=settings.quiz_auto_available_for(u.is_admin),
            devices=devices.get(u.id, []),
            sync_last_at=links[u.id].last_sync_at if u.id in links else None,
            sync_fail_count=links[u.id].fail_count if u.id in links else 0,
            sync_error=links[u.id].last_error if u.id in links else None,
            problems=problems.get(u.id, []),
        )
        for u in users
    ]


def _record_view(db: Session, admin: User, target_user_id: int, kind: str) -> None:
    """運用者がメンバー本人の情報に触れたことを残す（中身は残さない）。commit は呼び出し側で行う。"""
    db.add(AdminViewLog(admin_id=admin.id, target_user_id=target_user_id, kind=kind))


@router.get("/users/{user_id}/canvas-profile", response_model=AdminCanvasProfileOut)
async def get_member_canvas_profile(
    user_id: int, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)
) -> AdminCanvasProfileOut:
    """運用者が、Canvas連携しているメンバー本人の学籍番号・ログインID・メールを確認する。

    本人のトークンで users/self/profile を取るだけなので Canvas 側の特別な権限は不要。
    DB には保存せず、確認するたびに Canvas に取りに行く。
    """
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="メンバーが見つかりません")
    link = db.get(CanvasLink, user_id)
    if link is None:
        raise HTTPException(status_code=404, detail="このメンバーはCanvas連携していません")

    settings = get_settings()
    try:
        profile = await _fetch_canvas_profile_dict(request, link, settings)
    except _ProfileFetchError as e:
        raise HTTPException(status_code=e.status_code, detail=e.detail) from None

    _record_view(db, admin, user.id, "canvas_profile")
    db.commit()
    return AdminCanvasProfileOut(
        user_id=user.id,
        display_name=user.display_name,
        canvas_name=profile.get("name"),
        student_id=profile.get("sis_user_id"),
        login_id=profile.get("login_id"),
        email=profile.get("primary_email"),
    )


@router.get("/canvas-profiles", response_model=list[AdminCanvasProfileOut])
async def list_canvas_profiles(
    request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)
) -> list[AdminCanvasProfileOut]:
    """運用者が、Canvas連携している全メンバーの学籍番号・ログインID・メールを一覧で確認する。

    Canvasへのリクエストは1人ずつ順番に行う（CLAUDE.md「守るルール」）。DBには保存しない。
    """
    settings = get_settings()
    links = db.execute(select(CanvasLink).order_by(CanvasLink.user_id)).scalars().all()

    out: list[AdminCanvasProfileOut] = []
    for link in links:
        user = db.get(User, link.user_id)
        if user is None:
            continue
        try:
            profile = await _fetch_canvas_profile_dict(request, link, settings)
        except _ProfileFetchError as e:
            out.append(
                AdminCanvasProfileOut(user_id=user.id, display_name=user.display_name, error=e.detail)
            )
            continue
        out.append(
            AdminCanvasProfileOut(
                user_id=user.id,
                display_name=user.display_name,
                canvas_name=profile.get("name"),
                student_id=profile.get("sis_user_id"),
                login_id=profile.get("login_id"),
                email=profile.get("primary_email"),
            )
        )
        _record_view(db, admin, user.id, "canvas_profile")
    db.commit()
    return out


@router.get("/view-logs", response_model=list[AdminViewLogOut])
def list_view_logs(db: Session = Depends(get_db)) -> list[AdminViewLogOut]:
    """運用者がメンバー本人の情報を見た記録。新しい順に50件。"""
    rows = db.execute(
        select(AdminViewLog, User.display_name)
        .outerjoin(User, User.id == AdminViewLog.target_user_id)
        .order_by(AdminViewLog.id.desc())
        .limit(50)
    ).all()
    return [
        AdminViewLogOut(id=r.id, target_name=name or "登録を消した人", kind=r.kind, created_at=r.created_at)
        for r, name in rows
    ]


@router.put("/users/{user_id}/textbooks")
def set_textbook_access(
    user_id: int, allowed: bool = Body(embed=True, strict=True), db: Session = Depends(get_db)
) -> bool:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="利用者が見つかりません")
    if not user.is_admin:
        user.textbook_allowed = allowed
        db.commit()
    return user.can_view_textbooks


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


@router.post("/users/{user_id}/device-code", response_model=DeviceCodeOut)
def create_member_device_code(
    user_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)
) -> DeviceCodeOut:
    """ログインが外れたメンバーのために、運用者がワンタイムコードを発行する（有効24時間）。

    端末追加のコードはログイン済みの端末でしか発行できないので、機種変更や Cookie が消えた時は
    これがないと登録し直し（別アカウント）になる。コードは登録画面の「端末を追加する」に入れる。
    """
    from .auth import ADMIN_DEVICE_CODE_TTL, issue_device_code

    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="メンバーが見つかりません")
    issued = issue_device_code(db, user.id, ADMIN_DEVICE_CODE_TTL)
    _record_view(db, admin, user.id, "login_code")
    db.commit()
    logger.info("運用者がログイン用コードを発行した: admin_id=%s 対象user_id=%s", admin.id, user.id)
    return issued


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
    # 削除の前に本人が連携を解除・付け替えしていても、使ったことのあるIDは全部止める
    canvas_ids = set(db.scalars(
        select(CanvasIdentity.canvas_user_id).where(CanvasIdentity.user_id == user.id)
    ))
    link = db.get(CanvasLink, user.id)
    if link:
        canvas_ids.add(link.canvas_user_id)
    for canvas_id in canvas_ids:
        db.merge(CanvasBlock(canvas_user_id=canvas_id))
    remove_link(db, user.id)
    scheduled.purge_user(db, get_settings(), user.id)  # 予約提出のPDFも消す
    db.delete(user)
    db.commit()
    # 誰が誰を消したか。「ログインが外れた」と言われた時に、削除が原因かを切り分けられるように
    logger.info("運用者が登録を削除した: admin_id=%s 削除したuser_id=%s（%s）", admin.id, user_id, user.display_name)


@router.get("/canvas-blocks")
def list_blocks(db: Session = Depends(get_db)) -> list[int]:
    return list(db.scalars(select(CanvasBlock.canvas_user_id)))


@router.delete("/canvas-blocks/{canvas_user_id}", status_code=204)
def unblock(canvas_user_id: int, db: Session = Depends(get_db)) -> None:
    block = db.get(CanvasBlock, canvas_user_id)
    if block:
        db.delete(block)
        db.commit()


def _quarters_out(db: Session) -> QuartersOut:
    periods = load_periods(db)
    cur = current_quarter(periods, today_jst())
    return QuartersOut(
        periods=[
            QuarterPeriodOut(
                year=p.year, quarter=p.quarter, start_date=p.start, end_date=p.end
            )
            for p in sorted(periods, key=lambda p: (p.year, p.quarter))
        ],
        current=None
        if cur is None
        else CurrentQuarterOut(
            year=cur.year,
            quarter=cur.quarter,
            start_date=cur.start,
            end_date=cur.end,
            estimated=cur.estimated,
        ),
        next_year_entered=next_year_entered(periods, cur),
    )


@router.get("/quarters", response_model=QuartersOut)
def get_quarters(db: Session = Depends(get_db)) -> QuartersOut:
    """入力済みのQの期間と、今のQ。"""
    return _quarters_out(db)


@router.put("/quarters", response_model=QuartersOut)
def put_quarters(payload: QuarterYearIn, db: Session = Depends(get_db)) -> QuartersOut:
    """1年度分の4つのQの期間をまとめて入れ替える。

    1Q〜4Qが1つずつあり、各Qの開始 <= 終了で、前のQが終わってから次のQが始まること。
    """
    by_q = {p.quarter: p for p in payload.periods}
    if sorted(by_q) != [1, 2, 3, 4]:
        raise HTTPException(status_code=400, detail="1Q〜4Qを1つずつ入力してください")
    prev_end = None
    for q in (1, 2, 3, 4):
        p = by_q[q]
        if p.start_date > p.end_date:
            raise HTTPException(status_code=400, detail=f"{q}Qの開始日が終了日より後になっています")
        if prev_end is not None and p.start_date <= prev_end:
            raise HTTPException(status_code=400, detail=f"{q}Qが前のQと重なっています")
        prev_end = p.end_date
    if by_q[1].start_date.year != payload.year:
        raise HTTPException(status_code=400, detail="1Qの開始日がその年度になっていません")

    for row in db.execute(
        select(QuarterPeriod).where(QuarterPeriod.year == payload.year)
    ).scalars():
        db.delete(row)
    db.flush()
    for q in (1, 2, 3, 4):
        p = by_q[q]
        db.add(
            QuarterPeriod(
                year=payload.year, quarter=q, start_date=p.start_date, end_date=p.end_date
            )
        )
    db.commit()
    # Q が変わった場合の自動チェックは、次の取得で run_auto_selection が行う
    return _quarters_out(db)
