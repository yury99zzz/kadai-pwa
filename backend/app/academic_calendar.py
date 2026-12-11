"""大学の授業日程（学年暦）から、日ごとの授業の有無と、授業の回（第何回）を出す。

決め方（日本時間の日付）：
1. どのQの期間（quarter_periods）にも入らない日、土日は、授業期間外（off）
2. 「授業あり」の登録がある日は、祝日でも授業あり。別の曜日の授業をする日（振替）はその曜日として数える
3. 「授業なし」の登録がある日は、授業なし（冬休みなど）
4. 祝日（振替休日・国民の休日を含む）は、授業なし
5. それ以外は授業あり

授業の回：Qの授業は、Qの中でその曜日の授業日が n 回目なら、第(2n-1)・(2n)回。
前学期・後学期の授業は、学期（2つのQ）の中でその曜日の授業日が n 回目なら第 n 回。
（大学の授業日程の ①・② の付け方と同じ）
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache

import holidays

from .terms import Period

WEEKDAY_NAMES = ("月", "火", "水", "木", "金", "土", "日")

STATUS_CLASS = "class"
STATUS_NO_CLASS = "no_class"
STATUS_OFF = "off"


@dataclass(frozen=True)
class Entry:
    start: date
    end: date
    kind: str  # no_class / class / event
    title: str
    as_weekday: int | None = None

    def covers(self, d: date) -> bool:
        return self.start <= d <= self.end


@dataclass
class DayInfo:
    day: date
    holiday: str | None
    status: str
    # 授業がある日に、どの曜日の授業をするか（0=月）。授業がない日は None
    class_weekday: int | None
    year: int | None = None
    quarter: int | None = None
    label: str | None = None
    events: list[str] = field(default_factory=list)


@lru_cache(maxsize=16)
def _holidays_for(year: int) -> dict[date, str]:
    return dict(holidays.JP(years=year, language="ja").items())


def holiday_name(d: date) -> str | None:
    return _holidays_for(d.year).get(d)


def _period_of(periods: list[Period], d: date) -> Period | None:
    for p in periods:
        if p.start <= d <= p.end:
            return p
    return None


def day_info(d: date, periods: list[Period], entries: list[Entry]) -> DayInfo:
    hol = holiday_name(d)
    events = [e.title for e in entries if e.kind == "event" and e.covers(d)]
    period = _period_of(periods, d)
    info = DayInfo(day=d, holiday=hol, status=STATUS_OFF, class_weekday=None, events=events)
    if period is None:
        return info
    info.year, info.quarter = period.year, period.quarter
    if d.weekday() >= 5:
        return info

    on = next((e for e in entries if e.kind == "class" and e.covers(d)), None)
    off = next((e for e in entries if e.kind == "no_class" and e.covers(d)), None)
    if on is not None:
        info.status = STATUS_CLASS
        info.class_weekday = on.as_weekday if on.as_weekday is not None else d.weekday()
        name = on.title or hol
        info.label = f"{name}・授業あり" if name else "授業あり"
        if on.as_weekday is not None and on.as_weekday != d.weekday():
            info.label += f"（{WEEKDAY_NAMES[on.as_weekday]}曜日の授業）"
    elif off is not None:
        info.status = STATUS_NO_CLASS
        info.label = off.title
    elif hol is not None:
        info.status = STATUS_NO_CLASS
        info.label = hol
    else:
        info.status = STATUS_CLASS
        info.class_weekday = d.weekday()
    return info


def days_between(start: date, end: date, periods: list[Period], entries: list[Entry]) -> list[DayInfo]:
    out: list[DayInfo] = []
    d = start
    while d <= end:
        out.append(day_info(d, periods, entries))
        d += timedelta(days=1)
    return out


class LessonCounter:
    """授業日ごとに「その曜日の何回目の授業日か」を、Q単位と学期単位で数える。"""

    def __init__(self, periods: list[Period], entries: list[Entry]) -> None:
        self._periods = sorted(periods, key=lambda p: p.start)
        self._entries = entries
        self._cache: dict[tuple[int, int], dict[date, tuple[int, int]]] = {}

    def _half_counts(self, year: int, quarter: int) -> dict[date, tuple[int, int]]:
        """その学期（Q1+Q2 か Q3+Q4）の授業日ごとに (Qの中での回, 学期の中での回)。"""
        first = 1 if quarter in (1, 2) else 3
        key = (year, first)
        if key in self._cache:
            return self._cache[key]
        counts: dict[date, tuple[int, int]] = {}
        in_half: dict[int, int] = {}
        for q in (first, first + 1):
            p = next((x for x in self._periods if x.year == year and x.quarter == q), None)
            if p is None:
                continue
            in_q: dict[int, int] = {}
            for info in days_between(p.start, p.end, self._periods, self._entries):
                w = info.class_weekday
                if info.status != STATUS_CLASS or w is None:
                    continue
                in_q[w] = in_q.get(w, 0) + 1
                in_half[w] = in_half.get(w, 0) + 1
                counts[info.day] = (in_q[w], in_half[w])
        self._cache[key] = counts
        return counts

    def quarter_lessons(self, info: DayInfo) -> tuple[int, int] | None:
        """Qの授業の、その日の回 (2n-1, 2n)。授業がない日は None。"""
        if info.status != STATUS_CLASS or info.year is None or info.quarter is None:
            return None
        n = self._half_counts(info.year, info.quarter).get(info.day)
        return None if n is None else (2 * n[0] - 1, 2 * n[0])

    def half_lesson(self, info: DayInfo) -> int | None:
        """前学期・後学期の授業の、その日の回。授業がない日は None。"""
        if info.status != STATUS_CLASS or info.year is None or info.quarter is None:
            return None
        n = self._half_counts(info.year, info.quarter).get(info.day)
        return None if n is None else n[1]


def circled(n: int) -> str:
    """1〜20 を ①〜⑳ に。それより大きい数はそのまま。"""
    return chr(0x2460 + n - 1) if 1 <= n <= 20 else str(n)
