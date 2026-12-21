"""穴埋めスライドの「答えの箱」を、変換後の空欄の位置に合わせ直す（spec「授業資料」のスライド表示）。

授業スライドには、本文の「( 　　　 )」の空欄の上に、赤い答えを別の文字の箱で重ねたものがある。
箱の位置は PowerPoint の折り返しに合わせて置かれているが、LibreOffice で変換すると、行末の
空白（全角スペースなど）の扱いが違って折り返しがずれ、答えが空欄から外れる。

そこで、一度変換した PDF から空欄の位置を探し、答えの箱を順番に空欄の中央へ動かして、
もう一度変換する。空欄と答えの数が合わない、スライドと PDF の頁が対応しないなど、確信が
持てない時は何も動かさない（今までどおりの表示になる）。
"""

from __future__ import annotations

import logging
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pymupdf

logger = logging.getLogger(__name__)

EMU_PER_PT = 12700
_RED = 0xFF0000
# 空欄の中身として扱う空白（半角・全角・改行しない空白など）
_BLANK_CHARS = set(" \u00a0\u3000\u2002\u2003\u2009")
_MIN_BLANK_CHARS = 2
_MAX_ANSWER_TEXT = 40

_SP = re.compile(r"<p:sp>.*?</p:sp>", re.S)
_OFF = re.compile(r'<a:off x="(-?\d+)" y="(-?\d+)"/><a:ext cx="(\d+)" cy="(\d+)"/>')
_TEXT = re.compile(r"<a:t>([^<]*)</a:t>")
_SLIDE_NAME = re.compile(r"ppt/slides/slide(\d+)\.xml$")


@dataclass(frozen=True)
class Answer:
    """スライドの XML の中の、答えの箱 1 つ。"""

    start: int  # xfrm（位置と大きさ）の XML 内の開始位置
    end: int
    x: int
    y: int
    cx: int
    cy: int
    text: str


@dataclass(frozen=True)
class Blank:
    """PDF の中の空欄 1 つ。座標は PDF のポイント。"""

    cx: float
    cy: float


def find_answers(xml: str) -> list[Answer]:
    """赤い文字・折り返しなしの短い箱（答えの箱）を、見つけた順に返す。"""
    out: list[Answer] = []
    for sp in _SP.finditer(xml):
        body = sp.group(0)
        if 'wrap="none"' not in body or 'srgbClr val="FF0000"' not in body:
            continue
        text = "".join(_TEXT.findall(body)).strip()
        if not text or len(text) > _MAX_ANSWER_TEXT:
            continue
        off = _OFF.search(body)
        if off is None:
            continue
        x, y, cx, cy = (int(v) for v in off.groups())
        out.append(Answer(sp.start() + off.start(), sp.start() + off.end(), x, y, cx, cy, text))
    return out


def reading_order(answers: list[Answer]) -> list[Answer]:
    """上から下、左から右。箱の高さの半分以内の違いは同じ行とみなす。"""
    ordered = sorted(answers, key=lambda a: (a.y, a.x))
    rows: list[list[Answer]] = []
    for a in ordered:
        if rows and abs((a.y + a.cy / 2) - (rows[-1][0].y + rows[-1][0].cy / 2)) <= a.cy / 2:
            rows[-1].append(a)
        else:
            rows.append([a])
    return [a for row in rows for a in sorted(row, key=lambda a: a.x)]


def find_blanks(page: pymupdf.Page) -> list[Blank]:
    """黒い文字の中の「( 空白 )」を、文章の順に返す。赤い文字（答え自体）は読み飛ばす。"""
    blanks: list[Blank] = []
    for block in page.get_text("rawdict")["blocks"]:
        if block.get("type") != 0:
            continue
        # 行をまたぐ空欄にも備え、ブロックの文字を続けて見る
        pending: tuple[float, float, int] | None = None  # 開き括弧の（右端、行の中央、空白の数）
        for line in block["lines"]:
            lx0, ly0, lx1, ly1 = line["bbox"]
            line_cy = (ly0 + ly1) / 2
            for span in line["spans"]:
                if span.get("color") == _RED:
                    continue
                for ch in span["chars"]:
                    c = ch["c"]
                    x0, _y0, x1, _y1 = ch["bbox"]
                    if c == "(":
                        pending = (x1, line_cy, 0)
                    elif pending is not None and c in _BLANK_CHARS:
                        pending = (pending[0], pending[1], pending[2] + 1)
                    elif pending is not None and c == ")":
                        if pending[2] >= _MIN_BLANK_CHARS:
                            blanks.append(Blank((pending[0] + x0) / 2, pending[1]))
                        pending = None
                    else:
                        pending = None
            # 行末まで空白だけなら、次の行に続く空欄。空欄の中央は、この行の中だけで決める
            if pending is not None and pending[2] >= _MIN_BLANK_CHARS:
                blanks.append(Blank((pending[0] + lx1) / 2, pending[1]))
                pending = None
            elif pending is not None:
                pending = None
    return blanks


