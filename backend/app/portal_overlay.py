"""ポータルの休講・補講・教室変更を、時間割とカレンダーの授業に重ねる。DB だけを見る。

授業との結び付けは講義コード（掲示の詳細のシラバスのリンクの kougicd = Canvas の course_code の末尾）。
年度が分かる時は年度も合わせる。対象の日より前に一覧から消えた掲示は、取り消しとみなして使わない。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .jobs.portal_sync import JST, notice_dates
from .models import PortalClassNotice
from .portal.parse import KIND_CANCEL, KIND_CHANGE, KIND_MAKEUP

WEEKDAY_CHARS = "月火水木金土日"


def withdrawn(n: PortalClassNotice) -> bool:
    if n.gone_at is None or n.date_from is None:
        return False
    return n.gone_at.astimezone(JST).date() < n.date_from


def load_notices(db: Session, codes: set[str], start: date, end: date) -> dict[str, list[PortalClassNotice]]:
    """講義コード → その期間にかかる掲示（掲示日の古い順。後の掲示が前の掲示を上書きする）。"""
    if not codes:
        return {}
    rows = db.execute(
        select(PortalClassNotice)
        .where(
            PortalClassNotice.code.in_(codes),
            PortalClassNotice.detail_ok.is_(True),
            PortalClassNotice.date_from <= end,
            PortalClassNotice.date_to >= start,
        )
        .order_by(PortalClassNotice.posted_at, PortalClassNotice.id)
    ).scalars()
    out: dict[str, list[PortalClassNotice]] = defaultdict(list)
    for n in rows:
        if not withdrawn(n):
            out[n.code or ""].append(n)
    return out


def applies_on(n: PortalClassNotice, d: date) -> bool:
    if n.date_from is None or n.date_to is None:
        return False
    if n.is_range:
        return n.date_from <= d <= n.date_to
    return d in notice_dates(n)


def matches_slot(n: PortalClassNotice, weekday: str | None, period: int | None, year: int | None = None) -> bool:
    if year is not None and n.year is not None and year != n.year:
        return False
    if n.weekday and weekday and n.weekday != weekday:
        return False
    if n.period_no and period and n.period_no != period:
        return False
    return True


def md(d: date) -> str:
    return f"{d.month}/{d.day}({WEEKDAY_CHARS[d.weekday()]})"


def when_text(n: PortalClassNotice) -> str:
    """「12/15(火)〜1/19(火)」「12/14(月)」。"""
    if n.date_from is None:
        return ""
    if n.is_range and n.date_to and n.date_to != n.date_from:
        return f"{md(n.date_from)}〜{md(n.date_to)}"
    return "・".join(md(d) for d in notice_dates(n)) or md(n.date_from)


def describe(n: PortalClassNotice, course_name: str | None = None) -> str:
    """1 行の説明（通知と一覧に使う）。"""
    name = course_name or n.course_name
    slot = f" {n.slot_text}限" if n.weekday and n.period_no else ""
    if n.kind == KIND_CANCEL:
        return f"休講：{name} {when_text(n)}{slot}"
    if n.kind == KIND_MAKEUP:
        p = f" {n.new_period}限" if n.new_period else ""
        room = f" {n.new_rooms}" if n.new_rooms else ""
        return f"補講：{name} {when_text(n)}{p}{room}"
    if n.new_rooms:
        return f"教室変更：{name} {when_text(n)}{slot} → {n.new_rooms}"
    if n.new_slot_text:
        return f"時間割変更：{name} {when_text(n)}{slot} → {n.new_slot_text}"
    return f"時間割変更：{name} {when_text(n)}{slot}"


@dataclass
class DayOverride:
    """ある日のある授業に重ねる結果。"""

    cancelled: bool = False
    rooms: str | None = None
    note: str | None = None


def override_for(
    notices: list[PortalClassNotice], d: date, weekday: str | None, period: int | None, year: int | None
) -> DayOverride:
    out = DayOverride()
    notes: list[str] = []
    for n in notices:
        if n.kind == KIND_MAKEUP or not applies_on(n, d) or not matches_slot(n, weekday, period, year):
            continue
        if n.kind == KIND_CANCEL:
            out.cancelled = True
            notes.append("休講" + (f"（{n.reason}）" if n.reason else ""))
        elif n.kind == KIND_CHANGE:
            if n.new_rooms:
                out.rooms = n.new_rooms
                notes.append("教室変更")
            if n.new_slot_text:
                notes.append(f"時間割変更：{n.new_slot_text}")
    out.note = "・".join(dict.fromkeys(notes)) or None
    return out


def makeups_on(notices: list[PortalClassNotice], d: date, year: int | None) -> list[PortalClassNotice]:
    return [
        n
        for n in notices
        if n.kind == KIND_MAKEUP and applies_on(n, d) and (year is None or n.year is None or n.year == year)
    ]


def next_weekday(today: date, weekday_index: int) -> date:
    """today 以降で最初のその曜日（0=月）。"""
    from datetime import timedelta

    return today + timedelta(days=(weekday_index - today.weekday()) % 7)


def upcoming_for_cell(
    notices: list[PortalClassNotice],
    today: date,
    weekday_index: int,
    period: int,
    year: int | None,
) -> tuple[str | None, list[str]]:
    """時間割（Qの表）の 1 コマに出す教室（次の授業の日に変わっていれば）と注記。"""
    wchar = WEEKDAY_CHARS[weekday_index]
    nxt = next_weekday(today, weekday_index)
    rooms: str | None = None
    notes: list[str] = []
    for n in notices:
        if n.date_to is None or n.date_to < today or not matches_slot(n, wchar, period, year):
            continue
        if n.kind == KIND_CHANGE and n.new_rooms:
            if applies_on(n, nxt):
                rooms = n.new_rooms
                notes.append(f"教室変更 {when_text(n)}")
            else:
                notes.append(f"{when_text(n)}は{n.new_rooms}")
        elif n.kind == KIND_CHANGE and n.new_slot_text:
            notes.append(f"{when_text(n)}は{n.new_slot_text}")
        elif n.kind == KIND_CANCEL:
            notes.append(f"{when_text(n)} 休講")
        elif n.kind == KIND_MAKEUP:
            p = f"{n.new_period}限" if n.new_period else ""
            notes.append(f"補講 {when_text(n)} {p}".strip())
    return rooms, list(dict.fromkeys(notes))[:3]


def is_certain(rooms: str) -> bool:
    return " または " not in rooms and rooms not in ("", "教室なし")


def today_jst(now: datetime) -> date:
    return now.astimezone(JST).date()
