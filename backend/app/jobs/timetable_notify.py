"""時間割の変更（教室・曜日時限）の通知。DB だけを見る（Google にも Canvas にも問い合わせない）。

- 通知するのは教室（rooms）と曜日時限（slot）の変更だけ。教員・期間・科目の追加や削除は画面に出すだけ
- 通知先は、その科目（Canvas の course_code の末尾 = 講義コード）を選んでいる人だけ
- 1 回の判定で、同じ人への通知は 1 通にまとめる
- 深夜の時間帯の人には送らず、明けてから送る（その変更は未通知のまま残す）
- 3 日たっても送れなかった変更は、古い情報なので通知せずに閉じる
"""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Course, TimetableChange, User, UserCourse
from ..push import TAG_TIMETABLE, send_to_user
from ..timetable import course_code_from_canvas
from .notify import in_quiet_hours

logger = logging.getLogger(__name__)

NOTIFY_FIELDS = ("rooms", "slot")
STALE_AFTER = timedelta(days=3)
MAX_LINES = 5
FIELD_LABEL = {"rooms": "教室", "slot": "曜日・時限"}


@dataclass
class TimetableNotifyResult:
    sent_users: int = 0
    deferred_users: int = 0
    closed_changes: int = 0

    def summary(self) -> str:
        return f"送信={self.sent_users}人 保留={self.deferred_users}人 閉じた変更={self.closed_changes}件"


def _line(course_name: str, field: str, old: str | None, new: str | None) -> str:
    return f"{course_name}の{FIELD_LABEL[field]}：{old or '未定'} → {new or '未定'}"


def compose(lines: list[str], fields: set[str]) -> tuple[str, str]:
    """通知の題と本文。行が多いときは先頭から MAX_LINES 行だけ出して「ほか N 件」と足す。"""
    title = "教室が変わりました" if fields == {"rooms"} else "時間割が変わりました"
    shown = lines[:MAX_LINES]
    if len(lines) > MAX_LINES:
        shown.append(f"ほか{len(lines) - MAX_LINES}件")
    return title, "\n".join(shown)


def notify_timetable_changes(
    db: Session,
    now: datetime,
    sender: Callable[..., tuple[int, int]] | None = None,
) -> TimetableNotifyResult:
    result = TimetableNotifyResult()
    pending = list(
        db.execute(
            select(TimetableChange)
            .where(TimetableChange.notified_at.is_(None))
            .order_by(TimetableChange.id)
        ).scalars()
    )
    if not pending:
        return result

    notifiable: list[TimetableChange] = []
    for ch in pending:
        if ch.field not in NOTIFY_FIELDS or now - ch.detected_at > STALE_AFTER or ch.old_value == ch.new_value:
            ch.notified_at = now  # 通知しない種類・古い変更は閉じる
            result.closed_changes += 1
        else:
            notifiable.append(ch)
    if not notifiable:
        db.flush()
        return result

    send = sender or (lambda db_, user_id, **kw: send_to_user(db_, user_id, tag=TAG_TIMETABLE, **kw))

    # 講義コード → その科目を選んでいる (人, コース)
    codes = {ch.code for ch in notifiable}
    by_code: dict[str, list[tuple[int, Course]]] = defaultdict(list)
    rows = db.execute(
        select(UserCourse.user_id, Course)
        .join(Course, Course.id == UserCourse.course_id)
        .where(Course.is_active.is_(True), Course.course_code.is_not(None))
    ).all()
    for user_id, course in rows:
        code = course_code_from_canvas(course.course_code)
        if code in codes:
            by_code[code].append((user_id, course))

    changes_by_user: dict[int, list[tuple[TimetableChange, Course]]] = defaultdict(list)
    for ch in notifiable:
        for user_id, course in by_code.get(ch.code, []):
            changes_by_user[user_id].append((ch, course))

    deferred_changes: set[int] = set()
    for user_id, items in changes_by_user.items():
        user = db.get(User, user_id)
        if user is None:
            continue
        if in_quiet_hours(now, user.quiet_start, user.quiet_end):
            deferred_changes.update(ch.id for ch, _c in items)
            result.deferred_users += 1
            continue
        lines: list[str] = []
        fields: set[str] = set()
        seen: set[tuple[Any, ...]] = set()
        for ch, course in items:
            name = course.display_name or course.name
            key = (course.id, ch.field, ch.old_value, ch.new_value)
            if key in seen:  # 連番ごとに同じ変更が並ぶので、同じ行は 1 つにする
                continue
            seen.add(key)
            fields.add(ch.field)
            lines.append(_line(name, ch.field, ch.old_value, ch.new_value))
        title, body = compose(lines, fields)
        sent, _removed = send(db, user_id, title=title, body=body, url="/")
        result.sent_users += 1 if sent else 0

    for ch in notifiable:
        if ch.id not in deferred_changes:
            ch.notified_at = now
            result.closed_changes += 1
    db.flush()
    return result
