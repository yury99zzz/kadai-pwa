"""大学の授業日程（学年暦）：日ごとの授業の有無と、授業の回。

期待値は日本大学生産工学部「令和８年度 授業日程（学部）」の PDF の表と同じ。
初期値（マイグレーション 0021）から読むので、入れたデータの確認も兼ねる。
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.academic_calendar import (
    STATUS_CLASS,
    STATUS_NO_CLASS,
    STATUS_OFF,
    Entry,
    LessonCounter,
    day_info,
)
from app.models import AcademicDay
from app.terms import Period

PERIODS = [
    Period(2026, 1, date(2026, 4, 13), date(2026, 6, 3)),
    Period(2026, 2, date(2026, 6, 8), date(2026, 7, 24)),
    Period(2026, 3, date(2026, 9, 24), date(2026, 11, 11)),
    Period(2026, 4, date(2026, 11, 20), date(2027, 1, 25)),
]


@pytest.fixture
def entries(db: Session) -> list[Entry]:
    rows = db.execute(select(AcademicDay)).scalars()
    return [Entry(r.start_date, r.end_date, r.kind, r.title, r.as_weekday) for r in rows]


@pytest.mark.parametrize(
    ("d", "status", "label"),
    [
        (date(2026, 4, 13), STATUS_CLASS, None),
        (date(2026, 4, 29), STATUS_CLASS, "昭和の日・授業あり"),
        (date(2026, 5, 4), STATUS_NO_CLASS, "みどりの日"),
        (date(2026, 5, 6), STATUS_NO_CLASS, "振替休日"),
        (date(2026, 7, 20), STATUS_CLASS, "海の日・授業あり"),
        (date(2026, 10, 5), STATUS_CLASS, "創立記念日の振替休日・授業あり"),
        (date(2026, 10, 12), STATUS_CLASS, "スポーツの日・授業あり"),
        (date(2026, 11, 3), STATUS_CLASS, "文化の日・授業あり"),
        (date(2026, 11, 23), STATUS_CLASS, "勤労感謝の日・授業あり"),
        (date(2026, 12, 28), STATUS_NO_CLASS, "冬休み"),
        (date(2027, 1, 1), STATUS_NO_CLASS, "冬休み"),
        (date(2027, 1, 8), STATUS_NO_CLASS, "冬休み"),
        (date(2027, 1, 11), STATUS_NO_CLASS, "成人の日"),
        (date(2027, 1, 12), STATUS_CLASS, None),
        (date(2027, 1, 15), STATUS_NO_CLASS, "授業なし"),
        # Qの間・土日・夏休みは授業期間外
        (date(2026, 6, 4), STATUS_OFF, None),
        (date(2026, 11, 12), STATUS_OFF, None),
        (date(2026, 5, 16), STATUS_OFF, None),
        (date(2026, 8, 11), STATUS_OFF, None),
        (date(2026, 9, 22), STATUS_OFF, None),
    ],
)
def test_day_status_matches_university_schedule(entries: list[Entry], d: date, status: str, label: str | None) -> None:
    info = day_info(d, PERIODS, entries)
    assert info.status == status
    assert info.label == label


def test_holiday_name_is_shown_even_outside_terms(entries: list[Entry]) -> None:
    assert day_info(date(2026, 9, 22), PERIODS, entries).holiday == "国民の休日"
    assert day_info(date(2026, 8, 11), PERIODS, entries).holiday == "山の日"
    assert day_info(date(2026, 4, 29), PERIODS, entries).holiday == "昭和の日"


def test_events(entries: list[Entry]) -> None:
    assert day_info(date(2026, 11, 14), PERIODS, entries).events == ["桜泉祭"]
    assert "入学式" in day_info(date(2026, 4, 8), PERIODS, entries).events
    assert day_info(date(2026, 12, 19), PERIODS, entries).events == ["授業予備日"]


@pytest.mark.parametrize(
    ("d", "lessons"),
    [
        (date(2026, 4, 13), (1, 2)),
        (date(2026, 4, 29), (5, 6)),  # 水・祝日
        (date(2026, 5, 11), (7, 8)),  # 月：5/4 が休みなので4回目
        (date(2026, 5, 14), (9, 10)),  # 木：5回目
        (date(2026, 6, 1), (13, 14)),
        (date(2026, 6, 8), (1, 2)),  # 2Q
        (date(2026, 7, 20), (13, 14)),  # 海の日
        (date(2026, 9, 24), (1, 2)),  # 3Q 木
        (date(2026, 9, 28), (1, 2)),  # 3Q 月
        (date(2026, 10, 5), (3, 4)),
        (date(2026, 11, 3), (11, 12)),
        (date(2026, 11, 20), (1, 2)),  # 4Q 金
        (date(2026, 11, 23), (1, 2)),  # 4Q 月・勤労感謝の日
        (date(2026, 12, 25), (11, 12)),
        (date(2027, 1, 14), (11, 12)),
        (date(2027, 1, 18), (11, 12)),  # 月：1/11 が成人の日
        (date(2027, 1, 22), (13, 14)),  # 金：1/15 が授業なし
        (date(2027, 1, 25), (13, 14)),
    ],
)
def test_quarter_lessons(entries: list[Entry], d: date, lessons: tuple[int, int]) -> None:
    counter = LessonCounter(PERIODS, entries)
    assert counter.quarter_lessons(day_info(d, PERIODS, entries)) == lessons


@pytest.mark.parametrize(
    ("d", "lesson"),
    [
        (date(2026, 4, 13), 1),
        (date(2026, 6, 1), 7),
        (date(2026, 6, 8), 8),
        (date(2026, 7, 20), 14),
        (date(2026, 11, 2), 6),
        (date(2026, 11, 20), 8),
        (date(2027, 1, 12), 13),
        (date(2027, 1, 25), 14),
    ],
)
def test_half_lessons(entries: list[Entry], d: date, lesson: int) -> None:
    counter = LessonCounter(PERIODS, entries)
    assert counter.half_lesson(day_info(d, PERIODS, entries)) == lesson


def test_no_lesson_on_days_without_class(entries: list[Entry]) -> None:
    counter = LessonCounter(PERIODS, entries)
    assert counter.quarter_lessons(day_info(date(2026, 5, 4), PERIODS, entries)) is None
    assert counter.half_lesson(day_info(date(2026, 6, 4), PERIODS, entries)) is None


def test_swapped_weekday_counts_as_that_weekday() -> None:
    """振替：水曜に月曜の授業をする日は、月曜の回として数え、水曜の回は進めない。"""
    periods = [Period(2030, 1, date(2030, 4, 8), date(2030, 4, 30))]  # 4/8 は月
    entries = [Entry(date(2030, 4, 10), date(2030, 4, 10), "class", "", 0)]
    info = day_info(date(2030, 4, 10), periods, entries)
    assert info.class_weekday == 0
    assert info.label == "授業あり（月曜日の授業）"
    counter = LessonCounter(periods, entries)
    assert counter.quarter_lessons(info) == (3, 4)  # 4/8 月 → 4/10（月の授業）
    assert counter.quarter_lessons(day_info(date(2030, 4, 17), periods, entries)) == (1, 2)  # 次の水曜が水の1回目
