"""学部時間割の解析（app/timetable.py）。実際のシートで見つけた表記を、そのまま例にしている。"""

from __future__ import annotations

import pytest

from app.timetable import (
    KIND_MULTI,
    KIND_ONLINE,
    KIND_PER_QUARTER,
    KIND_SINGLE,
    KIND_TBD,
    TimetableParseError,
    course_code_from_canvas,
    display_rooms,
    is_room_certain,
    parse_grade,
    parse_period,
    parse_rooms,
    parse_sheet_values,
    parse_slot,
    room_label,
)

HEADER = [
    "学科", "講義コード", "時間割連番", "授業名", "時間割担当教員", "開講期間",
    "曜日時限", "設置\n学年", "キャンパス", "使用教室", "コース・\n履修制限", "更新日",
]


# ---- 教室の表示 --------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "label"),
    [
        ("39301", "39号館301"),
        ("37802", "37号館802"),
        ("53101", "53号館101"),
        ("04104", "4号館104"),  # 先頭の 0 は落とす
        ("08213", "8号館213"),
        ("2400A", "2400A"),  # 英字つきは意味が分からないのでそのまま
    ],
)
def test_room_label(code: str, label: str) -> None:
    assert room_label(code) == label


# ---- 教室の種類 --------------------------------------------------------------


def test_single_room() -> None:
    spec = parse_rooms("39308")
    assert spec.kind == KIND_SINGLE and spec.rooms == ("39308",)
    assert display_rooms(spec) == "39号館308"
    assert is_room_certain(spec)


def test_multiple_rooms_are_candidates() -> None:
    """実験・演習・PC 実習などで、班ごとに教室が分かれる。どれかは本人にしか決まらない。"""
    spec = parse_rooms("53101 53102")
    assert spec.kind == KIND_MULTI and spec.rooms == ("53101", "53102")
    assert display_rooms(spec) == "53号館101 または 53号館102"
    assert not is_room_certain(spec)


def test_duplicate_rooms_collapse_to_single() -> None:
    assert parse_rooms("39301 39301").kind == KIND_SINGLE


def test_special_codes_are_kept_as_candidates() -> None:
    spec = parse_rooms("2400A 2400B")
    assert spec.kind == KIND_MULTI
    assert display_rooms(spec) == "2400A または 2400B"
    mixed = parse_rooms("37304 2400C 29201 37305")
    assert mixed.rooms == ("37304", "2400C", "29201", "37305")


def test_per_quarter_with_newlines_and_fullwidth_space() -> None:
    """生産実習の実際の表記。全角スペースと改行が混ざる。"""
    spec = parse_rooms("1Q　37803\n2Q　39508\n3Q　37404\n4Q　37604")
    assert spec.kind == KIND_PER_QUARTER
    assert dict(spec.by_quarter) == {1: ("37803",), 2: ("39508",), 3: ("37404",), 4: ("37604",)}
    assert spec.rooms_for(3) == ("37404",)
    assert display_rooms(spec, quarter=2) == "39号館508"
    assert display_rooms(spec) == "1Q 37号館803 / 2Q 39号館508 / 3Q 37号館404 / 4Q 37号館604"
    assert is_room_certain(spec, quarter=4)


def test_per_quarter_same_room() -> None:
    spec = parse_rooms("1Q 39508\n2Q 39508")
    assert spec.kind == KIND_PER_QUARTER and spec.rooms == ("39508",)


@pytest.mark.parametrize("text", ["別途案内", "別途指示", "調整中"])
def test_undecided_texts(text: str) -> None:
    spec = parse_rooms(text)
    assert spec.kind == KIND_TBD and display_rooms(spec) == text
    assert not is_room_certain(spec)


def test_blank_is_undecided() -> None:
    for raw in ("", "  ", None):
        spec = parse_rooms(raw)
        assert spec.kind == KIND_TBD and display_rooms(spec) == "未定"


def test_online() -> None:
    spec = parse_rooms("オンライン")
    assert spec.kind == KIND_ONLINE and display_rooms(spec) == "オンライン"
    assert is_room_certain(spec)


def test_unknown_text_is_kept_not_crashed() -> None:
    spec = parse_rooms("体育館")
    assert spec.kind == KIND_TBD and spec.text == "体育館"


def test_json_is_stable() -> None:
    assert parse_rooms("53102 53101").to_json() != parse_rooms("53101 53102").to_json()
    assert parse_rooms("39301").to_json() == parse_rooms(" 39301 ").to_json()


# ---- 開講期間・曜日時限・学年 -----------------------------------------------------


def test_period() -> None:
    assert parse_period("4Q") == parse_period("４Ｑ")
    p = parse_period("4Q")
    assert (p.quarter, p.half, p.intensive) == (4, "後", False)
    assert parse_period("2Q").half == "前"
    assert (parse_period("前学期").half, parse_period("前学期").quarter) == ("前", None)
    assert (parse_period("後学期集中").half, parse_period("後学期集中").intensive) == ("後", True)
    assert parse_period("通年").half == "通年"
    assert parse_period("???").half is None


