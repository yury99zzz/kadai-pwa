"""カレンダーの予定に選ばれた人への通知（spec「カレンダー」第2段階）。DB だけを見る。

- 1 回の判定で、同じ人への通知は 1 通にまとめる
- 「予定に入れられた時のお知らせ」を切っている人・予定の日が過ぎたもの・選ばれてから 3 日たったものは送らずに閉じる
- 深夜の時間帯の人には送らず、明けてから送る（1 分ごとの通知判定で見る）
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import CalendarEvent, CalendarEventMember, User
from ..portal_overlay import WEEKDAY_CHARS, today_jst
from ..push import TAG_CALENDAR, send_to_user
from .notify import in_quiet_hours

STALE_AFTER = timedelta(days=3)
MAX_LINES = 5


@dataclass
class CalendarNotifyResult:
    sent_users: int = 0
    deferred_users: int = 0
    closed: int = 0


def when_text(e: CalendarEvent) -> str:
    s = f"{e.day.month}/{e.day.day}({WEEKDAY_CHARS[e.day.weekday()]})"
    if e.start_time:
        h, mi = e.start_time.split(":")
        s += f" {int(h)}:{mi}"
    return s


def notify_calendar_invites(
    db: Session, now: datetime, sender: Callable[..., tuple[int, int]] | None = None
) -> CalendarNotifyResult:
    result = CalendarNotifyResult()
    rows = db.execute(
        select(CalendarEventMember, CalendarEvent)
        .join(CalendarEvent, CalendarEvent.id == CalendarEventMember.event_id)
        .where(CalendarEventMember.notified_at.is_(None))
        .order_by(CalendarEvent.day, CalendarEvent.id)
    ).all()
    if not rows:
        return result
    today = today_jst(now)
    send = sender or (lambda db_, user_id, **kw: send_to_user(db_, user_id, tag=TAG_CALENDAR, **kw))
    per_user: dict[int, list[tuple[CalendarEventMember, CalendarEvent]]] = defaultdict(list)
    for m, e in rows:
        if now - m.created_at > STALE_AFTER or e.day < today:
            m.notified_at = now
            result.closed += 1
        else:
            per_user[m.user_id].append((m, e))

    names: dict[int, str] = {}
    for user_id, items in per_user.items():
        user = db.get(User, user_id)
        if user is None:
            continue
        if not user.notify_calendar:
            for m, _e in items:
                m.notified_at = now
                result.closed += 1
            continue
        if in_quiet_hours(now, user.quiet_start, user.quiet_end):
            result.deferred_users += 1
            continue
        lines: list[str] = []
        for _m, e in items:
            if e.creator_id not in names:
                creator = db.get(User, e.creator_id)
                names[e.creator_id] = creator.display_name if creator else ""
            lines.append(f"{names[e.creator_id]}さん：{e.title}（{when_text(e)}）")
        shown = lines[:MAX_LINES]
        if len(lines) > MAX_LINES:
            shown.append(f"ほか{len(lines) - MAX_LINES}件")
        first = items[0][1].day.isoformat()
        sent, _removed = send(db, user_id, title="予定に入れられました", body="\n".join(shown), url=f"/calendar?view=month&d={first}")
        result.sent_users += 1 if sent else 0
        for m, _e in items:
            m.notified_at = now
            result.closed += 1
    db.flush()
    return result
