"""穴埋めスライドの答えの箱を、変換後の空欄に合わせ直す。"""

from __future__ import annotations

import zipfile
from pathlib import Path

import pymupdf

from app import slide_align as sa

RED = "FF0000"


def _box(x: int, y: int, text: str, red: bool = True, wrap: str = 'wrap="none"') -> str:
    color = f'<a:solidFill><a:srgbClr val="{RED if red else "000000"}"/></a:solidFill>'
    return (
        f'<p:sp><p:spPr><a:xfrm><a:off x="{x}" y="{y}"/><a:ext cx="1000000" cy="500000"/></a:xfrm></p:spPr>'
        f'<p:txBody><a:bodyPr {wrap}/><a:p><a:r><a:rPr>{color}</a:rPr><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>'
    )


def test_答えの箱だけを見つける() -> None:
    xml = (
        _box(10, 10, "sun")
        + _box(20, 20, "本文の続きの長い長い長い長い長い長い長い長い長い長い長い長い長い長い文章です", wrap="")
        + _box(30, 30, "black", red=False)
        + _box(40, 40, "x" * 41)
    )
    assert [a.text for a in sa.find_answers(xml)] == ["sun"]


def test_答えは上から下_左から右の順に並べる() -> None:
    xml = _box(900, 3000000, "c") + _box(100, 3100000, "b") + _box(500, 100000, "a") + _box(100, 6000000, "d")
    assert [a.text for a in sa.reading_order(sa.find_answers(xml))] == ["a", "b", "c", "d"]


def _pdf(path: Path, lines: list[str], red_at: tuple[float, float] | None = None) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=960, height=540)
    y = 80
    for line in lines:
        page.insert_text((60, y), line, fontsize=24, fontname="helv")
        y += 40
    if red_at:
        page.insert_text(red_at, "answer", fontsize=24, fontname="hebo", color=(1, 0, 0))
    doc.save(path)
    doc.close()


def test_空欄の中央を文章の順に返し_赤い文字や短い括弧は無視する(tmp_path: Path) -> None:
    pdf = tmp_path / "a.pdf"
    _pdf(pdf, ["Venus is the (               ) of it (P1).", "and (        ) Mars."], red_at=(70, 200))
    with pymupdf.open(pdf) as doc:
        blanks = sa.find_blanks(doc[0])
    assert len(blanks) == 2
    assert blanks[0].cy < blanks[1].cy
    assert 60 < blanks[0].cx < 400


def _pptx(path: Path, answer_xml: str, slides: int = 1, hidden: tuple[int, ...] = ()) -> None:
    ids = "".join(f'<p:sldId id="{256 + i}" r:id="rId{i + 1}"/>' for i in range(slides))
    rels = "".join(
        f'<Relationship Id="rId{i + 1}" Type="x" Target="slides/slide{i + 1}.xml"/>' for i in range(slides)
    )
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("ppt/presentation.xml", f'<p:presentation><p:sldIdLst>{ids}</p:sldIdLst><p:sldSz cx="9600000" cy="5400000"/></p:presentation>')
        z.writestr("ppt/_rels/presentation.xml.rels", f"<Relationships>{rels}</Relationships>")
        for i in range(slides):
            show = ' show="0"' if (i + 1) in hidden else ""
            z.writestr(f"ppt/slides/slide{i + 1}.xml", f"<p:sld{show}><p:cSld><p:spTree>{answer_xml}</p:spTree></p:cSld></p:sld>")


def test_答えの箱を空欄の中央へ動かす(tmp_path: Path) -> None:
    pdf = tmp_path / "a.pdf"
    _pdf(pdf, ["Venus is the (               ) of it."])
    pptx = tmp_path / "a.pptx"
    _pptx(pptx, _box(0, 0, "sun"))
    out = tmp_path / "out.pptx"
    assert sa.align_answers(pptx, pdf, out) == 1
    with zipfile.ZipFile(out) as z:
        xml = z.read("ppt/slides/slide1.xml").decode()
    moved = sa.find_answers(xml)[0]
    with pymupdf.open(pdf) as doc:
        blank = sa.find_blanks(doc[0])[0]
    scale = 9600000 / 960  # 1 ポイント = 10000 EMU（この試験用のスライドの幅）
    assert abs((moved.x + moved.cx / 2) - blank.cx * scale) < 2
    assert abs((moved.y + moved.cy / 2) - blank.cy * scale) < 2


def test_数が合わない時と_頁が対応しない時は動かさない(tmp_path: Path) -> None:
    pdf = tmp_path / "a.pdf"
    _pdf(pdf, ["Venus is the (               ) of it."])
    out = tmp_path / "out.pptx"
    pptx = tmp_path / "two.pptx"
    _pptx(pptx, _box(0, 0, "sun") + _box(0, 100, "moon"))  # 答え2 空欄1
    assert sa.align_answers(pptx, pdf, out) == 0 and not out.exists()
    pptx2 = tmp_path / "pages.pptx"
    _pptx(pptx2, _box(0, 0, "sun"), slides=2)  # スライド2 頁1
    assert sa.align_answers(pptx2, pdf, out) == 0 and not out.exists()


def test_非表示のスライドは頁に数えない(tmp_path: Path) -> None:
    pdf = tmp_path / "a.pdf"
    _pdf(pdf, ["Venus is the (               ) of it."])
    pptx = tmp_path / "h.pptx"
    _pptx(pptx, _box(0, 0, "sun"), slides=2, hidden=(1,))
    with zipfile.ZipFile(pptx) as z:
        assert sa.visible_slide_numbers(z) == [2]
    out = tmp_path / "out.pptx"
    assert sa.align_answers(pptx, pdf, out) == 1
