"""学期（Q）の判別と今のQの判定（spec「学期（Q）の判別と自動チェック」）。"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.terms import (
    PERIODS_2026,
    CourseTerm,
    Period,
    current_quarter,
    is_in_quarter,
    is_past,
    next_year_entered,
    parse_course_term,
    term_label,
    today_jst,
)

FIRST = "2026前学期"
SECOND = "2026後学期"

# 本番の21コース（2026-09-28 に取得）。名前、コースコード、学期名、期待する Q
PROD_COURSES = [
    ("科学基礎実験Ａ［土木］(4Q)", "nu085-1-2026-1106036", SECOND, 4),
    ("イングリッシュスキルＡ［土木］(1Q)", "nu085-1-2026-1102120", FIRST, 1),
    ("イングリッシュスキルＢ［土木］(3Q)", "nu085-1-2026-1102123", SECOND, 3),
    ("生物環境科学(4Q)", "nu085-1-2026-1105031", SECOND, 4),
    ("コンクリート工学(1Q)", "nu085-1-2026-1232010", FIRST, 1),
    ("測量実習(3Q)", "nu085-1-2026-1232022", SECOND, 3),
    ("土木設計製図Ⅰ(2Q)", "nu085-1-2026-1232016", FIRST, 2),
    ("土質力学及び演習Ⅱ(4Q)", "nu085-1-2026-1232024", SECOND, 4),
    ("構造力学及び演習Ⅱ(3Q)", "nu085-1-2026-1232018", SECOND, 3),
    ("データサイエンス(1Q)", "nu085-1-2026-1232005", FIRST, 1),
    ("水理学及び演習Ⅱ(4Q)", "nu085-1-2026-1232026", SECOND, 4),
    ("イングリッシュスキルＣ［土木］(2Q)", "nu085-1-2026-1102128", FIRST, 2),
    ("キャリアデザイン演習(4Q)", "nu085-1-2026-1232001", SECOND, 4),
    ("イングリッシュスキルＤ［土木］(4Q)", "nu085-1-2026-1102131", SECOND, 4),
    ("科学基礎論［土木］(3Q)", "nu085-1-2026-1101131", SECOND, 3),
    ("構造力学及び演習Ⅰ(1Q)", "nu085-1-2026-1232009", FIRST, 1),
    ("水理学及び演習Ⅰ(2Q)", "nu085-1-2026-1232014", FIRST, 2),
    ("測量学(3Q)", "nu085-1-2026-1232020", SECOND, 3),
    ("技術者倫理(1Q)", "nu085-1-2026-1232007", FIRST, 1),
    ("土質力学及び演習Ⅰ(2Q)", "nu085-1-2026-1232012", FIRST, 2),
]


@pytest.mark.parametrize(("name", "code", "term", "quarter"), PROD_COURSES)
def test_本番のコース名からQと年度が取れる(name: str, code: str, term: str, quarter: int) -> None:
    parsed = parse_course_term(name, code, term)
    assert parsed.quarter == quarter
    assert parsed.year == 2026
    assert parsed.half == ("前" if quarter <= 2 else "後")
    assert parsed.is_term_course


def test_学科の連絡用コースは授業として扱わない() -> None:
    parsed = parse_course_term("土木工学科", "xu-08-2026-03001", "デフォルトの期間")
    assert parsed == CourseTerm(None, None, None)
    assert not parsed.is_term_course
    assert term_label(parsed) is None


def test_全角のQ表記も読める() -> None:
    assert parse_course_term("測量学（３Ｑ）", None, SECOND).quarter == 3


def test_学期名がなくてもコースコードから年度を取る() -> None:
    parsed = parse_course_term("測量学(3Q)", "nu085-1-2025-1232020", None)
    assert (parsed.year, parsed.quarter) == (2025, 3)


def test_Q表記のない前期後期通年のコース() -> None:
    assert parse_course_term("卒業研究(通年)", None, "2026前学期").half == "通年"
    assert parse_course_term("工学演習", None, "2026後学期") == CourseTerm(2026, "後", None)
    assert parse_course_term("工学演習(前期)", "nu-2026-1", None) == CourseTerm(2026, "前", None)


def test_表示用のラベル() -> None:
    assert term_label(CourseTerm(2026, "後", 3)) == "2026年度 3Q"
    assert term_label(CourseTerm(2026, "前", None)) == "2026年度 前学期"
    assert term_label(CourseTerm(2026, "通年", None)) == "2026年度 通年"


# --- 今のQ ---

P2026 = list(PERIODS_2026)


@pytest.mark.parametrize(
    ("today", "quarter", "estimated"),
    [
        (date(2026, 4, 13), 1, False),  # 1Qの初日
        (date(2026, 6, 3), 1, False),  # 1Qの最終日
        (date(2026, 6, 5), 2, False),  # 1Qと2Qの間の休み → 次の2Q
        (date(2026, 8, 10), 3, False),  # 夏休み → 3Q
        (date(2026, 9, 29), 3, False),  # 今日（3Q）
        (date(2026, 11, 15), 4, False),  # 3Qと4Qの間（桜泉祭のころ）→ 4Q
        (date(2027, 1, 10), 4, False),  # 4Qは年をまたぐ
    ],
)
def test_今のQ_2026年度(today: date, quarter: int, estimated: bool) -> None:
    cur = current_quarter(P2026, today)
    assert cur is not None
    assert (cur.year, cur.quarter, cur.estimated) == (2026, quarter, estimated)


def test_来年度が未入力なら前年の月日で推定する() -> None:
    # 4Qが終わった後の春休み → 2027年度の1Q（推定）
    cur = current_quarter(P2026, date(2027, 2, 20))
    assert cur is not None
    assert (cur.year, cur.quarter, cur.estimated) == (2027, 1, True)
    assert cur.start == date(2027, 4, 13)
    assert not next_year_entered(P2026, current_quarter(P2026, date(2026, 12, 1)))


def test_来年度を入力したら推定ではなくそちらを使う() -> None:
    periods = P2026 + [
        Period(2027, 1, date(2027, 4, 12), date(2027, 6, 2)),
        Period(2027, 2, date(2027, 6, 7), date(2027, 7, 23)),
        Period(2027, 3, date(2027, 9, 24), date(2027, 11, 10)),
        Period(2027, 4, date(2027, 11, 19), date(2028, 1, 24)),
    ]
    cur = current_quarter(periods, date(2027, 4, 12))
    assert cur is not None
    assert (cur.year, cur.quarter, cur.estimated) == (2027, 1, False)
    assert next_year_entered(periods, current_quarter(periods, date(2026, 12, 1)))


def test_期間が1つもなければ判定しない() -> None:
    assert current_quarter([], date(2026, 9, 29)) is None


def test_日本時間の日付で判定する() -> None:
    # UTC では 9/23 15:00 だが日本時間では 9/24 0:00（3Qの初日）
    assert today_jst(datetime(2026, 9, 23, 15, 0, tzinfo=timezone.utc)) == date(2026, 9, 24)


# --- コースが今のQか・終わったQか ---


def test_今のQのコースと終わったコース() -> None:
    cur = current_quarter(P2026, date(2026, 9, 29))  # 2026年度 3Q
    assert cur is not None
    assert is_in_quarter(CourseTerm(2026, "後", 3), cur)
    assert not is_in_quarter(CourseTerm(2026, "後", 4), cur)
    assert not is_in_quarter(CourseTerm(2025, "後", 3), cur)  # 前年度の同じQ
    assert is_in_quarter(CourseTerm(2026, "後", None), cur)  # 後学期のコース
    assert is_in_quarter(CourseTerm(2026, "通年", None), cur)
    assert not is_in_quarter(CourseTerm(None, None, None), cur)

    assert is_past(CourseTerm(2026, "前", 2), cur)
    assert is_past(CourseTerm(2026, "前", None), cur)
    assert is_past(CourseTerm(2025, "後", 4), cur)
    assert not is_past(CourseTerm(2026, "後", 4), cur)
    assert not is_past(CourseTerm(None, None, None), cur)
