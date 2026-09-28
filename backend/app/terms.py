"""学期（Q）の判別と「今のQ」の判定（spec「学期（Q）の判別と自動チェック」）。

日大生産工学部の Canvas では、Q はコース名の末尾（例「構造力学及び演習Ⅱ(3Q)」）にしか
入っていない。年度と前学期・後学期は学期（term）の名前（例「2026後学期」）から取る。
Q の切り替わる日付は Canvas にないので、運用者が quarter_periods に入力する。

年度は4月始まり。4Q は翌年1月まで続くが、年度は始まった年のまま。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Course, QuarterPeriod

JST = ZoneInfo("Asia/Tokyo")

# NFKC で全角を半角にしてから当てる。「（３Ｑ）」→「(3Q)」
_QUARTER_RE = re.compile(r"\(\s*([1-4])\s*Q\s*\)", re.IGNORECASE)
_YEAR_RE = re.compile(r"(20\d{2})")
_CODE_YEAR_RE = re.compile(r"-(20\d{2})-")

HALF_FIRST = "前"
HALF_SECOND = "後"
HALF_FULL_YEAR = "通年"


@dataclass(frozen=True)
class CourseTerm:
    """コースの年度・学期・Q。学期に属さないコース（学科の連絡用など）は全部 None。"""

    year: int | None
    half: str | None  # 前 / 後 / 通年
    quarter: int | None  # 1〜4

    @property
    def is_term_course(self) -> bool:
        """授業のコースか（自動チェックの対象になりうるか）。"""
        return self.year is not None and (self.quarter is not None or self.half is not None)


def half_of_quarter(quarter: int) -> str:
    return HALF_FIRST if quarter in (1, 2) else HALF_SECOND


def parse_course_term(name: str | None, course_code: str | None, term_name: str | None) -> CourseTerm:
    """コース名・コースコード・学期名から年度・学期・Qを取り出す。"""
    name_n = unicodedata.normalize("NFKC", name or "")
    term_n = unicodedata.normalize("NFKC", term_name or "")

    quarters = _QUARTER_RE.findall(name_n)
    quarter = int(quarters[-1]) if quarters else None

    half: str | None = None
    if "通年" in name_n or "通年" in term_n:
        half = HALF_FULL_YEAR
    elif ("前" in term_n and "学期" in term_n) or "前期" in name_n:
        half = HALF_FIRST
    elif ("後" in term_n and "学期" in term_n) or "後期" in name_n:
        half = HALF_SECOND
    if quarter is not None:
        half = half_of_quarter(quarter)

    # 学期にも名前にも時期の手がかりがないコースは授業ではない（「デフォルトの期間」など）
    if quarter is None and half is None:
        return CourseTerm(year=None, half=None, quarter=None)

    year: int | None = None
    m = _YEAR_RE.search(term_n)
    if m:
        year = int(m.group(1))
    else:
        m = _CODE_YEAR_RE.search(course_code or "")
        if m:
            year = int(m.group(1))
    return CourseTerm(year=year, half=half, quarter=quarter)


def apply_course_term(course: Course, raw: dict) -> None:
    """Canvas のコース（include[]=term 付き）の年度・学期・Qを courses に書く。"""
    term = raw.get("term") or {}
    parsed = parse_course_term(raw.get("name"), raw.get("course_code"), term.get("name"))
    course.term_year = parsed.year
    course.term_half = parsed.half
    course.quarter = parsed.quarter


def term_label(term: CourseTerm) -> str | None:
    """画面に出す「2026年度 3Q」「2026年度 前学期」など。"""
    if not term.is_term_course:
        return None
    if term.quarter is not None:
        return f"{term.year}年度 {term.quarter}Q"
    if term.half == HALF_FULL_YEAR:
        return f"{term.year}年度 通年"
    return f"{term.year}年度 {term.half}学期"


def course_term(course: Course) -> CourseTerm:
    return CourseTerm(year=course.term_year, half=course.term_half, quarter=course.quarter)


@dataclass(frozen=True)
class Period:
    year: int
    quarter: int
    start: date
    end: date


@dataclass(frozen=True)
class CurrentQuarter:
    """今のQ。休みの間は次に始まるQ。estimated は前年の月日から推定したもの。"""

    year: int
    quarter: int
    start: date
    end: date
    estimated: bool

    @property
    def half(self) -> str:
        return half_of_quarter(self.quarter)

    @property
    def key(self) -> str:
        return f"{self.year}-{self.quarter}"


def today_jst(now: datetime | None = None) -> date:
    now = now or datetime.now(timezone.utc)
    return now.astimezone(JST).date()


def _shift_year(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 2/29
        return d.replace(year=d.year + years, day=28)


def current_quarter(periods: list[Period], today: date) -> CurrentQuarter | None:
    """今日を含むQ、なければ次に始まるQを返す。

    入力済みの期間でまかなえない時（来年度が未入力）は、最後に入力された年度の月日を
    1年ずつずらして推定する。期間が1つも入力されていなければ None。
    """
    if not periods:
        return None
    known = sorted(periods, key=lambda p: p.start)
    last_year = max(p.year for p in known)
    candidates = [(p, False) for p in known]
    # 推定分は、入力済みの最後の年度を元に数年先まで作る
    base = [p for p in known if p.year == last_year]
    for shift in (1, 2, 3):
        for p in base:
            candidates.append(
                (
                    Period(p.year + shift, p.quarter, _shift_year(p.start, shift), _shift_year(p.end, shift)),
                    True,
                )
            )
    candidates.sort(key=lambda c: c[0].start)

    for p, est in candidates:
        if p.start <= today <= p.end:
            return CurrentQuarter(p.year, p.quarter, p.start, p.end, est)
    for p, est in candidates:
        if p.start > today:
            return CurrentQuarter(p.year, p.quarter, p.start, p.end, est)
    return None


def load_periods(db: Session) -> list[Period]:
    rows = db.execute(select(QuarterPeriod)).scalars()
    return [Period(r.year, r.quarter, r.start_date, r.end_date) for r in rows]


def current_quarter_from_db(db: Session, now: datetime | None = None) -> CurrentQuarter | None:
    return current_quarter(load_periods(db), today_jst(now))


def is_in_quarter(term: CourseTerm, cur: CurrentQuarter) -> bool:
    """そのコースが今のQの授業か。Q表記のない前期・後期・通年のコースは学期単位で見る。"""
    if not term.is_term_course or term.year != cur.year:
        return False
    if term.quarter is not None:
        return term.quarter == cur.quarter
    if term.half == HALF_FULL_YEAR:
        return True
    return term.half == cur.half


def is_past(term: CourseTerm, cur: CurrentQuarter) -> bool:
    """終わったQ・前年度以前のコースか（コース選択の画面で折りたたむ）。"""
    if not term.is_term_course:
        return False
    if term.year < cur.year:
        return True
    if term.year > cur.year:
        return False
    if term.quarter is not None:
        return term.quarter < cur.quarter
    if term.half == HALF_FIRST:
        return cur.half == HALF_SECOND
    return False


def next_year_entered(periods: list[Period], cur: CurrentQuarter | None) -> bool:
    """来年度の日程が入力済みか。管理画面の「来年度のQの日程が未入力」の表示に使う。"""
    if cur is None:
        return False
    return any(p.year == cur.year + 1 for p in periods)


# 2026年度（令和8年度）の初期値。大学の授業日程PDFより。マイグレーションでも同じ値を入れる
PERIODS_2026 = (
    Period(2026, 1, date(2026, 4, 13), date(2026, 6, 3)),
    Period(2026, 2, date(2026, 6, 8), date(2026, 7, 24)),
    Period(2026, 3, date(2026, 9, 24), date(2026, 11, 11)),
    Period(2026, 4, date(2026, 11, 20), date(2027, 1, 25)),
)
