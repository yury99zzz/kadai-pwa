"""Canvas のコースと学部時間割の行を、講義コードで結び付ける。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Course, TimetableRow
from .terms import course_term
from .timetable import course_code_from_canvas


def rows_for_courses(db: Session, courses: list[Course]) -> dict[int, list[TimetableRow]]:
    """コース ID → 時間割の行（連番順）。Canvas の course_code の末尾（講義コード）で照合する。

    同じ講義コードが複数の年度にあれば、コースの年度のものを使い、無ければ新しい年度を使う。
    シートから消えた行（is_active=False）は含めない。
    """
    by_code: dict[str, list[Course]] = {}
    for c in courses:
        code = course_code_from_canvas(c.course_code)
        if code:
            by_code.setdefault(code, []).append(c)
    if not by_code:
        return {}
    rows = db.execute(
        select(TimetableRow)
        .where(TimetableRow.code.in_(by_code.keys()), TimetableRow.is_active.is_(True))
        .order_by(TimetableRow.year, TimetableRow.seq, TimetableRow.nth)
    ).scalars()
    grouped: dict[str, dict[int, list[TimetableRow]]] = {}
    for r in rows:
        grouped.setdefault(r.code, {}).setdefault(r.year, []).append(r)
    out: dict[int, list[TimetableRow]] = {}
    for code, cs in by_code.items():
        years = grouped.get(code)
        if not years:
            continue
        for c in cs:
            year = course_term(c).year
            out[c.id] = years[year] if year in years else years[max(years)]
    return out
