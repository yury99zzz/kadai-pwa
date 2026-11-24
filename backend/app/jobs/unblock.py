"""解答表示版の作成ジョブ（spec「授業資料」の解答表示版）。

5分ごとに、`UNBLOCK_COURSE_IDS` のコースの授業資料を運用者のトークンで見て、ロックが解除された
PDF が新しい・更新された時だけ、取り出して白い目隠しブロックを消した版を保存する。

- Canvas への問い合わせは1つずつ（錠は CanvasClient の中で共通）。失敗した資料は2倍ずつ間隔を延ばす
- 同じ版（更新日時とサイズ）は二度処理しない。ブロックがない・PDF でないものも記録して飛ばす
- 元の PDF は保存しない（Canvas にある）
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..api.materials import MAX_FILE_BYTES, _stream
from ..canvas.client import CanvasAuthError, CanvasClient, CanvasError, CanvasForbidden
from ..config import Settings, get_settings
from ..models import Course, UnblockedMaterial
from ..pdf_unblock import ALGORITHM_VERSION, PdfUnblockError, stored_path, unblock_pdf
from . import state

logger = logging.getLogger(__name__)

RETRY_BASE_SEC = 5 * 60
RETRY_MAX_SEC = 2 * 60 * 60

ClientFactory = Callable[[str, str], CanvasClient]
Downloader = Callable[[str], AsyncIterator[bytes]]

# 失敗した資料ごとの（連続失敗回数, 次に試す時刻）。再起動で消えてよい（5分後にまた試すだけ）
_failures: dict[int, tuple[int, datetime]] = {}


@dataclass
class UnblockResult:
    done: list[int] = field(default_factory=list)
    none: list[int] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)
    failed: list[int] = field(default_factory=list)


def _default_client(base_url: str, token: str) -> CanvasClient:
    return CanvasClient(base_url, token)


def _signature(updated_at: Any, size: Any) -> str:
    # 見つけ方（ALGORITHM_VERSION）が変わったら、同じ資料でも作り直す
    return f"{updated_at or ''}|{size if size is not None else ''}|v{ALGORITHM_VERSION}"


def collect_candidates(
    files: list[dict[str, Any]], modules: list[dict[str, Any]]
) -> dict[int, dict[str, Any]]:
    """コースの「ファイル」とモジュールのファイルを、ID ごとに1つにまとめる。"""
    out: dict[int, dict[str, Any]] = {}
    for f in files:
        if f.get("id") is None:
            continue
        out[int(f["id"])] = {
            "name": f.get("display_name") or f.get("filename") or "",
            "size": f.get("size"),
            "signature": _signature(f.get("updated_at"), f.get("size")),
            "version": f"{f.get('updated_at') or ''}|{f.get('size') if f.get('size') is not None else ''}",
            "locked": bool(f.get("locked_for_user") or f.get("locked") or not f.get("url")),
        }
    for m in modules:
        for item in m.get("items") or []:
            if item.get("type") != "File" or not item.get("content_id"):
                continue
            fid = int(item["content_id"])
            details = item.get("content_details") or {}
            module_locked = bool(details.get("locked_for_user"))
            if fid in out:
                out[fid]["locked"] = out[fid]["locked"] or module_locked
                continue
            out[fid] = {
                "name": item.get("title") or "",
                "size": details.get("size"),
                "signature": _signature(details.get("updated_at"), details.get("size")),
                "version": f"{details.get('updated_at') or ''}|{details.get('size') if details.get('size') is not None else ''}",
                "locked": module_locked,
            }
    return out


async def _read_all(url: str, downloader: Downloader) -> bytes:
    chunks: list[bytes] = []
    async for chunk in downloader(url):
        chunks.append(chunk)
    return b"".join(chunks)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _upsert(
    db: Session,
    file_id: int,
    course_id: int,
    name: str,
    size: int | None,
    signature: str,
    status: str,
    removed: int,
    stored_name: str | None,
    now: datetime,
) -> None:
    row = db.get(UnblockedMaterial, file_id)
    if row is None:
        row = UnblockedMaterial(canvas_file_id=file_id, course_id=course_id, created_at=now)
        db.add(row)
    row.course_id = course_id
    row.name = name
    row.size = size
    row.signature = signature
    row.status = status
    row.removed_count = removed
    row.stored_name = stored_name
    row.updated_at = now
    db.commit()


async def _process_file(
    db: Session,
    client: CanvasClient,
    settings: Settings,
    course_id: int,
    file_id: int,
    cand: dict[str, Any],
    downloader: Downloader,
    now: datetime,
) -> str | None:
    """1つ処理して status（done / none / skip）を返す。まだ取れない（ロック中）なら None。"""
    try:
        info = await client.fetch_file(file_id)
    except CanvasForbidden:
        return None
    url = info.get("url")
    if not url or info.get("locked_for_user"):
        return None
    name = info.get("display_name") or info.get("filename") or cand["name"] or f"file-{file_id}"
    size = info.get("size") if isinstance(info.get("size"), int) else cand["size"]
    sig = cand["signature"]
    path = stored_path(settings, file_id)

    def record(
        status: str, removed: int = 0, stored: str | None = None, stored_size: int | None = None
    ) -> str:
        # 前の版の保存ファイルが残っていたら消す（もう「解答表示版」ではない）
        if stored is None:
            path.unlink(missing_ok=True)
        # 画面に出す大きさは、保存した解答表示版のもの（元の PDF より小さくなることが多い）
        shown = stored_size if stored_size is not None else size
        _upsert(db, file_id, course_id, name, shown, sig, status, removed, stored, now)
        return status

    # 対象の名前でないもの（解答など）は触らない。赤枠で答えを囲んだ線を目隠しと間違えて消してしまう
    if settings.unblock_name_contains and settings.unblock_name_contains not in name:
        return record("skip")

    ctype = (info.get("content-type") or "").lower()
    if not (name.lower().endswith(".pdf") or "pdf" in ctype):
        return record("skip")
    if isinstance(size, int) and size > MAX_FILE_BYTES:
        return record("skip")

    data = await _read_all(url, downloader)
    if b"%PDF" not in data[:1024]:
        return record("skip")
    try:
        out, removed = await asyncio.to_thread(unblock_pdf, data)
    except PdfUnblockError as e:
        logger.warning("解答表示版を作れない PDF: file=%s %s", file_id, e)
        return record("skip")
    if out is None:
        return record("none")
    await asyncio.to_thread(_write_atomic, path, out)
    logger.info("解答表示版を作った: file=%s ブロック%d個を削除", file_id, removed)
    return record("done", removed, path.name, len(out))


async def _safe_list(coro: Any) -> list[dict[str, Any]]:
    """先生が公開していないコース（403）は空として扱う。"""
    try:
        return await coro
    except CanvasForbidden:
        return []


async def run_unblock_job(
    session_factory: Callable[[], Session],
    now: datetime | None = None,
    client_factory: ClientFactory | None = None,
    downloader: Downloader | None = None,
) -> UnblockResult | None:
    """スケジューラから5分ごとに呼ばれる入口。例外は投げない（失敗は間隔を延ばして再試行）。"""
    settings = get_settings()
    now = now or datetime.now(timezone.utc)
    course_ids = settings.unblock_course_id_list
    if not course_ids or not settings.canvas_base_url or not settings.canvas_token:
        return None
    with session_factory() as db:
        if state.is_token_invalid(db):
            return None

    result = UnblockResult()
    make_client = client_factory or _default_client
    dl: Downloader = downloader or _stream
    async with make_client(settings.canvas_base_url_clean, settings.canvas_token) as client:
        for course_id in course_ids:
            try:
                files = await _safe_list(client.fetch_course_files(course_id))
                modules = await _safe_list(client.fetch_course_modules(course_id))
            except CanvasAuthError as e:
                logger.error("解答表示版：Canvas トークンが無効: %s", e)
                return result
            except CanvasError as e:
                logger.warning("解答表示版：コース%dの資料を読めなかった: %s", course_id, e)
                continue
            with session_factory() as db:
                if db.get(Course, course_id) is None:
                    logger.warning(
                        "解答表示版：UNBLOCK_COURSE_IDS のコース%dがまだ取得されていない", course_id
                    )
                    continue
                known = {
                    r.canvas_file_id: r
                    for r in db.execute(
                        select(UnblockedMaterial).where(UnblockedMaterial.course_id == course_id)
                    ).scalars()
                }
                for file_id, cand in sorted(collect_candidates(files, modules).items()):
                    if cand["locked"]:
                        continue
                    row = known.get(file_id)
                    if row is not None and row.signature == cand["signature"]:
                        continue
                    fail = _failures.get(file_id)
                    if fail is not None and now < fail[1]:
                        continue
                    try:
                        status = await _process_file(
                            db, client, settings, course_id, file_id, cand, dl, now
                        )
                    except CanvasAuthError as e:
                        logger.error("解答表示版：Canvas トークンが無効: %s", e)
                        return result
                    except (CanvasError, httpx.HTTPError, OSError) as e:
                        n = _failures.get(file_id, (0, now))[0] + 1
                        wait = min(RETRY_BASE_SEC * 2 ** (n - 1), RETRY_MAX_SEC)
                        _failures[file_id] = (n, now + timedelta(seconds=wait))
                        logger.warning(
                            "解答表示版：file=%d の処理に失敗（%d回連続、次は%d秒後）: %s",
                            file_id, n, wait, e,
                        )
                        result.failed.append(file_id)
                        continue
                    _failures.pop(file_id, None)
                    if status == "done":
                        result.done.append(file_id)
                    elif status == "none":
                        result.none.append(file_id)
                    elif status == "skip":
                        result.skipped.append(file_id)
    return result
