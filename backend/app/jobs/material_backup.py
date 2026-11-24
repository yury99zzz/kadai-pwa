"""授業資料のバックアップジョブ（spec「授業資料のバックアップ」）。

先生が資料をロックしても後から見られるよう、ロックされていないファイルをサーバーにコピーする。
30分ごとに、有効な全コースのモジュールと「ファイル」を見て、まだ取っていない版だけ保存する。

- コースごとに、取れるトークンを順に試す：運用者のトークン（運用者が受講しているコース）→
  そのコースを受講している連携メンバーのトークン。見られなかった（403）トークンは次へ
- Canvas への問い合わせは1つずつ（錠は CanvasClient の中で共通）。失敗したファイルは2倍ずつ間隔を延ばす
- 同じ版（更新日時とサイズ）は二度取らない。更新されたら新しい版を足す（古い版も残す）
- 1回に取るのは MAX_PER_RUN 個まで。保存の合計が上限を超えたら止める
"""

from __future__ import annotations

import asyncio
import logging
import os
import secrets
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..api.materials import MAX_FILE_BYTES, _stream
from ..canvas.client import CanvasAuthError, CanvasClient, CanvasError, CanvasForbidden
from ..canvas.token_crypto import TokenDecryptError, decrypt_token, is_available
from ..config import Settings, get_settings
from ..material_backup import backup_root
from ..models import CanvasLink, CanvasLinkCourse, Course, MaterialBackup
from . import state
from .unblock import collect_candidates

logger = logging.getLogger(__name__)

RETRY_BASE_SEC = 5 * 60
RETRY_MAX_SEC = 2 * 60 * 60
MAX_PER_RUN = 30

ClientFactory = Callable[[str, str], CanvasClient]
Downloader = Callable[[str], AsyncIterator[bytes]]

# 失敗したファイルごとの（連続失敗回数, 次に試す時刻）。再起動で消えてよい
_failures: dict[int, tuple[int, datetime]] = {}


@dataclass
class BackupResult:
    saved: list[int] = field(default_factory=list)
    failed: list[int] = field(default_factory=list)
    stopped_full: bool = False


def _default_client(base_url: str, token: str) -> CanvasClient:
    return CanvasClient(base_url, token)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


async def _read_all(url: str, downloader: Downloader) -> bytes:
    chunks: list[bytes] = []
    async for chunk in downloader(url):
        chunks.append(chunk)
    return b"".join(chunks)


def _tokens_for_course(db: Session, course: Course, settings: Settings) -> list[str]:
    """そのコースを見られるトークン。運用者→連携メンバーの順（同じ値は1回だけ）。"""
    out: list[str] = []
    if course.admin_enrolled and settings.canvas_token and not state.is_token_invalid(db):
        out.append(settings.canvas_token)
    if is_available(settings.canvas_token_key):
        links = db.execute(
            select(CanvasLink)
            .join(CanvasLinkCourse, CanvasLinkCourse.user_id == CanvasLink.user_id)
            .where(CanvasLinkCourse.course_id == course.id, CanvasLink.status == "ok")
            .order_by(CanvasLink.user_id)
        ).scalars()
        for link in links:
            try:
                tok = decrypt_token(link.token_enc, settings.canvas_token_key)
            except TokenDecryptError:
                continue
            if tok not in out:
                out.append(tok)
    return out


async def _list_candidates(
    client: CanvasClient, course_id: int
) -> dict[int, dict[str, Any]] | None:
    """ファイルとモジュールの両方が403なら None（このトークンではこのコースは見られない）。"""
    try:
        files: list[dict[str, Any]] | None = await client.fetch_course_files(course_id)
    except CanvasForbidden:
        files = None
    try:
        modules: list[dict[str, Any]] | None = await client.fetch_course_modules(course_id)
    except CanvasForbidden:
        modules = None
    if files is None and modules is None:
        return None
    return collect_candidates(files or [], modules or [])


