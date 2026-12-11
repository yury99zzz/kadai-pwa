"""ポータルの休講・補講・教室変更の通知。DB だけを見る（ポータルには問い合わせない）。

- 通知先は、その科目（講義コード）を選んでいる人だけ。年度が分かれば年度も合わせる
- 1 回の判定で、同じ人への通知は 1 通にまとめる
- 対象の日が過ぎたもの・見つけてから 3 日たったものは通知せずに閉じる
- 深夜の時間帯の人には送らず、明けてから送る（未通知のまま残す。1 分ごとの通知判定でも見る）
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Course, PortalClassNotice, User, UserCourse
from ..portal.parse import KIND_CANCEL, KIND_CHANGE, KIND_MAKEUP
from ..portal_overlay import describe, today_jst, withdrawn
from ..push import TAG_ADMIN, TAG_TIMETABLE, send_to_user
from ..terms import course_term
from ..timetable import course_code_from_canvas
from . import state
from .notify import in_quiet_hours
from .portal_sync import AUTH_INVALID, FAIL_COUNT, LAST_ERROR, WARNED_AT

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(days=3)
MAX_LINES = 5
TITLES = {KIND_CANCEL: "休講のお知らせ", KIND_MAKEUP: "補講のお知らせ", KIND_CHANGE: "教室・時間割の変更"}


@dataclass
class PortalNotifyResult:
    sent_users: int = 0
    deferred_users: int = 0
    closed: int = 0


def compose(lines: list[str], kinds: set[str]) -> tuple[str, str]:
    title = TITLES[next(iter(kinds))] if len(kinds) == 1 else "休講・補講・教室変更"
    shown = lines[:MAX_LINES]
    if len(lines) > MAX_LINES:
        shown.append(f"ほか{len(lines) - MAX_LINES}件")
    return title, "\n".join(shown)


def notify_portal_notices(
    db: Session, now: datetime, sender: Callable[..., tuple[int, int]] | None = None
) -> PortalNotifyResult:
    result = PortalNotifyResult()
    pending = list(
        db.execute(
            select(PortalClassNotice).where(PortalClassNotice.notified_at.is_(None)).order_by(PortalClassNotice.id)
        ).scalars()
    )
    if not pending:
        return result
    today = today_jst(now)
    notifiable: list[PortalClassNotice] = []
    for n in pending:
        stale = now - n.first_seen_at > STALE_AFTER
        if not n.detail_ok:
            if stale:
                n.notified_at = now
                result.closed += 1
            continue  # 詳細がまだ（次の取り込みで取る）
        if stale or n.code is None or n.date_to is None or n.date_to < today or n.gone_at is not None or withdrawn(n):
            n.notified_at = now
            result.closed += 1
        else:
            notifiable.append(n)
    if not notifiable:
        db.flush()
        return result

    send = sender or (lambda db_, user_id, **kw: send_to_user(db_, user_id, tag=TAG_TIMETABLE, **kw))
    codes = {n.code for n in notifiable}
    by_code: dict[str, list[tuple[int, Course]]] = defaultdict(list)
    for user_id, course in db.execute(
        select(UserCourse.user_id, Course)
        .join(Course, Course.id == UserCourse.course_id)
        .where(Course.is_active.is_(True), Course.course_code.is_not(None))
    ).all():
        code = course_code_from_canvas(course.course_code)
        if code in codes:
            by_code[code].append((user_id, course))

    per_user: dict[int, list[tuple[PortalClassNotice, Course]]] = defaultdict(list)
    for n in notifiable:
        for user_id, course in by_code.get(n.code or "", []):
            year = course_term(course).year
            if year is not None and n.year is not None and year != n.year:
                continue
            per_user[user_id].append((n, course))

    deferred: set[int] = set()
    for user_id, items in per_user.items():
        user = db.get(User, user_id)
        if user is None:
            continue
        if in_quiet_hours(now, user.quiet_start, user.quiet_end):
            deferred.update(n.id for n, _c in items)
            result.deferred_users += 1
            continue
        lines: list[str] = []
        kinds: set[str] = set()
        for n, course in items:
            line = describe(n, course.display_name or course.name)
            if line not in lines:
                lines.append(line)
                kinds.add(n.kind)
        title, body = compose(lines, kinds)
        sent, _removed = send(db, user_id, title=title, body=body, url="/calendar")
        result.sent_users += 1 if sent else 0

    for n in notifiable:
        if n.id not in deferred:
            n.notified_at = now
            result.closed += 1
    db.flush()
    return result


WARN_INTERVAL = timedelta(hours=24)


def warn_portal_problem(db: Session, now: datetime, sender: Callable[..., tuple[int, int]] | None = None) -> int:
    """ログインできない・2 回続けて失敗した時、運用者に 1 日 1 回だけ知らせる（送った人数）。"""
    auth_invalid = state.get_value(db, AUTH_INVALID) == "1"
    fails = state.get_int(db, FAIL_COUNT)
    if not auth_invalid and fails < 2:
        return 0
    last = state.get_dt(db, WARNED_AT)
    if last is not None and now - last < WARN_INTERVAL:
        return 0
    title = "ポータルの取り込みが止まっています"
    body = (
        "ポータルにログインできません。.env の PORTAL_USER_ID・PORTAL_PASSWORD を確かめて、管理画面から再開してください。"
        if auth_invalid
        else f"ポータルを読めませんでした（{(state.get_value(db, LAST_ERROR) or '')[:80]}）。次の時刻にまた試します。"
    )
    send = sender or (lambda db_, user_id, **kw: send_to_user(db_, user_id, tag=TAG_ADMIN, **kw))
    count = 0
    for admin in db.execute(select(User).where(User.is_admin.is_(True))).scalars():
        sent, _ = send(db, admin.id, title=title, body=body, url="/admin")
        count += 1 if sent else 0
    state.set_dt(db, WARNED_AT, now)
    return count