def test_slot_and_grade() -> None:
    assert parse_slot("水３") == ("水", 3)
    assert parse_slot("月1") == ("月", 1)
    assert parse_slot("その他") is None
    assert parse_slot("") is None
    assert parse_grade("２年") == 2
    assert parse_grade("") is None


# ---- シート全体 --------------------------------------------------------------


def _row(code: str, seq: str, name: str, rooms: str, **kw: str) -> list[str]:
    return [
        kw.get("dept", "土木"), code, seq, name, "先生 A，先生 B", kw.get("period", "4Q"),
        kw.get("slot", "月３"), "２年", "津田沼", rooms, kw.get("restriction", ""), kw.get("updated", ""),
    ]


def test_parse_sheet_values_basic() -> None:
    values = [
        ["令和８年度時間割"],  # 見出しの前の飾り行
        HEADER,
        _row("1232026", "1", "水理学及び演習Ⅱ", "39302", updated="9/11"),
        _row("1232026", "2", "水理学及び演習Ⅱ", "39302", slot="月４"),
        _row("11a1001", "1", "日本国憲法", "37301", dept="教職"),  # 教職科目は英字入りの講義コード
        ["", "", "", ""],  # 空行
        ["注", "これは説明の行"],  # データでない行
    ]
    entries = parse_sheet_values(values, year=2026)
    assert [e.key for e in entries] == [
        (2026, "1232026", 1, 0),
        (2026, "1232026", 2, 0),
        (2026, "11a1001", 1, 0),
    ]
    e = entries[0]
    assert (e.name, e.dept, e.campus, e.grade) == ("水理学及び演習Ⅱ", "土木", "津田沼", 2)
    assert e.slot == ("月", 3) and e.period.quarter == 4
    assert e.rooms.kind == KIND_SINGLE and e.updated_label == "9/11"


def test_duplicate_code_and_seq_get_nth() -> None:
    """実際のシートに 1244017 の連番 1 が 2 行ある。落とさずに nth で区別する。"""
    values = [
        HEADER,
        _row("1244017", "1", "ランドサーベイ", "2400A 39501", slot="月１"),
        _row("1244017", "1", "ランドサーベイ", "2400A 39402", slot="月２"),
    ]
    entries = parse_sheet_values(values, year=2026)
    assert [e.nth for e in entries] == [0, 1]
    assert len({e.key for e in entries}) == 2


def test_hash_changes_only_when_content_changes() -> None:
    base = parse_sheet_values([HEADER, _row("1232026", "1", "水理学", "39302")], 2026)[0]
    same = parse_sheet_values([HEADER, _row("1232026", "1", "水理学", " 39302 ")], 2026)[0]
    moved = parse_sheet_values([HEADER, _row("1232026", "1", "水理学", "39303")], 2026)[0]
    updated = parse_sheet_values([HEADER, _row("1232026", "1", "水理学", "39302", updated="11/1")], 2026)[0]
    assert base.row_hash == same.row_hash
    assert base.row_hash != moved.row_hash
    # 更新日の表示だけが変わっても、内容は変わっていないので別物としない
    assert base.row_hash == updated.row_hash


def test_columns_are_found_by_name_not_position() -> None:
    """列が増えたり並びが変わったりしても、見出しの名前で探すので動く。"""
    header = ["メモ", *HEADER]
    row = ["x", *_row("1232026", "1", "水理学及び演習Ⅱ", "39302")]
    entries = parse_sheet_values([header, row], 2026)
    assert entries[0].rooms.rooms == ("39302",)


def test_missing_column_stops_the_import() -> None:
    bad = [h for h in HEADER if h != "使用教室"]
    with pytest.raises(TimetableParseError, match="使用教室"):
        parse_sheet_values([bad, ["x"] * len(bad)], 2026)


def test_missing_header_stops_the_import() -> None:
    with pytest.raises(TimetableParseError):
        parse_sheet_values([["a", "b"], ["c", "d"]], 2026)


def test_short_rows_do_not_crash() -> None:
    """末尾の空欄は API が省くので、短い行が来る。"""
    values = [HEADER, ["土木", "1232026", "1", "水理学", "先生", "4Q", "月３", "２年", "津田沼"]]
    entry = parse_sheet_values(values, 2026)[0]
    assert entry.rooms.kind == KIND_TBD and entry.restriction == "" and entry.updated_label == ""


# ---- Canvas の course_code との対応 ---------------------------------------------


@pytest.mark.parametrize(
    ("canvas", "code"),
    [
        ("nu085-1-2026-1232018", "1232018"),
        ("nu085-1-2026-11a2035", "11a2035"),
        ("nu085-1-2026-11b10002", "11b10002"),  # 8 桁のコードもある
        ("xu-08-2026-03001", None),  # 学科の連絡用コース（5 桁）は授業ではない
        ("", None),
        (None, None),
    ],
)
def test_course_code_from_canvas(canvas: str | None, code: str | None) -> None:
    assert course_code_from_canvas(canvas) == code
