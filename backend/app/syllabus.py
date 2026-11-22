"""シラバスの全文検索（SQLite FTS5 の trigram）と、検索用の索引の出し入れ。

日本語は単語の区切りがないので、3 文字ずつに分けて引く（trigram）。そのため 3 文字未満の語は全文では引けず、
科目名・教員名・科目コードの部分一致（LIKE）で探す。検索語はスペース区切りで AND。
"""

from __future__ import annotations

import json
import re
import unicodedata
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
    db.execute(
        text("INSERT INTO syllabus_fts(rowid, name, teachers, body) VALUES (:id, :n, :t, :b)"),
        {"id": row.id, "n": f"{row.name} {row.name_en} {row.code}", "t": row.teachers, "b": body_text(row)},
    )


def fts_delete(db: Session, row_id: int) -> None:
    db.execute(text("DELETE FROM syllabus_fts WHERE rowid = :id"), {"id": row_id})


def split_terms(q: str) -> list[str]:
    return [t for t in unicodedata.normalize("NFKC", q or "").split() if t]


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
        where.append("c.grade LIKE :grade ESCAPE '\\'")
        args["grade"] = f"%{_like_escape(unicodedata.normalize('NFKC', p.grade))}%"
    if p.dept:
        where.append("c.dept LIKE :dept ESCAPE '\\'")
        args["dept"] = f"%{_like_escape(p.dept)}%"

    terms = split_terms(p.q)
    long_terms = [t for t in terms if len(t) >= 3]
    short_terms = [t for t in terms if len(t) < 3]
    use_fts = bool(long_terms)
    for i, t in enumerate(short_terms):
        # 3 文字未満は全文索引で引けないので、科目名・教員・コードの部分一致にする
        where.append(
            f"(c.name LIKE :s{i} ESCAPE '\\' OR c.name_en LIKE :s{i} ESCAPE '\\' "
            f"OR c.teachers LIKE :s{i} ESCAPE '\\' OR c.code LIKE :s{i} ESCAPE '\\')"
        )
        args[f"s{i}"] = f"%{_like_escape(t)}%"
    if use_fts:
        args["match"] = " ".join(_fts_quote(t) for t in long_terms)

    cond = (" AND " + " AND ".join(where)) if where else ""
    if use_fts:
        base = (
            "FROM syllabus_fts f JOIN syllabus_courses c ON c.id = f.rowid "
            f"WHERE syllabus_fts MATCH :match{cond}"
        )
        order = "ORDER BY bm25(syllabus_fts, 8.0, 4.0, 1.0), c.code"
        snippet = f", snippet(syllabus_fts, 2, '{SNIPPET_OPEN}', '{SNIPPET_CLOSE}', '…', 24) AS snip"
    else:
        base = f"FROM syllabus_courses c WHERE 1 = 1{cond}"
        order = "ORDER BY c.code"
        snippet = ", '' AS snip"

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
        it["snippet"] = re.sub(r"\s+", " ", it.pop("snip") or "").strip()
    return total, items
