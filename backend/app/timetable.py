"""学部時間割（Google スプレッドシート）の解析。ネットワークにも DB にも触らない純粋な関数だけ。

シートの列: 学科 / 講義コード / 時間割連番 / 授業名 / 時間割担当教員 / 開講期間 / 曜日時限 /
設置学年 / キャンパス / 使用教室 / コース・履修制限 / 更新日。

講義コードは Canvas の course_code の末尾（例 nu085-1-2026-1232018 の 1232018）と一致する。
使用教室は教室コード（39301 など）の並びで、決め方は次の 5 種類:
  - 単一            39301                    → 教室が 1 つに決まる
  - クォーター別     1Q 39508 2Q 37803 ...     → クォーターごとに 1 つ以上
  - 複数（候補）     53101 53102              → 班などで分かれる。どれかは本人にしか決まらない
  - オンライン       オンライン
  - 未定             別途案内 / 別途指示 / 調整中 / 空欄
教室コードは「先頭 2 桁 = 号館、下 3 桁 = 教室」。表示は 39301 → 39号館301、04104 → 4号館104。
2400A のような英字つきは意味が分からないので、そのまま出す。
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field

# 講義コード。数字 7 桁のほか、教職科目の 11a1001 や 8 桁の 11b10002 のように英字が入るものがある
COURSE_CODE_RE = re.compile(r"^[0-9a-z]{7,8}$")
_ROOM_NUMERIC_RE = re.compile(r"^\d{5}$")
_ROOM_SPECIAL_RE = re.compile(r"^\d{4}[A-Z]$")
_QUARTER_SPLIT_RE = re.compile(r"(?<![0-9A-Za-z])([1-4])Q(?![0-9A-Za-z])")
_SLOT_RE = re.compile(r"^([月火水木金土日])([1-7])$")

# 授業時間（令和 8 年度「授業時間割の見方」。1 時限 100 分）。7 限はシートに現れない
PERIOD_TIMES: dict[int, tuple[str, str]] = {
    1: ("9:00", "10:40"),
    2: ("10:55", "12:35"),
    3: ("13:25", "15:05"),
    4: ("15:20", "17:00"),
    5: ("17:15", "18:55"),
    6: ("19:05", "20:45"),
}
WEEKDAYS = ("月", "火", "水", "木", "金", "土")

KIND_SINGLE = "single"
KIND_MULTI = "multi"
KIND_PER_QUARTER = "per_quarter"
KIND_ONLINE = "online"
KIND_TBD = "tbd"  # 別途案内 / 別途指示 / 調整中 / 空欄 / 読めない表記

ROOM_KINDS = (KIND_SINGLE, KIND_MULTI, KIND_PER_QUARTER, KIND_ONLINE, KIND_TBD)

REQUIRED_HEADERS = {
    "dept": "学科",
    "code": "講義コード",
    "seq": "時間割連番",
    "name": "授業名",
    "teachers": "時間割担当教員",
    "period": "開講期間",
    "slot": "曜日時限",
    "grade": "設置学年",
    "campus": "キャンパス",
    "rooms": "使用教室",
    "restriction": "コース・履修制限",
    "updated": "更新日",
}


class TimetableParseError(ValueError):
    """シートの形が想定と違う（列が見つからないなど）。取り込みは止めて運営者に知らせる。"""


def norm(text: str | None) -> str:
    """NFKC で全角を半角にし、前後の空白を落とす（改行は残す）。コード・教室・期間・曜日時限用。"""
    return unicodedata.normalize("NFKC", text or "").strip()


def plain(text: str | None) -> str:
    """表示する文字（授業名・教員名など）は変えずに、前後の空白と改行だけ整える。

    NFKC を通すと「Ⅱ」が「II」に変わり、Canvas の科目名と合わなくなる。
    """
    return " ".join((text or "").split())


# ---- 使用教室 ----------------------------------------------------------------


def is_room_code(token: str) -> bool:
    return bool(_ROOM_NUMERIC_RE.match(token) or _ROOM_SPECIAL_RE.match(token))


def room_label(code: str) -> str:
    """教室コードを表示用にする。39301 → 39号館301、04104 → 4号館104。

    5 桁の数字以外（2400A など）は意味が分からないので、そのまま返す。
    """
    if _ROOM_NUMERIC_RE.match(code):
        return f"{int(code[:2])}号館{code[2:]}"
    return code


@dataclass(frozen=True)
class RoomSpec:
    """使用教室の解析結果。rooms は教室コード（表示用ではない）。"""

    kind: str
    # single / multi: 全部。per_quarter では全クォーターの和集合（重複なし・順序保持）
    rooms: tuple[str, ...] = ()
    # per_quarter: {クォーター: 教室コード}
    by_quarter: tuple[tuple[int, tuple[str, ...]], ...] = ()
    # online / tbd: 画面に出す文言（オンライン / 別途案内 など）
    text: str = ""

    def rooms_for(self, quarter: int | None) -> tuple[str, ...]:
        """そのクォーターの教室。クォーター別でなければ全部。該当がなければ全部。"""
        if self.kind == KIND_PER_QUARTER and quarter is not None:
            for q, rooms in self.by_quarter:
                if q == quarter:
                    return rooms
        return self.rooms

    @classmethod
    def from_json(cls, raw: str) -> RoomSpec:
        d = json.loads(raw)
        return cls(
            kind=d["kind"],
            rooms=tuple(d.get("rooms", [])),
            by_quarter=tuple((int(q), tuple(r)) for q, r in sorted(d.get("by_quarter", {}).items())),
            text=d.get("text", ""),
        )

    def to_json(self) -> str:
        return json.dumps(
            {
                "kind": self.kind,
                "rooms": list(self.rooms),
                "by_quarter": {str(q): list(r) for q, r in self.by_quarter},
                "text": self.text,
            },
            ensure_ascii=False,
            sort_keys=True,
        )


def _dedupe(items: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(items))


def parse_rooms(raw: str | None) -> RoomSpec:
    """シートの「使用教室」を解析する。"""
    text = norm(raw)
    if not text:
        return RoomSpec(kind=KIND_TBD, text="")

    parts = _QUARTER_SPLIT_RE.split(text)
    # re.split は [前置き, "1", "39508", "2", "39508"…] になる。前置きが空で Q が並ぶ形だけをクォーター別とする
    if len(parts) >= 3 and not parts[0].strip():
        by_quarter: list[tuple[int, tuple[str, ...]]] = []
        everything: list[str] = []
        for i in range(1, len(parts), 2):
            tokens = [t for t in parts[i + 1].split() if is_room_code(t)]
            by_quarter.append((int(parts[i]), _dedupe(tokens)))
            everything.extend(tokens)
        if everything:
            return RoomSpec(
                kind=KIND_PER_QUARTER, rooms=_dedupe(everything), by_quarter=tuple(by_quarter)
            )

    tokens = text.split()
    rooms = [t for t in tokens if is_room_code(t)]
    if rooms and len(rooms) == len(tokens):
        unique = _dedupe(rooms)
        return RoomSpec(kind=KIND_SINGLE if len(unique) == 1 else KIND_MULTI, rooms=unique)
    if "オンライン" in text and not rooms:
        return RoomSpec(kind=KIND_ONLINE, text="オンライン")
    # 別途案内 / 別途指示 / 調整中 / 読めない表記。原文をそのまま出す
    return RoomSpec(kind=KIND_TBD, text=text.replace("\n", " "))


def display_rooms(spec: RoomSpec, quarter: int | None = None) -> str:
    """画面と通知に出す教室の文言。複数は「A または B」。クォーター別は quarter があればその分だけ。"""
    if spec.kind in (KIND_ONLINE, KIND_TBD):
        return spec.text or "未定"
    if spec.kind == KIND_PER_QUARTER and quarter is None:
        return " / ".join(
            f"{q}Q {' または '.join(room_label(r) for r in rooms)}" for q, rooms in spec.by_quarter
        )
    rooms = spec.rooms_for(quarter)
    return " または ".join(room_label(r) for r in rooms)


def is_room_certain(spec: RoomSpec, quarter: int | None = None) -> bool:
    """教室が 1 つに決まるか。複数（候補）・未定は False。"""
    if spec.kind == KIND_ONLINE:
        return True
    if spec.kind == KIND_TBD:
        return False
    return len(spec.rooms_for(quarter)) == 1


# ---- 開講期間・曜日時限 --------------------------------------------------------


@dataclass(frozen=True)
class PeriodSpec:
    text: str  # 正規化した原文（4Q / 前学期 / 通年 / 前学期集中 …）
    quarter: int | None  # 1〜4。Q 単位でなければ None
    half: str | None  # 前 / 後 / 通年。取れなければ None
    intensive: bool  # 集中講義


def parse_period(raw: str | None) -> PeriodSpec:
    text = norm(raw).replace("\n", " ")
    m = re.fullmatch(r"([1-4])Q", text)
    if m:
        q = int(m.group(1))
        return PeriodSpec(text, q, "前" if q in (1, 2) else "後", False)
    intensive = "集中" in text
    if text.startswith("前学期"):
        return PeriodSpec(text, None, "前", intensive)
    if text.startswith("後学期"):
        return PeriodSpec(text, None, "後", intensive)
    if text.startswith("通年"):
        return PeriodSpec(text, None, "通年", intensive)
    return PeriodSpec(text, None, None, intensive)


def parse_slot(raw: str | None) -> tuple[str, int] | None:
    """「水3」→ ("水", 3)。「その他」など曜日時限で表せないものは None。"""
    m = _SLOT_RE.match(norm(raw))
    return (m.group(1), int(m.group(2))) if m else None


def parse_grade(raw: str | None) -> int | None:
    m = re.match(r"(\d)年", norm(raw))
    return int(m.group(1)) if m else None


# ---- 1 行 --------------------------------------------------------------------


@dataclass(frozen=True)
class TimetableEntry:
    year: int
    code: str
    seq: int
    nth: int  # 同じ (講義コード, 連番) が複数行あるときの何番目か（0 から）
    dept: str
    name: str
    teachers: str
    period: PeriodSpec
    slot_text: str
    slot: tuple[str, int] | None
    grade: int | None
    campus: str
    rooms_raw: str
    rooms: RoomSpec
    restriction: str
    updated_label: str
    row_hash: str = field(default="", compare=False)

    @property
    def key(self) -> tuple[int, str, int, int]:
        return (self.year, self.code, self.seq, self.nth)


def _hash_entry(parts: list[str]) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def parse_sheet_values(values: list[list[str]], year: int) -> list[TimetableEntry]:
    """Sheets API の values（行の配列）を、時間割の行に直す。

    見出し行は「講義コード」を含む最初の行。列の位置は見出しの名前で探すので、
    列が増えても並びが変わっても動く。必要な列が無ければ TimetableParseError。
    データ行でないもの（講義コードが 7 桁でない行や空行）は黙って飛ばす。
    """
    header_idx = None
    for i, row in enumerate(values):
        if any(norm(c).replace("\n", "") == "講義コード" for c in row):
            header_idx = i
            break
    if header_idx is None:
        raise TimetableParseError("見出し行（講義コード）が見つからない")

    names = [norm(c).replace("\n", "") for c in values[header_idx]]
    missing = [title for title in REQUIRED_HEADERS.values() if title not in names]
    if missing:
        raise TimetableParseError("列が見つからない: " + "、".join(missing))
    index: dict[str, int] = {key: names.index(title) for key, title in REQUIRED_HEADERS.items()}

    entries: list[TimetableEntry] = []
    seen: dict[tuple[str, int], int] = {}
    for row in values[header_idx + 1 :]:

        def cell(key: str, _row: list[str] = row) -> str:
            i = index[key]
            return _row[i] if i < len(_row) else ""

        code = norm(cell("code")).lower()
        if not COURSE_CODE_RE.match(code):
            continue
        seq_text = norm(cell("seq"))
        if not seq_text.isdigit():
            continue
        seq = int(seq_text)
        nth = seen.get((code, seq), 0)
        seen[(code, seq)] = nth + 1

        rooms_raw = cell("rooms")
        slot_text = norm(cell("slot"))
        period = parse_period(cell("period"))
        rooms = parse_rooms(rooms_raw)
        fields = [
            plain(cell("dept")),
            code,
            str(seq),
            plain(cell("name")),
            plain(cell("teachers")),
            period.text,
            slot_text,
            norm(cell("grade")),
            plain(cell("campus")),
            rooms.to_json(),
            plain(cell("restriction")),
        ]
        entries.append(
            TimetableEntry(
                year=year,
                code=code,
                seq=seq,
                nth=nth,
                dept=fields[0],
                name=fields[3],
                teachers=fields[4],
                period=period,
                slot_text=slot_text,
                slot=parse_slot(slot_text),
                grade=parse_grade(cell("grade")),
                campus=fields[8],
                rooms_raw=norm(rooms_raw),
                rooms=rooms,
                restriction=fields[10],
                updated_label=norm(cell("updated")),
                row_hash=_hash_entry(fields),
            )
        )
    return entries


def course_code_from_canvas(canvas_course_code: str | None) -> str | None:
    """Canvas の course_code（nu085-1-2026-1232018）の末尾から講義コードを取る。取れなければ None。"""
    if not canvas_course_code:
        return None
    tail = canvas_course_code.strip().rsplit("-", 1)[-1].lower()
    return tail if COURSE_CODE_RE.match(tail) else None
