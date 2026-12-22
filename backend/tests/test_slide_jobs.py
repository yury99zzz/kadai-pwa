"""スライドの変換を、同じ資料では1回だけにする（続けて開く・待ち切れずに開き直す時）。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app import slides
from app.slides import SlideConvertError, convert_to_pdf, ensure_slides


def test_同時に開いても_途中で待つのをやめても_変換は1回(tmp_path: Path) -> None:
    dest = tmp_path / "7-a.pdf"
    calls: list[int] = []

    async def make() -> None:
        calls.append(1)
        await asyncio.sleep(0.2)
        dest.write_bytes(b"%PDF")

    async def main() -> None:
        assert await ensure_slides(dest, make, wait=0.01) is False  # まだ変換中
        assert await asyncio.gather(ensure_slides(dest, make, wait=5), ensure_slides(dest, make, wait=5)) == [True, True]
        assert await ensure_slides(dest, make, wait=5) is True

    asyncio.run(main())
    assert calls == [1] and not slides._jobs


def test_聞き直しの間に失敗したら_1度だけ伝えて_次は作り直せる(tmp_path: Path) -> None:
    dest = tmp_path / "7-b.pdf"
    calls: list[int] = []

    async def make() -> None:
        calls.append(1)
        await asyncio.sleep(0.05)
        raise SlideConvertError("スライドを変換できませんでした")

    async def main() -> None:
        assert await ensure_slides(dest, make, wait=0.01) is False
        await asyncio.sleep(0.1)
        with pytest.raises(SlideConvertError):
            await ensure_slides(dest, make, wait=5)  # 覚えていた失敗を伝える（変換は始めない）
        assert calls == [1]
        with pytest.raises(SlideConvertError):
            await ensure_slides(dest, make, wait=5)  # 「もう一度」で作り直す
        assert calls == [1, 1] and not slides._failed

    asyncio.run(main())


def test_合わせ直す前の版は_置き場所に出さない(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dest = tmp_path / "out" / "7-c.pdf"
    seen: list[bool] = []

    async def fake_soffice(src: Path, out: Path) -> None:
        seen.append(dest.exists())
        out.write_bytes(src.name.encode())

    monkeypatch.setattr(slides, "_soffice_convert", fake_soffice)
    monkeypatch.setattr(slides, "align_answers", lambda src, pdf, aligned: 2)
    asyncio.run(convert_to_pdf(tmp_path / "s.pptx", dest))
    assert seen == [False, False] and dest.read_bytes() == b"s-aligned.pptx"
    assert [p.name for p in dest.parent.iterdir()] == ["7-c.pdf"]
