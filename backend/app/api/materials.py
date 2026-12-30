"""授業資料（spec「授業資料」）。Canvas のコースのファイルを一覧にし、スマホへ中継する。

スマホの共有メニューから、ファイルに保存したり、ほかのアプリに渡して使う。
学校のプリンターへのスマホからの直接の印刷は使えない（spec「授業資料」の「スマホからの印刷」）。
- 本人のトークン（連携していればそのトークン、運用者なら .env のトークン）で見る。見えるのは本人が
  Canvas で見られる資料だけ
- ファイルは Canvas が返す期限付きのダウンロード URL から取り、少しずつスマホへ流す（保存しない）。
  その URL にはトークンを付けない（保存用サーバーにトークンを渡さない）
"""

from __future__ import annotations

import logging
import tempfile
import time
from pathlib import Path
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..canvas.client import CanvasAuthError, CanvasError, CanvasForbidden, parse_dt
from ..config import get_settings
from ..db import get_db
from ..pdf_unblock import display_name, stored_path
from ..material_backup import backup_path, file_version, is_pdf
from ..models import CanvasLinkCourse, Course, MaterialBackup, UnblockedMaterial, User, UserCourse
from ..schemas import BackupOut, LatestMaterialOut, MaterialGroupOut, MaterialOut, MaterialsOut, UnblockedOut
from ..security import RateLimiter
from ..slides import (
    SlideConvertError,
    convert_to_pdf,
    ensure_slides,
    is_slide_name,
    prune_old_versions,
    slide_pdf_path,
    slide_version,
)
from .deps import get_current_user
from .submit import _client_factory, _own_token

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["materials"])

# 1ファイルの上限（中継する大きさ）
MAX_FILE_BYTES = 50 * 1024 * 1024
# 一覧と取り出しを合わせて、同じ人は1分に30回まで
materials_limiter = RateLimiter(max_calls=30)
# サーバーに保存してあるファイル（バックアップ・解答表示版・教科書）の配信。PDF の閲覧画面は
# 少しずつ（Range）何十回も取るので、一覧の制限とは別にして大きくする（429 で読み込みが止まった）
files_limiter = RateLimiter(max_calls=1200)
# Canvas の一覧を少しの間ためておく（同じコースを開き直すたびに Canvas を叩かない）。本人のトークンごと
LIST_CACHE_SEC = 120
_list_cache: dict[tuple[int, int], tuple[float, list[dict[str, Any]] | None, list[dict[str, Any]] | None]] = {}


def _file_out(f: dict[str, Any]) -> MaterialOut:
    return MaterialOut(
        id=int(f["id"]),
        name=f.get("display_name") or f.get("filename") or "(無題)",
        size=f.get("size"),
        content_type=f.get("content-type"),
        updated_at=parse_dt(f.get("updated_at")),
        # 先生がロックしている・公開前のファイルは取り出せない
        locked=bool(f.get("locked_for_user") or f.get("locked") or not f.get("url")),
    )


def _module_file_out(item: dict[str, Any], known: dict[int, MaterialOut]) -> MaterialOut:
    """モジュールの中のファイル。「ファイル」の一覧にもあれば、その詳しい情報を使う。"""
    fid = int(item["content_id"])
    if fid in known:
        base = known[fid]
        return base.model_copy(update={"locked": base.locked or bool((item.get("content_details") or {}).get("locked_for_user"))})
    details = item.get("content_details") or {}
    return MaterialOut(
        id=fid,
        name=item.get("title") or "(無題)",
        size=details.get("size"),
        content_type=None,
        updated_at=None,
        locked=bool(details.get("locked_for_user")),
    )


def _can_read_copy(db: Session, user: User, course_id: int) -> bool:
    """共通授業や手動選択だけでは、他の人が保存した資料を渡さない。"""
    return db.get(UserCourse, (user.id, course_id)) is not None and (
        user.is_admin or db.get(CanvasLinkCourse, (user.id, course_id)) is not None
    )


