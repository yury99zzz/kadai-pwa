"""授業資料 PDF の「白い目隠しブロック」を削除する（spec「授業資料」の解答表示版）。

先生が白い四角（赤枠つき）を上に重ねて空欄に見せている PDF から、そのブロックだけを取り除く。
下の文字や図は元から PDF に残っているので、削除すればそのまま見える。手元のツール
（unblock_pdf.py）と同じ処理で、PDF の描画命令から「白で塗りつぶす四角 → 色つきの枠線」の
ペアだけを探して消す。

できないこと：ブロックの下に何も入っていない場合、ページ全体が画像のPDF（スキャン等）、
枠線が赤以外の場合。その時は 0 個と数え、呼び出し側が「解答表示版なし」にする。
"""

from __future__ import annotations

import re
from pathlib import Path

try:
    import pymupdf
except ImportError:  # 古いバージョン
    import fitz as pymupdf  # type: ignore[no-redef]

# ブロックの枠線の色（RGB 0〜1）。大学の資料は赤
DEFAULT_STROKE = "1 0 0"

# 見つけ方を直したら上げる。上げると、処理済みの資料も次の5分で作り直される（jobs/unblock.py）
ALGORITHM_VERSION = 2

_NUM = r"-?[\d.]+"
_RECT = _NUM + r"(?:\s+" + _NUM + r"){3}\s+re\s+"
# 直線（m・l）と曲線（c）をつないだ自由な形。第8回のように、2行にまたがる枠は曲線を含む
_PATH = r"(?:(?:" + _NUM + r"\s+){2}[ml]\s+|(?:" + _NUM + r"\s+){6}c\s+)+h\s+"
_SHAPE = r"(?:" + _RECT + r"|" + _PATH + r")"


from .config import Settings

SUFFIX = "_解答表示"


class PdfUnblockError(Exception):
    """処理できない PDF（壊れている・パスワード付き）。"""


def build_pattern(stroke: str = DEFAULT_STROKE) -> re.Pattern[str]:
    """白塗り図形 → (任意のクリップ) → 線の設定 → 色つき枠線、のペアにマッチする正規表現。"""
    stroke_re = r"\s+".join(re.escape(v) for v in stroke.split())
    return re.compile(
        r"(?<![\d.])1 1 1 rg\s+" + _SHAPE + r"f\*?\s+"
        r"(q\s+" + _RECT + r"W\s+n\s+)?"
        r"(?:" + _NUM + r" w\s+)?(?:\d J\s+)?(?:\d j\s+)?(?:\d+ M\s+)?(?:\[\]\s*0 d\s+)?"
        + stroke_re + r" RG\s+"
        + _SHAPE + r"S\s+"
        r"(?(1)Q\s+)"
    )


def unblock_pdf(data: bytes, stroke: str = DEFAULT_STROKE) -> tuple[bytes | None, int]:
    """PDF のバイト列からブロックを消す。戻り値は（新しい PDF, 消した数）。0 個なら PDF は None。"""
    pat = build_pattern(stroke)
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:  # noqa: BLE001 - PyMuPDF は壊れた PDF でさまざまな例外を投げる
        raise PdfUnblockError(f"PDF を開けない: {e}") from e
    try:
        if doc.needs_pass:
            raise PdfUnblockError("パスワード付きの PDF は処理できない")

        # ページ本体のストリームと、すべてのフォーム XObject（スライド内容が入っていることが多い）
        xrefs: set[int] = set()
        for page in doc:
            xrefs.update(page.get_contents())
        for xref in range(1, doc.xref_length()):
            try:
                if "/Form" in doc.xref_object(xref, compressed=True) and doc.xref_is_stream(xref):
                    xrefs.add(xref)
            except Exception:  # noqa: BLE001
                pass

        removed = 0
        for xref in sorted(xrefs):
            try:
                text = doc.xref_stream(xref).decode("latin1")
            except Exception:  # noqa: BLE001
                continue
            new_text, n = pat.subn("", text)
            if n:
                doc.update_stream(xref, new_text.encode("latin1"))
                removed += n
        if removed == 0:
            return None, 0
        return doc.tobytes(garbage=3, deflate=True), removed
    finally:
        doc.close()


def display_name(name: str) -> str:
    """「第01回.pdf」→「第01回_解答表示.pdf」。"""
    stem = name[:-4] if name.lower().endswith(".pdf") else name
    return f"{stem}{SUFFIX}.pdf"


def stored_path(settings: Settings, file_id: int) -> Path:
    """ディスク上の場所。Canvas のファイル名はパスに使わない（ID だけ）。"""
    return Path(settings.materials_dir) / f"{int(file_id)}.pdf"