async def _backup_one(
    db: Session,
    client: CanvasClient,
    settings: Settings,
    course_id: int,
    file_id: int,
    cand: dict[str, Any],
    downloader: Downloader,
    now: datetime,
) -> bool:
    """1つ保存して True。まだ取れない（ロック中・大きすぎる）なら False。"""
    try:
        info = await client.fetch_file(file_id)
    except CanvasForbidden:
        return False
    url = info.get("url")
    if not url or info.get("locked_for_user"):
        return False
    size = info.get("size") if isinstance(info.get("size"), int) else cand["size"]
    if isinstance(size, int) and size > MAX_FILE_BYTES:
        return False
    name = info.get("display_name") or info.get("filename") or cand["name"] or f"file-{file_id}"
    data = await _read_all(url, downloader)
    stored = f"{file_id}-{secrets.token_hex(6)}"
    path = backup_root(settings) / str(course_id) / stored
    await asyncio.to_thread(_write_atomic, path, data)
    db.add(
        MaterialBackup(
            canvas_file_id=file_id,
            course_id=course_id,
            name=name,
            size=len(data),
            content_type=info.get("content-type"),
            signature=cand["version"],
            stored_name=stored,
            created_at=now,
        )
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        path.unlink(missing_ok=True)
        raise
    logger.info("授業資料をバックアップした: course=%s file=%s %dバイト", course_id, file_id, len(data))
    return True


def _not_in_backoff(file_id: int, now: datetime) -> bool:
    fail = _failures.get(file_id)
    return fail is None or now >= fail[1]


async def run_material_backup_job(
    session_factory: Callable[[], Session],
    now: datetime | None = None,
    client_factory: ClientFactory | None = None,
    downloader: Downloader | None = None,
) -> BackupResult | None:
    """スケジューラから30分ごとに呼ばれる入口。例外は投げない（失敗は間隔を延ばして再試行）。"""
    settings = get_settings()
    now = now or datetime.now(timezone.utc)
    if not settings.material_backup_enabled or not settings.canvas_base_url:
        return None
    make_client = client_factory or _default_client
    dl: Downloader = downloader or _stream
    result = BackupResult()
    limit_bytes = settings.material_backup_max_mb * 1024 * 1024

    with session_factory() as db:
        courses = list(
            db.execute(
                select(Course)
                .where(Course.is_active.is_(True), Course.is_hidden.is_(False))
                .order_by(Course.id)
            ).scalars()
        )
        for course in courses:
            tokens = _tokens_for_course(db, course, settings)
            cands: dict[int, dict[str, Any]] | None = None
            used: str | None = None
            for token in tokens:
                try:
                    async with make_client(settings.canvas_base_url_clean, token) as client:
                        cands = await _list_candidates(client, course.id)
                except (CanvasAuthError, CanvasError, httpx.HTTPError) as e:
                    logger.warning("資料のバックアップ：コース%dの一覧を読めなかった: %s", course.id, e)
                    cands = None
                if cands is not None:
                    used = token
                    break
            if cands is None or used is None:
                continue

            have = {
                (r.canvas_file_id, r.signature)
                for r in db.execute(
                    select(MaterialBackup.canvas_file_id, MaterialBackup.signature).where(
                        MaterialBackup.course_id == course.id
                    )
                ).all()
            }
            todo = [
                (fid, c)
                for fid, c in sorted(cands.items())
                if not c["locked"]
                and (fid, c["version"]) not in have
                and _not_in_backoff(fid, now)
            ]
            if not todo:
                continue
            async with make_client(settings.canvas_base_url_clean, used) as client:
                for fid, cand in todo:
                    if len(result.saved) >= MAX_PER_RUN:
                        return result
                    total = db.execute(
                        select(func.coalesce(func.sum(MaterialBackup.size), 0))
                    ).scalar_one()
                    if total >= limit_bytes:
                        logger.warning(
                            "資料のバックアップ：保存の合計が上限（%dMB）に達した",
                            settings.material_backup_max_mb,
                        )
                        result.stopped_full = True
                        return result
                    try:
                        ok = await _backup_one(db, client, settings, course.id, fid, cand, dl, now)
                    except CanvasAuthError as e:
                        logger.warning("資料のバックアップ：トークンが使えない: %s", e)
                        break
                    except (CanvasError, httpx.HTTPError, OSError) as e:
                        n = _failures.get(fid, (0, now))[0] + 1
                        wait = min(RETRY_BASE_SEC * 2 ** (n - 1), RETRY_MAX_SEC)
                        _failures[fid] = (n, now + timedelta(seconds=wait))
                        logger.warning(
                            "資料のバックアップ：file=%d に失敗（%d回連続、次は%d秒後）: %s", fid, n, wait, e
                        )
                        result.failed.append(fid)
                        continue
                    _failures.pop(fid, None)
                    if ok:
                        result.saved.append(fid)
    return result
