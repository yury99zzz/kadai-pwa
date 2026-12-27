"""シラバスの全文検索（FTS5 trigram）と API。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import get_db
from app.google_sheets import SheetData
from app.jobs import timetable_sync as ts
from app.main import app
from app.models import Invite, SyllabusCourse
from app.security import register_limiter
from app.syllabus import SearchParams, fts_delete, fts_put, search

NOW = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)
HEADER = [
    "学科", "講義コード", "時間割連番", "授業名", "時間割担当教員", "開講期間",
    "曜日時限", "設置\n学年", "キャンパス", "使用教室", "コース・\n履修制限", "更新日",
]


def add(db: Session, code: str, name: str, **kw) -> SyllabusCourse:
    row = SyllabusCourse(
        year=kw.pop("year", 2026), code=code, name=name, name_en=kw.pop("name_en", ""),
        teachers=kw.pop("teachers", ""), fetched_at=NOW, **kw,
    )
    db.add(row)
    db.flush()
    fts_put(db, row)
    return row


@pytest.fixture
def data(db: Session) -> None:
    add(db, "1232018", "構造力学及び演習Ⅱ", name_en="Structural Mechanics", teachers="澤野 利章 野口 博之",
        dept="生産工学部 土木工学科", grade="2年", term_text="第３クォーター", slot_keys="|3火1|3火2|3金3|3金4|", quarters="3",
        purpose="不静定構造解析理論、不静定ばりの解法、弾性変形理論を修得する。",
        goals="不静定構造について理解する。", plan_json=json.dumps([{"no": "第1回", "body": "不静定構造の性質"}], ensure_ascii=False))
    add(db, "1232020", "測量学", name_en="Surveying", teachers="朝香 智仁", dept="生産工学部 土木工学科", grade="2年",
        slot_keys="|3月2|3木4|", quarters="3", purpose="測量の基礎を学ぶ。トータルステーションの使い方。")
    add(db, "1105031", "生物環境科学", teachers="三木 久美子", dept="生産工学部 教養基盤科目", grade="2年",
        slot_keys="|4月1|4木1|", quarters="4", purpose="環境と生物の関わりを学ぶ。")
    add(db, "1101106", "政治経済論", teachers="山田 太郎", dept="生産工学部 教養基盤科目", grade="1年",
        slot_keys="|1月3|", quarters="1", purpose="100%の確率で出る基礎。ただし_特殊_文字も含む。")


def codes(db: Session, **kw) -> list[str]:
    _total, items = search(db, SearchParams(**kw))
    return [i["code"] for i in items]


def test_title_teacher_and_body_search(db: Session, data: None) -> None:
    assert codes(db, q="構造力学") == ["1232018"]  # 科目名
    assert codes(db, q="朝香") == ["1232020"]  # 2 文字は LIKE で教員名にも当たる
    assert codes(db, q="トータルステーション") == ["1232020"]  # 本文
    assert codes(db, q="Surveying") == ["1232020"]  # 英語名
    assert codes(db, q="不静定ばりの解法") == ["1232018"]


def test_terms_are_anded(db: Session, data: None) -> None:
    assert codes(db, q="不静定 弾性変形") == ["1232018"]
    assert codes(db, q="不静定 測量") == []


def test_short_terms_use_like(db: Session, data: None) -> None:
    assert codes(db, q="測量") == ["1232020"]  # 2 文字
    assert codes(db, q="環境") == ["1105031"]
    assert set(codes(db, q="12320")) == {"1232018", "1232020"}  # 科目コードの途中でも引ける


def test_snippet_marks_the_hit(db: Session, data: None) -> None:
    _t, items = search(db, SearchParams(q="トータルステーション"))
    assert "【トータルステーション】" in items[0]["snippet"]


def test_special_characters_do_not_break_the_query(db: Session, data: None) -> None:
    for q in ['"', "'", "AND OR NOT", "*", "(", "構造 AND", '"構造力学"', "%", "_"]:
        search(db, SearchParams(q=q))  # 落ちない
    assert codes(db, q="100%の確率") == ["1101106"]
    assert codes(db, q="_特殊_") == ["1101106"]  # LIKE のワイルドカードは文字として扱う


def test_filters(db: Session, data: None) -> None:
    assert set(codes(db, quarter=3)) == {"1232018", "1232020"}
    assert codes(db, quarter=3, weekday="金") == ["1232018"]
    assert codes(db, quarter=3, weekday="火", period=1) == ["1232018"]
    assert codes(db, weekday="月", period=1) == ["1105031"]  # Q を決めなくても、曜日・時限で絞れる
    assert codes(db, weekday="月") == ["1105031", "1101106", "1232020"] or set(codes(db, weekday="月")) == {"1105031", "1101106", "1232020"}
    assert codes(db, period=3) == ["1101106", "1232018"] or set(codes(db, period=3)) == {"1101106", "1232018"}
    assert set(codes(db, grade="1年")) == {"1101106"}
    assert set(codes(db, dept="土木")) == {"1232018", "1232020"}
    assert codes(db, q="環境", quarter=3) == []  # 検索語と組み合わせる


def test_pagination_and_total(db: Session, data: None) -> None:
    total, items = search(db, SearchParams(limit=2, offset=0))
    assert total == 4 and len(items) == 2
    total, items = search(db, SearchParams(limit=2, offset=2))
    assert total == 4 and len(items) == 2
    assert search(db, SearchParams(limit=2, offset=4))[1] == []


def test_replacing_and_deleting_from_the_index(db: Session, data: None) -> None:
    row = db.query(SyllabusCourse).filter_by(code="1232020").one()
    row.purpose = "GNSS 測量の基礎。"
    db.flush()
    fts_put(db, row)
    assert codes(db, q="トータルステーション") == []
    assert codes(db, q="GNSS") == ["1232020"]
    fts_delete(db, row.id)
    assert codes(db, q="GNSS") == []


def test_contact_is_not_searchable(db: Session) -> None:
    add(db, "1232020", "測量学", contact="asaka@example.ac.jp")
    assert codes(db, q="asaka@example") == []


# ---- API ------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset() -> Iterator[None]:
    register_limiter.reset()
    yield
    register_limiter.reset()


@pytest.fixture
def client(db: Session, session_factory: object) -> Iterator[TestClient]:
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def login(client: TestClient, db: Session) -> None:
    db.add(Invite(code="ABC123", max_uses=5))
    db.flush()
    assert client.post("/api/register", json={"invite_code": "ABC123", "display_name": "太郎"}).status_code == 201


def test_api_requires_login(client: TestClient, data: None) -> None:
    for path in ("/api/syllabus?q=測量", "/api/syllabus/filters", "/api/syllabus/2026/1232018"):
        assert client.get(path).status_code == 401


def test_api_search_and_detail(client: TestClient, db: Session, data: None) -> None:
    login(client, db)
    res = client.get("/api/syllabus", params={"q": "不静定", "quarter": 3})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["total"] == 1 and body["items"][0]["code"] == "1232018"
    assert "contact" not in body["items"][0] and "purpose" not in body["items"][0]  # 検索結果に本文と連絡先は出さない

    d = client.get("/api/syllabus/2026/1232018").json()
    assert d["name"] == "構造力学及び演習Ⅱ" and d["plan"][0]["no"] == "第1回"
    assert d["purpose"].startswith("不静定構造解析理論")
    assert client.get("/api/syllabus/2026/9999999").status_code == 404
    assert client.get("/api/syllabus/1999/1232018").status_code == 404


def test_api_validates_params(client: TestClient, db: Session, data: None) -> None:
    login(client, db)
    assert client.get("/api/syllabus", params={"quarter": 5}).status_code == 422
    assert client.get("/api/syllabus", params={"limit": 500}).status_code == 422
    assert client.get("/api/syllabus", params={"q": "x" * 101}).status_code == 422


def test_api_filters(client: TestClient, db: Session, data: None) -> None:
    login(client, db)
    f = client.get("/api/syllabus/filters").json()
    assert f["count"] == 4 and "生産工学部 土木工学科" in f["depts"] and f["grades"] == ["1年", "2年"]


def test_detail_includes_classrooms_from_the_timetable(client: TestClient, db: Session, data: None) -> None:
    rows = [
        ["土木", "1232018", "1", "構造力学", "先生", "3Q", "火１", "２年", "津田沼", "39308", "", ""],
        ["土木", "1232018", "2", "構造力学", "先生", "3Q", "火２", "２年", "津田沼", "39308", "", ""],
    ]
    ts.sync_timetable(db, lambda: SheetData("令和８年度時間割_学部", "学部", [HEADER, *rows]), NOW)
    login(client, db)
    d = client.get("/api/syllabus/2026/1232018").json()
    assert [(c["slot"], c["rooms"]) for c in d["classrooms"]] == [("火1", "39号館308"), ("火2", "39号館308")]
    assert client.get("/api/syllabus/2026/1232020").json()["classrooms"] == []


def test_nfkc_search_preserves_display(db: Session) -> None:
    add(db, "123", "演習Ⅱ（建築）", teachers="ＡＢ先生", dept="ＣＤ学科", grade="１年",
        purpose="第Ⅳ章でＥＦ法を学ぶ")
    for term in ("演習II", "(建築)", "Ⅱ", "II", "AB先", "AB", "CD学", "CD", "EF法", "EF", "演習Ⅱ EF"):
        assert codes(db, q=term, grade="1年", dept="CD") == ["123"]
    _, items = search(db, SearchParams(q="EF法", grade="１年"))
    assert items[0]["name"] == "演習Ⅱ（建築）"
    assert items[0]["grade"] == "１年"
    assert items[0]["snippet"] == "第Ⅳ章で【ＥＦ法】を学ぶ"