@router.get("/courses/{course_id}/materials", response_model=MaterialsOut)
async def list_materials(
    course_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MaterialsOut:
    """そのコースの資料。モジュール（講義ごと、新しい順）と、モジュールにない「ファイル」。

    授業の配布資料はモジュールにだけ置かれることが多い（2026-09-29 構造力学で確認）ので、
    両方を見る。どちらかを先生が公開していなくても、見られる方だけ出す。
    """
    materials_limiter.check(f"user:{user.id}")
    settings = get_settings()
    course = db.get(Course, course_id)
    if course is None or course.is_hidden:
        raise HTTPException(status_code=404, detail="コースが見つかりません")
    unblocked = _unblocked_list(db, user, course_id)
    backups = _backup_list(db, user, course_id)
    token, _ = _own_token(db, user, settings)
    if token is None:
        return MaterialsOut(
            available=False,
            reason="Canvasと連携すると、授業資料を見られます（設定から連携できます）",
            unblocked=unblocked,
            backups=backups,
        )

    files: list[dict[str, Any]] | None = None
    modules: list[dict[str, Any]] | None = None
    cache_key = (user.id, course_id)
    hit = _list_cache.get(cache_key)
    if hit is not None and time.monotonic() - hit[0] < LIST_CACHE_SEC:
        _, files, modules = hit
    else:
        try:
            async with _client_factory(request)(
                settings.canvas_base_url_clean, token, priority=True
            ) as client:
                try:
                    files = await client.fetch_course_files(course_id)
                except CanvasForbidden:
                    files = None
                try:
                    modules = await client.fetch_course_modules(course_id)
                except CanvasForbidden:
                    modules = None
        except CanvasAuthError:
            raise HTTPException(status_code=400, detail="Canvasとの連携が切れています。設定から連携し直してください") from None
        except CanvasError:
            raise HTTPException(status_code=502, detail="Canvasから資料の一覧を読めませんでした") from None
        _list_cache[cache_key] = (time.monotonic(), files, modules)
    if files is None and modules is None:
        return MaterialsOut(
            available=False,
            reason="このコースの資料は、先生が公開していないため見られません",
            unblocked=unblocked,
            backups=backups,
        )

    known = {int(f["id"]): _file_out(f) for f in (files or []) if f.get("id") is not None}
    groups: list[MaterialGroupOut] = []
    in_modules: set[int] = set()
    # 新しい講義が上に来るよう、モジュールは逆順（Canvas では古い順に並んでいる）
    for m in reversed(modules or []):
        items = [i for i in (m.get("items") or []) if i.get("type") == "File" and i.get("content_id")]
        if not items:
            continue
        out = [_module_file_out(i, known) for i in items]
        in_modules.update(f.id for f in out)
        groups.append(MaterialGroupOut(name=m.get("name") or "モジュール", files=out))
    rest = [f for fid, f in known.items() if fid not in in_modules]
    rest.sort(key=lambda m: (m.updated_at is None, -(m.updated_at.timestamp() if m.updated_at else 0)))
    if rest:
        groups.append(MaterialGroupOut(name="その他のファイル" if groups else "ファイル", files=rest))
    # バックアップ済みのファイルは、サーバーのコピーから開ける（Canvas を通さないので速く、ロック後も開ける）
    # ただし古い版を開かないよう、ロックされていない資料は Canvas の今の版と一致するものだけ使う
    # （一致しなければ Canvas から取る）。ロック中は今の版を確かめられないので、保存済みの最新版を使う
    current: dict[int, str] = {}
    for m in modules or []:
        for item in m.get("items") or []:
            if item.get("type") == "File" and item.get("content_id"):
                d = item.get("content_details") or {}
                current[int(item["content_id"])] = file_version(d.get("updated_at"), d.get("size"))
    for fl in files or []:
        if fl.get("id") is not None:
            current[int(fl["id"])] = file_version(fl.get("updated_at"), fl.get("size"))
    by_file: dict[int, list[tuple[int, str]]] = {}
    for b in db.execute(
        select(MaterialBackup.canvas_file_id, MaterialBackup.id, MaterialBackup.signature)
        .where(MaterialBackup.course_id == course_id)
        .order_by(MaterialBackup.id)
    ).all():
        by_file.setdefault(b.canvas_file_id, []).append((b.id, b.signature))  # 新しい版が後に来る
    if _can_read_copy(db, user, course_id):
        for g in groups:
            for f in g.files:
                versions = by_file.get(f.id)
                if not versions:
                    continue
                if f.locked:
                    f.backup_id = versions[-1][0]
                else:
                    match = [i for i, sig in versions if sig == current.get(f.id)]
                    f.backup_id = match[-1] if match else None
    return MaterialsOut(available=True, groups=groups, unblocked=unblocked, backups=backups)


async def _stream(url: str) -> AsyncIterator[bytes]:
    """期限付きのダウンロード URL から少しずつ読む（トークンは付けない）。"""
    async with httpx.AsyncClient(follow_redirects=True, timeout=120.0) as http:
        async with http.stream("GET", url) as res:
            if res.status_code >= 400:
                raise CanvasError(f"ダウンロードに失敗: {res.status_code}")
            total = 0
            async for chunk in res.aiter_bytes():
                total += len(chunk)
                if total > MAX_FILE_BYTES:
                    raise CanvasError("ファイルが大きすぎる")
                yield chunk


_BAD_NAME_CHARS = '"' + chr(92) + "/"


def _disposition(name: str, kind: str = "attachment") -> str:
    """日本語のファイル名もそのまま渡す（RFC 5987）。

    ファイル名は先生が付けるので、引用符・バックスラッシュ・改行などの制御文字はヘッダーを
    壊さないよう落とす（改行が入ると応答ごと失敗する）。
    """
    clean = "".join(ch for ch in name if ch.isprintable() and ch not in _BAD_NAME_CHARS)
    ascii_name = clean.encode("ascii", "ignore").decode().strip() or "file"
    return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(clean or 'file')}"


