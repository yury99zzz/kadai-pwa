"""シラバスの全文検索（SQLite FTS5 の trigram）と、検索用の索引の出し入れ。

日本語は単語の区切りがないので、3 文字ずつに分けて引く（trigram）。そのため 3 文字未満の語は全文では引けず、
検索用の各列の部分一致（LIKE）で探す。検索語はスペース区切りで AND。
"""

from __future__ import annotations

import json
import re
import unicodedata
from bisect import bisect_left
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.orm import Session

from .models import SyllabusCourse

SNIPPET_OPEN = "【"
SNIPPET_CLOSE = "】"
MAX_LIMIT = 50

_WEEKDAYS = "月火水木金土"


def plan_text(plan_json: str) -> str:
    try:
        items = json.loads(plan_json)
    except ValueError:
        return ""
    return "\n".join(f"{i.get('no', '')} {i.get('body', '')}" for i in items if isinstance(i, dict))


def body_text(row: SyllabusCourse) -> str:
    """全文検索に入れる本文（科目名・教員名は別の列）。教員の連絡先は入れない。"""
    parts = [row.purpose, row.position, row.goals, row.grading, row.notes, plan_text(row.plan_json)]
    for raw in (row.textbooks_json, row.references_json):
        try:
            parts.extend(" ".join(str(v) for v in b.values()) for b in json.loads(raw) if isinstance(b, dict))
        except ValueError:
            pass
    return "\n".join(p for p in parts if p)


def fts_put(db: Session, row: SyllabusCourse) -> None:
    """索引に入れる（すでにあれば入れ替える）。row.id が決まっている（flush 済み）こと。"""
    fts_delete(db, row.id)
    body = body_text(row)
    db.execute(
        text("INSERT INTO syllabus_fts(rowid, name, teachers, body, dept, grade, original) "
             "VALUES (:id, :name, :teachers, :body, :dept, :grade, :original)"),
        dict(id=row.id, name=_nfkc(f"{row.name} {row.name_en} {row.code}"),
             teachers=_nfkc(row.teachers), body=_nfkc(body), dept=_nfkc(row.dept),
             grade=_nfkc(row.grade), original=body),
    )


def _nfkc(value: str) -> str:
    return unicodedata.normalize("NFKC", value)


def _snippet(original: str, body: str, terms: list[str]) -> str:
    # Ⅱ → II などで長さが変わるため、正規化後の一致位置を原文の境界へ戻す。
    pattern = re.compile("|".join(map(re.escape, sorted(terms, key=len, reverse=True))), re.I)
    hit = pattern.search(body)
    if not hit:
        return original[:26] + ("…" if len(original) > 26 else "")

    def boundary(pos: int) -> int:
        if original == body:
            return pos
        return bisect_left(range(len(original) + 1), pos, key=lambda i: len(_nfkc(original[:i])))

    start = max(0, hit.start() - 10)
    end = min(len(body), max(start + 26, hit.end() + 6))
    cursor = boundary(start)
    parts = ["…" if start else ""]
    for match in pattern.finditer(body, hit.start(), end):
        left, right = boundary(match.start() + 1) - 1, boundary(match.end())
        if right <= cursor:
            continue
        parts.extend([original[cursor:left], SNIPPET_OPEN, original[max(cursor, left):right], SNIPPET_CLOSE])
        cursor = right
    parts.append(original[cursor:boundary(end)])
    return "".join(parts) + ("…" if end < len(body) else "")


def fts_delete(db: Session, row_id: int) -> None:
    db.execute(text("DELETE FROM syllabus_fts WHERE rowid = :id"), {"id": row_id})


def split_terms(q: str) -> list[str]:
    return [t for t in _nfkc(q or "").split() if t]


def _fts_quote(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def _like_escape(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@dataclass
class SearchParams:
    q: str = ""
    quarter: int | None = None
    weekday: str | None = None
    period: int | None = None
    grade: str | None = None
    dept: str | None = None
    limit: int = 20
    offset: int = 0


def search(db: Session, p: SearchParams) -> tuple[int, list[dict]]:
    """(総件数, 1 ページ分) を返す。1 件は dict（年度・コード・科目名・教員・学期・時間割・抜粋など）。"""
    where: list[str] = []
    args: dict[str, object] = {}

    if p.quarter:
        where.append("c.quarters LIKE :quarter")
        args["quarter"] = f"%{int(p.quarter)}%"
    if p.weekday or p.period:
        wd = p.weekday if p.weekday and p.weekday in _WEEKDAYS else "_"
        pr = str(int(p.period)) if p.period else "_"
        q = str(int(p.quarter)) if p.quarter else "_"
        where.append("c.slot_keys LIKE :slot")
        args["slot"] = f"%|{q}{wd}{pr}|%"
    if p.grade:
        where.append("f.grade LIKE :grade ESCAPE '\\'")
        args["grade"] = f"%{_like_escape(_nfkc(p.grade))}%"
    if p.dept:
        where.append("f.dept LIKE :dept ESCAPE '\\'")
        args["dept"] = f"%{_like_escape(_nfkc(p.dept))}%"

    terms = split_terms(p.q)
    long_terms = [t for t in terms if len(t) >= 3]
    short_terms = [t for t in terms if len(t) < 3]
    use_fts = bool(long_terms)
    for i, t in enumerate(short_terms):
        where.append(
            f"(f.name LIKE :s{i} ESCAPE '\\' OR f.teachers LIKE :s{i} ESCAPE '\\' "
            f"OR f.dept LIKE :s{i} ESCAPE '\\' OR f.body LIKE :s{i} ESCAPE '\\')"
        )
        args[f"s{i}"] = f"%{_like_escape(t)}%"
    if use_fts:
        args["match"] = " ".join(_fts_quote(t) for t in long_terms)

    base = "FROM syllabus_courses c"
    if terms or p.grade or p.dept:
        base += " JOIN syllabus_fts f ON c.id = f.rowid"
    if use_fts:
        where.append("syllabus_fts MATCH :match")
    if where:
        base += " WHERE " + " AND ".join(where)
    order = "ORDER BY bm25(syllabus_fts, 8.0, 4.0, 1.0, 1.0), c.code" if use_fts else "ORDER BY c.code"
    snippet = ", f.original, f.body" if use_fts else ""

    total = db.execute(text(f"SELECT COUNT(*) {base}"), args).scalar_one()
    rows = db.execute(
        text(
            "SELECT c.year, c.code, c.name, c.name_en, c.teachers, c.dept, c.grade, c.credits, "
            f"c.term_text, c.slots_text{snippet} {base} {order} LIMIT :limit OFFSET :offset"
        ),
        {**args, "limit": max(1, min(p.limit, MAX_LIMIT)), "offset": max(0, p.offset)},
    ).mappings()
    items = [dict(r) for r in rows]
    for it in items:
        excerpt = _snippet(it.pop("original"), it.pop("body"), long_terms) if use_fts else ""
        it["snippet"] = re.sub(r"\s+", " ", excerpt).strip()
    return total, items
