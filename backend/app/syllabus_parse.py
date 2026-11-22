"""Campusmate「シラバス参照」の詳細ページ（HTML）を、項目ごとの本文に直す。ネットワークにも DB にも触らない。

ページの作りは、見出しと値が並ぶ表（table.syllabus_detail）が 2 つ:
  1 つ目: 開講年度 / 授業コード / 学期 / 時間割 / 科目名 / 科目名（英字）/ 担当者 / 学部・学科等 / 学年 / 単位数
  2 つ目: 「見出し | 区切り | 内容」の行が並ぶ。内容は入れ子の表を含む。
          授業の目的と概要 / 位置づけと水準 / 到達目標 / 成績評価方法 / 履修上の注意 / 利用システム /
          事前学修と事後学修及び授業内容（第N回の表）/ 教科書・参考書（表）/ 教員連絡先 など
想定外の見出しは extra に残す（完全な複製のため、捨てない）。
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field

from bs4 import BeautifulSoup, NavigableString, Tag

_BLOCK = {"p", "div", "tr", "table", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "dd", "dt", "blockquote"}
_WEEKDAYS = "月火水木金土日"
_SLOT_RE = re.compile(r"第(\d)クォーター\s*([月火水木金土日])曜日\s*(\d)時限")
_HALF_SLOT_RE = re.compile(r"(前学期|後学期|前期|後期|通年)[^月火水木金土日]*([月火水木金土日])曜日\s*(\d)時限")

# 見出し（空白を除いたもの）→ SyllabusCourse の列
_SECTION_FIELDS = {
    "授業の目的と概要": "purpose",
    "授業科目の教育課程内の位置づけと水準": "position",
    "到達目標": "goals",
    "成績評価方法": "grading",
    "履修上の注意・学修上の助言": "notes",
    "教員連絡先": "contact",
}
_HEADER_FIELDS = {
    "開講年度": "year",
    "授業コード": "code",
    "学期": "term_text",
    "時間割": "slots_text",
    "科目名": "name",
    "科目名（英字）": "name_en",
    "担当者": "teachers",
    "学部・学科等": "dept",
    "学年": "grade",
    "単位数": "credits",
}


class SyllabusParseError(ValueError):
    pass


@dataclass
class ParsedSyllabus:
    year: int
    code: str
    name: str = ""
    name_en: str = ""
    teachers: str = ""
    dept: str = ""
    grade: str = ""
    credits: str = ""
    term_text: str = ""
    slots_text: str = ""
    slot_keys: str = ""
    quarters: str = ""
    purpose: str = ""
    position: str = ""
    goals: str = ""
    grading: str = ""
    notes: str = ""
    plan: list[dict[str, str]] = field(default_factory=list)
    textbooks: list[dict[str, str]] = field(default_factory=list)
    references: list[dict[str, str]] = field(default_factory=list)
    contact: str = ""
    extra: dict[str, str] = field(default_factory=dict)
    list_text: str = ""

    def columns(self) -> dict[str, object]:
        """SyllabusCourse の列に入れる値。"""
        return {
            "year": self.year, "code": self.code, "name": self.name, "name_en": self.name_en,
            "teachers": self.teachers, "dept": self.dept, "grade": self.grade, "credits": self.credits,
            "term_text": self.term_text, "slots_text": self.slots_text, "slot_keys": self.slot_keys,
            "quarters": self.quarters, "purpose": self.purpose, "position": self.position,
            "goals": self.goals, "grading": self.grading, "notes": self.notes,
            "plan_json": json.dumps(self.plan, ensure_ascii=False),
            "textbooks_json": json.dumps(self.textbooks, ensure_ascii=False),
            "references_json": json.dumps(self.references, ensure_ascii=False),
            "contact": self.contact,
            "extra_json": json.dumps(self.extra, ensure_ascii=False),
            "list_text": self.list_text,
        }


# ---- 文字 -------------------------------------------------------------------


def text_of(node: Tag | NavigableString) -> str:
    """見た目どおりの改行で本文を取る。<br> と段落・表の行で改行し、行内の空白はそろえる。"""
    parts: list[str] = []

    def walk(n: Tag | NavigableString) -> None:
        if isinstance(n, NavigableString):
            if n.parent is not None and n.parent.name in ("script", "style"):
                return
            parts.append(str(n))
            return
        if n.name == "br":
            parts.append("\n")
            return
        block = n.name in _BLOCK
        if block:
            parts.append("\n")
        for c in n.children:
            walk(c)
        if block:
            parts.append("\n")

    walk(node)
    raw = "".join(parts).replace("\xa0", " ")
    lines = [re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in raw.split("\n")]
    out: list[str] = []
    for ln in lines:
        if ln or (out and out[-1]):
            out.append(ln)
    return "\n".join(out).strip()


def one_line(text: str) -> str:
    return " ".join(text.split())


def _label_key(text: str) -> str:
    return re.sub(r"\s+", "", text)


# ---- 時間割の印 --------------------------------------------------------------


def slot_keys_of(slot_lines: list[str]) -> tuple[str, str]:
    """時間割の行から、絞り込み用の印（"|3火1|3火2|"）と、開かれるQ（"3"）を作る。"""
    keys: list[str] = []
    quarters: set[str] = set()
    for line in slot_lines:
        t = unicodedata.normalize("NFKC", line)
        for m in _SLOT_RE.finditer(t):
            keys.append(f"{m.group(1)}{m.group(2)}{m.group(3)}")
            quarters.add(m.group(1))
        for m in _HALF_SLOT_RE.finditer(t):
            qs = {"前学期": "12", "前期": "12", "後学期": "34", "後期": "34", "通年": "1234"}[m.group(1)]
            for q in qs:
                keys.append(f"{q}{m.group(2)}{m.group(3)}")
                quarters.add(q)
    keys = list(dict.fromkeys(keys))
    return ("|" + "|".join(keys) + "|" if keys else ""), "".join(sorted(quarters))


def quarters_of_term(term: str) -> set[str]:
    t = unicodedata.normalize("NFKC", term)
    out = set(re.findall(r"第(\d)クォーター", t))
    for key, qs in (("前学期", "12"), ("前期", "12"), ("後学期", "34"), ("後期", "34"), ("通年", "1234")):
        if key in t:
            out.update(qs)
    return out


# ---- 表 ---------------------------------------------------------------------


def _rows(table: Tag) -> list[Tag]:
    return [tr for tr in table.find_all("tr") if tr.find_parent("table") is table]


def _cells(tr: Tag) -> list[Tag]:
    return tr.find_all(["td", "th"], recursive=False)


def _parse_plan(content: Tag) -> list[dict[str, str]]:
    """「第N回 | 担当 | 内容」の行を、回ごとに取る。表が無ければ空。"""
    plan: list[dict[str, str]] = []
    for tr in content.find_all("tr"):
        cells = _cells(tr)
        if len(cells) < 2 or tr.find("table"):
            continue
        no = one_line(text_of(cells[0]))
        if not re.match(r"^第\s*\d+\s*回", no) and not re.match(r"^\d+$", no):
            continue
        plan.append(
            {
                "no": no,
                "teacher": one_line(text_of(cells[1])) if len(cells) >= 3 else "",
                "body": text_of(cells[-1]),
            }
        )
    return plan


def _parse_books(content: Tag) -> list[dict[str, str]]:
    """教科書・参考書の表。1 行目が「No タイトル 出版社 …」の見出し。書名は空でない行だけ。"""
    books: list[dict[str, str]] = []
    header: list[str] | None = None
    for tr in content.find_all("tr"):
        cells = _cells(tr)
        if not cells or tr.find("table"):
            continue
        vals = [one_line(text_of(c)) for c in cells]
        if header is None and "タイトル" in vals:
            header = vals
            continue
        if header is None or not any(vals):
            continue
        book = {h: v for h, v in zip(header, vals) if h and v and h != "No"}
        no = vals[header.index("No")] if "No" in header else ""
        if book:
            if no:
                book = {"No": no, **book}
            books.append(book)
    return books


# ---- 本体 -------------------------------------------------------------------


def parse_syllabus_html(html: str, *, list_cells: list[str] | None = None) -> ParsedSyllabus:
    """詳細ページの HTML（保存した外側の表）を解析する。年度・授業コードが読めなければ SyllabusParseError。"""
    soup = BeautifulSoup(html, "html.parser")
    tables = soup.find_all("table", class_="syllabus_detail")
    if not tables:
        raise SyllabusParseError("syllabus_detail の表が無い（ログイン画面かエラー画面の可能性）")

    head: dict[str, str] = {}
    for tr in _rows(tables[0]):
        cells = _cells(tr)
        if len(cells) < 2:
            continue
        label = _label_key(text_of(cells[0]))
        if label in _HEADER_FIELDS:
            head[_HEADER_FIELDS[label]] = text_of(cells[-1])

    try:
        year = int(unicodedata.normalize("NFKC", head.get("year", "")).strip())
    except ValueError:
        raise SyllabusParseError("開講年度を読めない") from None
    code = unicodedata.normalize("NFKC", head.get("code", "")).strip().lower()
    # 7〜8 桁。卒業研究などは「1234001_01」のように枝番がつく
    if not re.fullmatch(r"[0-9a-z]{7,8}(_\d{2,3})?", code):
        raise SyllabusParseError(f"授業コードを読めない: {code!r}")

    slot_lines = [ln for ln in head.get("slots_text", "").split("\n") if ln.strip()]
    keys, quarters = slot_keys_of(slot_lines or ([list_cells[3]] if list_cells and len(list_cells) > 3 else []))
    if not quarters:
        quarters = "".join(sorted(quarters_of_term(head.get("term_text", ""))))

    p = ParsedSyllabus(
        year=year,
        code=code,
        name=one_line(head.get("name", "")),
        name_en=one_line(head.get("name_en", "")),
        teachers="、".join(one_line(ln) for ln in head.get("teachers", "").split("\n") if ln.strip()),
        dept=one_line(head.get("dept", "")),
        grade=one_line(head.get("grade", "")),
        credits=one_line(head.get("credits", "")),
        term_text=one_line(head.get("term_text", "")),
        slots_text=" / ".join(one_line(ln) for ln in slot_lines),
        slot_keys=keys,
        quarters=quarters,
        list_text=one_line(list_cells[3]) if list_cells and len(list_cells) > 3 else "",
    )

    body = tables[1] if len(tables) > 1 else None
    if body is not None:
        for tr in _rows(body):
            cells = _cells(tr)
            if len(cells) < 3:
                continue
            label = _label_key(text_of(cells[0]))
            if not label:
                continue
            content = cells[-1]
            if "授業内容" in label or "事前学修" in label:
                plan = _parse_plan(content)
                if plan:
                    p.plan = plan
                else:
                    t = text_of(content)
                    if t:
                        p.extra[one_line(text_of(cells[0]))] = t
            elif label in ("教科書", "参考書"):
                books = _parse_books(content)
                if books:
                    (p.textbooks if label == "教科書" else p.references).extend(books)
                else:
                    t = text_of(content)
                    if t:
                        p.extra[label] = t
            elif label in _SECTION_FIELDS:
                setattr(p, _SECTION_FIELDS[label], text_of(content))
            else:
                t = text_of(content)
                if t:
                    p.extra[one_line(text_of(cells[0]))] = t

    # 教科書・参考書が見出しの行ではなく、離れた表として並ぶ版への備え（syllkmok で No/タイトル の表）
    if not p.textbooks and not p.references:
        found = [t for t in soup.find_all("table", class_="syllkmok") if "タイトル" in t.get_text()]
        for i, t in enumerate(found[:2]):
            (p.textbooks if i == 0 else p.references).extend(_parse_books(t))
    return p
