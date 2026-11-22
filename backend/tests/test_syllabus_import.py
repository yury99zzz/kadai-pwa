"""シラバスの HTML 解析と取り込み（app/syllabus_parse.py, app/syllabus_import.py）。"""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import SyllabusCourse
from app.syllabus import SearchParams, search
from app.syllabus_import import import_records, iter_records
from app.syllabus_parse import (
    SyllabusParseError,
    parse_syllabus_html,
    quarters_of_term,
    slot_keys_of,
    text_of,
)
from tests.syllabus_html import page

NOW = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)


def test_header_fields() -> None:
    p = parse_syllabus_html(page())
    assert (p.year, p.code) == (2026, "1232018")
    assert p.name == "構造力学及び演習Ⅱ" and p.name_en == "Structural Mechanics II"  # Ⅱ を保つ
    assert p.teachers == "澤野 利章、野口 博之"
    assert (p.dept, p.grade, p.credits) == ("生産工学部 土木工学科", "２年", "3")
    assert p.term_text == "第３クォーター"
    assert p.slots_text == "第３クォーター 火曜日 １時限 / 第３クォーター 火曜日 ２時限"
    assert p.slot_keys == "|3火1|3火2|" and p.quarters == "3"


def test_sections_and_line_breaks() -> None:
    p = parse_syllabus_html(page())
    assert p.purpose == "不静定構造解析理論を修得する。\n演習を行う。"  # <br> で改行
    assert p.position == "DP3-2 に対応"
    assert p.goals == "不静定構造について理解する。"
    assert p.grading == "小テスト 50%"
    assert p.notes == "学生証を持参のこと"  # 見出しの途中の <br> や空白に影響されない
    assert p.contact.startswith("澤野")


def test_plan_textbooks_references() -> None:
    p = parse_syllabus_html(page())
    assert [(x["no"], x["teacher"], x["body"]) for x in p.plan] == [
        ("第1回", "澤野 利章", "【授業内容】不静定構造"),
        ("第2回", "野口 博之", "【授業内容】解法"),
    ]
    assert p.textbooks == [{"No": "1.", "タイトル": "『テキスト』"}]
    assert p.references == [{"No": "1.", "タイトル": "『参考書』"}]


def test_unknown_sections_are_kept_in_extra() -> None:
    p = parse_syllabus_html(page(extra_label="研究指導の概要", extra_value="研究の進め方"))
    assert p.extra == {"研究指導の概要": "研究の進め方"}  # 完全な複製のため、見出しが想定外でも捨てない


def test_books_with_isbn_and_empty_rows() -> None:
    p = parse_syllabus_html(page(textbooks=(("構造力学", "森北出版", "978-4-627-00000-0"), ("", "", ""))))
    assert p.textbooks == [{"No": "1.", "タイトル": "構造力学", "出版社": "森北出版", "ISBN": "978-4-627-00000-0"}]


def test_eight_character_codes_and_teaching_license_codes() -> None:
    assert parse_syllabus_html(page(code="11b10002")).code == "11b10002"
    assert parse_syllabus_html(page(code="11a2035")).code == "11a2035"
    assert parse_syllabus_html(page(code="1234001_01")).code == "1234001_01"  # 卒業研究などの枝番つき


def test_no_slots_gives_empty_keys() -> None:
    p = parse_syllabus_html(page(slots=("",), term="前学期集中"))
    assert p.slot_keys == "" and p.quarters == "12"  # 時間割が無くても、学期から開かれるQは分かる


def test_slot_keys_for_halves_and_fullwidth() -> None:
    keys, qs = slot_keys_of(["第４クォーター 金曜日 ３時限", "前学期 月曜日 １時限"])
    assert keys == "|4金3|1月1|2月1|" and qs == "124"
    assert quarters_of_term("通年") == set("1234")
    assert quarters_of_term("後期") == {"3", "4"}


def test_login_page_is_rejected() -> None:
    with pytest.raises(SyllabusParseError):
        parse_syllabus_html("<html><body>ログインしてください</body></html>")
    with pytest.raises(SyllabusParseError):
        parse_syllabus_html(page(code="abc"))  # 授業コードが読めない


def test_text_of_collapses_spaces() -> None:
    from bs4 import BeautifulSoup

    el = BeautifulSoup("<td>a&nbsp;&nbsp; b<br><br><br>c<p>d</p></td>", "html.parser").td
    assert text_of(el) == "a b\n\nc\nd"


# ---- 取り込み ---------------------------------------------------------------------


def rec(code: str = "1232018", **kw) -> dict:
    return {"code": code, "year": "2026", "sem": "1", "crclm": "X", "list": ["1", code, "科目", "第３クォーター 火曜日 １時限", "先生"], "html": page(code=code, **kw)}


def test_import_adds_then_updates(db: Session) -> None:
    r1 = import_records(db, [rec("1232018"), rec("1232020", name="測量学")], NOW)
    assert (r1.read, r1.added, r1.updated, r1.failed) == (2, 2, 0, [])
    assert db.execute(select(SyllabusCourse)).scalars().all().__len__() == 2
    r2 = import_records(db, [rec("1232018", name="構造力学（改）")], NOW)
    assert (r2.added, r2.updated) == (0, 1)
    row = db.execute(select(SyllabusCourse).where(SyllabusCourse.code == "1232018")).scalar_one()
    assert row.name == "構造力学（改）" and row.plan_json.count("第") >= 2
    assert db.execute(text("SELECT COUNT(*) FROM syllabus_fts")).scalar_one() == 2  # 索引も重複しない


def test_import_makes_the_course_searchable(db: Session) -> None:
    import_records(db, [rec("1232018")], NOW)
    total, items = search(db, SearchParams(q="不静定構造解析理論"))
    assert total == 1 and items[0]["code"] == "1232018"
    assert search(db, SearchParams(q="sawano"))[0] == 0  # 教員の連絡先は検索に入れない
    assert search(db, SearchParams(quarter=3, weekday="火", period=2))[0] == 1


def test_import_skips_broken_records_and_reports_them(db: Session) -> None:
    bad = {"code": "9999999", "year": "2026", "html": "<html>ログインしてください</html>"}
    r = import_records(db, [rec("1232018"), bad, {"code": "x"}], NOW)
    assert r.added == 1 and len(r.failed) == 2 and "9999999" in r.failed[0]


def test_iter_records_reads_gzip_and_ignores_a_cut_last_line(tmp_path: Path) -> None:
    f = tmp_path / "p.jsonl.gz"
    with gzip.open(f, "wt", encoding="utf-8") as fh:
        fh.write(json.dumps(rec("1232018"), ensure_ascii=False) + "\n")
        fh.write('{"code": "123')  # 途中で止まった行
    got = list(iter_records([f]))
    assert [g["code"] for g in got] == ["1232018"]
