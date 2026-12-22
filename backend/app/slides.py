"""授業スライド（pptx）を PDF に変換して置いておく（spec「授業資料」のスライド表示）。

- 変換は LibreOffice（soffice）をヘッドレスで1回ずつ。メモリの小さい VM で重なると落ちるので、
  アプリ全体で同時に1つだけ
- 置き場所は `<MATERIALS_DIR>/slides/<file_id>-<版>.pdf`。版は Canvas の更新日時と大きさから作る
  ので、先生が差し替えると別の PDF になる
- 取り出せる人（Canvas でそのファイルを見られる人）にしか配らない。その確認は呼び出し側
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from .slide_align import align_answers

logger = logging.getLogger(__name__)

SLIDE_SUFFIXES = (".pptx", ".ppt", ".pptm", ".ppsx")
CONVERT_TIMEOUT_SEC = 180
# 1回の要求で待つ長さ。これを過ぎたら「変換中」と返し、画面がもう一度聞きに来る。
# スマホのブラウザは、返事のない通信を1分ほどで切ってしまう
WAIT_SEC = 20
# 失敗を覚えておく長さ。聞き直しの間に失敗した時、同じ変換を何度も始めないため
FAILED_KEEP_SEC = 60
_convert_lock = asyncio.Lock()
# 変換中の仕事（置き場所ごとに1つ）。同じ資料を続けて開いても、変換は1回で済ませる
_jobs: dict[Path, asyncio.Task[None]] = {}
_failed: dict[Path, tuple[float, Exception]] = {}


class SlideConvertError(Exception):
    pass


async def ensure_slides(dest: Path, make: Callable[[], Awaitable[None]], wait: float | None = None) -> bool:
    """dest ができていれば True。まだ変換中なら False（しばらくして、もう一度呼ぶ）。

    make は dest を作る処理。すでに同じ dest を作っている最中なら、それに相乗りする。
    呼んだ人が画面を閉じても、変換は最後まで続ける（次に開いた時にすぐ出る）。
    """
    if dest.is_file():
        return True
    failed = _failed.pop(dest, None)
    if failed is not None and time.monotonic() - failed[0] < FAILED_KEEP_SEC:
        raise failed[1]
    task = _jobs.get(dest)
    if task is None:
        task = asyncio.ensure_future(make())
        _jobs[dest] = task
        task.add_done_callback(lambda t: _finish(dest, t))
    done, _ = await asyncio.wait({task}, timeout=WAIT_SEC if wait is None else wait)
    if not done:
        return False
    _failed.pop(dest, None)  # この場で伝えるので、覚えておかない
    task.result()
    return True


def _finish(dest: Path, task: asyncio.Task[None]) -> None:
    _jobs.pop(dest, None)
    if task.cancelled():
        return
    error = task.exception()
    if isinstance(error, Exception):
        _failed[dest] = (time.monotonic(), error)


def is_slide_name(name: str) -> bool:
    return name.lower().endswith(SLIDE_SUFFIXES)


# 変換のやり方（フォントなど）を変えたら上げる。以前の変換結果を使い回さず作り直す
RENDER_REV = "3"


def slide_version(modified_at: str | None, size: int | None) -> str:
    raw = f"{RENDER_REV}|{modified_at or ''}|{size or 0}".encode()
    return hashlib.sha1(raw).hexdigest()[:12]


def slide_pdf_path(root: Path, file_id: int, version: str) -> Path:
    return root / f"{int(file_id)}-{version}.pdf"


def prune_old_versions(root: Path, file_id: int, keep: Path) -> None:
    for p in root.glob(f"{int(file_id)}-*.pdf"):
        if p != keep:
            p.unlink(missing_ok=True)


async def convert_to_pdf(src: Path, dest: Path) -> None:
    """src（pptx）を dest（PDF）にする。失敗したら SlideConvertError。

    穴埋めスライドは、変換後の空欄に答えの箱を合わせ直して、もう一度変換する（slide_align）。
    合わせ直しに失敗しても、最初の変換結果をそのまま使う。
    dest に置くのは最後の1回だけ（合わせ直す前の版を、ほかの人に配らない）。
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="slides-align-") as tmp:
        made = Path(tmp) / "made.pdf"
        await _soffice_convert(src, made)
        try:
            aligned = Path(tmp) / (src.stem + "-aligned" + src.suffix)
            moved = await asyncio.to_thread(align_answers, src, made, aligned)
            if moved:
                await _soffice_convert(aligned, made)
                logger.info("穴埋めの答え %s 個を空欄に合わせ直した", moved)
        except Exception:  # noqa: BLE001 - 合わせ直しは、あくまで見た目の補正。失敗しても表示は続ける
            logger.warning("答えの位置の合わせ直しに失敗（最初の変換結果を使う）", exc_info=True)
        tmp_dest = dest.with_name(dest.name + ".part")
        await asyncio.to_thread(shutil.move, str(made), tmp_dest)
        os.replace(tmp_dest, dest)


def _convert_env(home: str) -> dict[str, str]:
    """変換の道具に渡す環境変数。動くのに要るものだけにする。

    先生のファイルを開く別のプログラムなので、トークンや鍵（.env の中身）は渡さない。
    """
    keep = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "FONTCONFIG_PATH")
    return {**{k: os.environ[k] for k in keep if k in os.environ}, "HOME": home}


async def _soffice_convert(src: Path, dest: Path) -> None:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice is None:
        raise SlideConvertError("変換の道具（LibreOffice）がありません")
    dest.parent.mkdir(parents=True, exist_ok=True)
    async with _convert_lock:
        with tempfile.TemporaryDirectory(prefix="slides-") as tmp:
            out = Path(tmp) / "out"
            out.mkdir()
            # 毎回まっさらなプロファイル（前回の異常終了のロックを引きずらない）
            profile = Path(tmp) / "profile"
            proc = await asyncio.create_subprocess_exec(
                soffice,
                f"-env:UserInstallation={profile.resolve().as_uri()}",
                "--headless",
                "--norestore",
                "--convert-to",
                "pdf",
                "--outdir",
                str(out),
                str(src),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
                env=_convert_env(tmp),
            )
            try:
                _, err = await asyncio.wait_for(proc.communicate(), CONVERT_TIMEOUT_SEC)
            except TimeoutError:
                raise SlideConvertError("変換に時間がかかりすぎました") from None
            finally:
                # 時間切れでも、サーバーの停止で打ち切られた時でも、変換の道具を残さない
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()
            made = out / (src.stem + ".pdf")
            if proc.returncode != 0 or not made.is_file() or made.stat().st_size == 0:
                logger.warning("スライドの変換に失敗: rc=%s err=%s", proc.returncode, err[-300:].decode(errors="replace"))
                raise SlideConvertError("スライドを変換できませんでした")
            tmp_dest = dest.with_name(dest.name + ".part")
            shutil.move(str(made), tmp_dest)
            os.replace(tmp_dest, dest)