def _unblocked_list(db: Session, user: User, course_id: int) -> list[UnblockedOut]:
    """そのコースの解答表示版。そのコースを選んでいる人にだけ見せる。"""
    if not _can_read_copy(db, user, course_id):
        return []
    rows = db.execute(
        select(UnblockedMaterial)
        .where(UnblockedMaterial.course_id == course_id, UnblockedMaterial.status == "done")
        .order_by(UnblockedMaterial.name.desc())
    ).scalars()
    return [
        UnblockedOut(id=r.canvas_file_id, name=display_name(r.name), size=r.size, updated_at=r.updated_at)
        for r in rows
    ]


def _backup_list(db: Session, user: User, course_id: int) -> list[BackupOut]:
    """そのコースのバックアップ。そのコースを選んでいる人にだけ見せる。新しい順。"""
    if not _can_read_copy(db, user, course_id):
        return []
    rows = db.execute(
        select(MaterialBackup)
        .where(MaterialBackup.course_id == course_id)
        .order_by(MaterialBackup.created_at.desc(), MaterialBackup.id.desc())
    ).scalars()
    return [BackupOut(id=r.id, name=r.name, size=r.size, backed_up_at=r.created_at) for r in rows]


@router.get("/materials/latest", response_model=list[LatestMaterialOut])
def latest_materials(
    slides: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[LatestMaterialOut]:
    """選んでいるコースごとに、いちばん新しく保存した資料を1件ずつ。

    slides=1 なら PowerPoint も選ぶ。付けない時は PDF だけ
    （配布中の iOS 1.0.0 は、返したものを必ず PDF として開くため）。

    保存してあるコピーだけを見る（Canvas には問い合わせない。コースの数だけ取りに行くと重いため）。
    """
    rows = db.execute(
        select(MaterialBackup)
        .join(UserCourse, (UserCourse.course_id == MaterialBackup.course_id) & (UserCourse.user_id == user.id))
        .join(Course, Course.id == MaterialBackup.course_id)
        .where(Course.is_hidden.is_(False), True if user.is_admin else MaterialBackup.course_id.in_(
            select(CanvasLinkCourse.course_id).where(CanvasLinkCourse.user_id == user.id)
        ))
        .order_by(MaterialBackup.created_at.desc(), MaterialBackup.id.desc())
    ).scalars()
    latest: dict[int, LatestMaterialOut] = {}
    for r in rows:
        readable = is_pdf(r.name, r.content_type) or (slides and r.name.lower().endswith((".ppt", ".pptx")))
        if r.course_id not in latest and readable:
            latest[r.course_id] = LatestMaterialOut(
                course_id=r.course_id, id=r.id, name=r.name, backed_up_at=r.created_at
            )
    return list(latest.values())


@router.get("/backups/{backup_id}")
def get_backup(
    backup_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FileResponse:
    """バックアップした資料。そのコースを選んでいる人だけ。PDF はその場で表示、ほかは保存のみ。"""
    files_limiter.check(f"user:{user.id}")
    row = db.get(MaterialBackup, backup_id)
    if row is None or not _can_read_copy(db, user, row.course_id):
        raise HTTPException(status_code=404, detail="資料が見つかりません")
    path = backup_path(get_settings(), row.course_id, row.stored_name)
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="資料が見つかりません")
    # 先生が付けた種類のまま返すと、HTML などをこのサイトの中で開かれてしまう。PDF 以外は保存だけにする
    pdf = is_pdf(row.name, row.content_type)
    return FileResponse(
        path,
        media_type="application/pdf" if pdf else "application/octet-stream",
        headers={
            "Content-Disposition": _disposition(row.name, "inline" if pdf else "attachment"),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-cache",
        },
    )


@router.get("/unblocked/{file_id}")
def get_unblocked(
    file_id: int,
    download: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FileResponse:
    """解答表示版の PDF。既定はその場で表示、download=1 で保存。そのコースを選んでいる人だけ。"""
    files_limiter.check(f"user:{user.id}")
    row = db.get(UnblockedMaterial, file_id)
    if row is None or row.status != "done" or not row.stored_name:
        raise HTTPException(status_code=404, detail="資料が見つかりません")
    if not _can_read_copy(db, user, row.course_id):
        raise HTTPException(status_code=404, detail="資料が見つかりません")
    path = stored_path(get_settings(), file_id)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="資料が見つかりません")
    # 内容はこちらが作った PDF。種類は固定し、ブラウザが推測で別物として扱わないようにする
    # （CSP の sandbox は付けない。付けると Chrome が PDF をその場で表示できなくなる）
    return FileResponse(
        path,
        media_type="application/pdf",
        headers={
            "Content-Disposition": _disposition(display_name(row.name), "attachment" if download else "inline"),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-cache",
        },
    )


@router.get("/materials/{file_id}")
async def download_material(
    file_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    """資料を1つ取り出してスマホへ流す。本人が Canvas で見られるファイルだけ。"""
    materials_limiter.check(f"user:{user.id}")
    settings = get_settings()
    token, _ = _own_token(db, user, settings)
    if token is None:
        raise HTTPException(status_code=400, detail="Canvasと連携すると、授業資料を取り出せます")

    try:
        async with _client_factory(request)(
            settings.canvas_base_url_clean, token, priority=True
        ) as client:
            info: dict[str, Any] = await client.fetch_file(file_id)
    except CanvasForbidden:
        raise HTTPException(status_code=403, detail="この資料は見られません") from None
    except CanvasAuthError:
        raise HTTPException(status_code=400, detail="Canvasとの連携が切れています。設定から連携し直してください") from None
    except CanvasError:
        raise HTTPException(status_code=502, detail="Canvasから資料を読めませんでした") from None

    url = info.get("url")
    if not url or info.get("locked_for_user"):
        raise HTTPException(status_code=403, detail="この資料は先生がロックしているため取り出せません")
    size = info.get("size")
    if isinstance(size, int) and size > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="資料が大きすぎます（50MBまで）")

    name = info.get("display_name") or info.get("filename") or f"file-{file_id}"
    stream = _stream(url)
    # 最初の塊を先に読み、失敗ならここでエラーを返す（流し始めてからでは伝えられない）
    try:
        first = await stream.__anext__()
    except StopAsyncIteration:
        first = b""
    except (CanvasError, httpx.HTTPError):
        raise HTTPException(status_code=502, detail="Canvasから資料を読めませんでした") from None

    async def body() -> AsyncIterator[bytes]:
        yield first
        async for chunk in stream:
            yield chunk

    logger.info("授業資料を取り出した: user_id=%s file=%s", user.id, file_id)
    headers = {
        "Content-Disposition": _disposition(name),
        "Cache-Control": "no-store",
        # Canvas の返す Content-Type をそのまま使うので、ブラウザが中身を推測して表示しないようにする
        "X-Content-Type-Options": "nosniff",
    }
    if isinstance(size, int):
        headers["Content-Length"] = str(size)
    return StreamingResponse(
        body(), media_type=info.get("content-type") or "application/octet-stream", headers=headers
    )


@router.get("/materials/{file_id}/slides")
async def get_material_slides(
    file_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    """スライド（pptx）を PDF にして返す。教科書の上に重ねて見るための表示用。

    本人が Canvas で見られるファイルだけ（取り出しと同じ確認）。変換した PDF はサーバーに置き、
    先生が差し替えるまで使い回す。変換が長い時は 202 を返すので、画面がもう一度聞きに来る。
    """
    materials_limiter.check(f"user:{user.id}")
    settings = get_settings()
    token, _ = _own_token(db, user, settings)
    if token is None:
        raise HTTPException(status_code=400, detail="Canvasと連携すると、スライドを見られます")
    try:
        async with _client_factory(request)(
            settings.canvas_base_url_clean, token, priority=True
        ) as client:
            info: dict[str, Any] = await client.fetch_file(file_id)
    except CanvasForbidden:
        raise HTTPException(status_code=403, detail="この資料は見られません") from None
    except CanvasAuthError:
        raise HTTPException(status_code=400, detail="Canvasとの連携が切れています。設定から連携し直してください") from None
    except CanvasError:
        raise HTTPException(status_code=502, detail="Canvasから資料を読めませんでした") from None

    name = info.get("display_name") or info.get("filename") or ""
    if not is_slide_name(name):
        raise HTTPException(status_code=415, detail="スライド（パワーポイント）ではありません")
    url = info.get("url")
    if not url or info.get("locked_for_user"):
        raise HTTPException(status_code=403, detail="この資料は先生がロックしているため取り出せません")
    size = info.get("size")
    if isinstance(size, int) and size > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail="資料が大きすぎます（50MBまで）")

    root = settings.slides_path
    version = slide_version(info.get("modified_at") or info.get("updated_at"), size if isinstance(size, int) else None)
    dest = slide_pdf_path(root, file_id, version)
    user_id = user.id

    async def make() -> None:
        with tempfile.TemporaryDirectory(prefix="slide-src-") as tmp:
            src = Path(tmp) / f"slide-{int(file_id)}{Path(name).suffix.lower()}"
            with src.open("wb") as fh:
                async for chunk in _stream(url):
                    fh.write(chunk)
            await convert_to_pdf(src, dest)
        prune_old_versions(root, file_id, dest)
        logger.info("スライドをPDFにした: user_id=%s file=%s", user_id, file_id)

    try:
        ready = await ensure_slides(dest, make)
    except (CanvasError, httpx.HTTPError):
        raise HTTPException(status_code=502, detail="Canvasから資料を読めませんでした") from None
    except SlideConvertError as e:
        raise HTTPException(status_code=502, detail=str(e)) from None
    if not ready:
        return JSONResponse({"status": "converting"}, status_code=202, headers={"Cache-Control": "no-store"})
    return FileResponse(
        dest,
        media_type="application/pdf",
        headers={
            "Content-Disposition": _disposition(Path(name).stem + ".pdf", "inline"),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-cache",
        },
    )