def visible_slide_numbers(zf: zipfile.ZipFile) -> list[int]:
    """スライドの番号（ファイル名の数字）を、スライドショーの順に。非表示のスライドは除く。"""
    pres = zf.read("ppt/presentation.xml").decode("utf8")
    rels = zf.read("ppt/_rels/presentation.xml.rels").decode("utf8")
    targets: dict[str, str] = {}
    for m in re.finditer(r"<Relationship\b[^>]*>", rels):
        tag = m.group(0)
        rid = re.search(r'Id="([^"]+)"', tag)
        tgt = re.search(r'Target="([^"]+)"', tag)
        if rid and tgt:
            targets[rid.group(1)] = tgt.group(1)
    out: list[int] = []
    for rid in re.findall(r"<p:sldId\b[^>]*r:id=\"([^\"]+)\"", pres):
        n = _SLIDE_NAME.search("ppt/" + targets.get(rid, "").lstrip("/").removeprefix("ppt/"))
        if n is None:
            continue
        xml = zf.read(f"ppt/slides/slide{n.group(1)}.xml").decode("utf8", "ignore")
        if re.search(r"<p:sld\b[^>]*\bshow=\"0\"", xml[:2000]):
            continue
        out.append(int(n.group(1)))
    return out


def align_answers(pptx: Path, pdf: Path, out_pptx: Path) -> int:
    """答えの箱を空欄の中央へ動かした pptx を out_pptx に書く。動かした箱の数を返す（0 なら書かない）。"""
    moved = 0
    with zipfile.ZipFile(pptx) as zin, pymupdf.open(pdf) as doc:
        numbers = visible_slide_numbers(zin)
        if len(numbers) != len(doc):
            logger.info("スライドの数と PDF の頁の数が合わないので、答えの位置は動かさない: %s / %s", len(numbers), len(doc))
            return 0
        page_width = doc[0].rect.width
        slide_cx = _slide_width_emu(zin)
        if slide_cx is None or page_width <= 0:
            return 0
        scale = slide_cx / page_width  # PDF のポイント → EMU
        fixed: dict[str, str] = {}
        for page, num in zip(doc, numbers, strict=True):
            name = f"ppt/slides/slide{num}.xml"
            xml = zin.read(name).decode("utf8")
            answers = reading_order(find_answers(xml))
            if not answers:
                continue
            blanks = find_blanks(page)
            if len(blanks) != len(answers):
                logger.info("空欄と答えの数が合わないので動かさない: slide%s 空欄%s 答え%s", num, len(blanks), len(answers))
                continue
            edits: list[tuple[int, int, str]] = []
            for a, b in zip(answers, blanks, strict=True):
                nx = round(b.cx * scale - a.cx / 2)
                ny = round(b.cy * scale - a.cy / 2)
                edits.append((a.start, a.end, f'<a:off x="{nx}" y="{ny}"/><a:ext cx="{a.cx}" cy="{a.cy}"/>'))
            for start, end, new in sorted(edits, reverse=True):
                xml = xml[:start] + new + xml[end:]
            fixed[name] = xml
            moved += len(answers)
        if not fixed:
            return 0
        with zipfile.ZipFile(out_pptx, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = fixed[item.filename].encode("utf8") if item.filename in fixed else zin.read(item.filename)
                zout.writestr(item, data)
    return moved


def _slide_width_emu(zf: zipfile.ZipFile) -> int | None:
    m = re.search(r"<p:sldSz\b[^>]*\bcx=\"(\d+)\"", zf.read("ppt/presentation.xml").decode("utf8"))
    return int(m.group(1)) if m else None
