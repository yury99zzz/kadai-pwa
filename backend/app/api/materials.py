"""授業資料（spec「授業資料」）。Canvas のコースのファイルを一覧にし、スマホへ中継する。

スマホの共有メニューから、学校のプリンターの公式アプリ（Print Utility）などに渡して使う。
- 本人のトークン（連携していればそのトークン、運用者なら .env のトークン）で見る。見えるのは本人が
  Canvas で見られる資料だけ
- ファイルは Canvas が返す期限付きのダウンロード URL から取り、少しずつスマホへ流す（保存しない）。
  その URL にはトークンを付けない（保存用サーバーにトークンを渡さない）
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..canvas.client import CanvasAuthError, CanvasError, CanvasForbidden, parse_dt
from ..config import get_settings
from ..db import get_db
from ..models import Course, User
from ..schemas import MaterialOut, MaterialsOut
from ..security import RateLimiter
from .deps import get_current_user
from .submit import _client_factory, _own_token

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["materials"])

# 1ファイルの上限（中継する大きさ）
MAX_FILE_BYTES = 50 * 1024 * 1024
# 一覧と取り出しを合わせて、同じ人は1分に30回まで
materials_limiter = RateLimiter(max_calls=30)


@router.get("/courses/{course_id}/materials", response_model=MaterialsOut)
async def list_materials(
    course_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MaterialsOut:
    """そのコースの資料（Canvas の「ファイル」）の一覧。新しい順。"""
    materials_limiter.check(f"user:{user.id}")
    settings = get_settings()
    course = db.get(Course, course_id)
    if course is None or course.is_hidden:
        raise HTTPException(status_code=404, detail="コースが見つかりません")
    token, _ = _own_token(db, user, settings)
    if token is None:
        return MaterialsOut(available=False, reason="Canvasと連携すると、授業資料を見られます（設定から連携できます）")

    try:
        async with _client_factory(request)(
            settings.canvas_base_url_clean, token, priority=True
        ) as client:
            raw = await client.fetch_course_files(course_id)
    except CanvasForbidden:
        return MaterialsOut(available=False, reason="このコースの資料は、先生が公開していないため見られません")
    except CanvasAuthError:
        raise HTTPException(status_code=400, detail="Canvasとの連携が切れています。設定から連携し直してください") from None
    except CanvasError:
        raise HTTPException(status_code=502, detail="Canvasから資料の一覧を読めませんでした") from None

    files = [
        MaterialOut(
            id=int(f["id"]),
            name=f.get("display_name") or f.get("filename") or "(無題)",
            size=f.get("size"),
            content_type=f.get("content-type"),
            updated_at=parse_dt(f.get("updated_at")),
            # 先生がロックしている・公開前のファイルは取り出せない
            locked=bool(f.get("locked_for_user") or f.get("locked") or not f.get("url")),
        )
        for f in raw
        if f.get("id") is not None
    ]
    files.sort(key=lambda m: (m.updated_at is None, -(m.updated_at.timestamp() if m.updated_at else 0)))
    return MaterialsOut(available=True, files=files)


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


def _disposition(name: str) -> str:
    """日本語のファイル名もそのまま渡す（RFC 5987）。"""
    ascii_name = name.encode("ascii", "ignore").decode() or "file"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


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
    headers = {"Content-Disposition": _disposition(name), "Cache-Control": "no-store"}
    if isinstance(size, int):
        headers["Content-Length"] = str(size)
    return StreamingResponse(
        body(), media_type=info.get("content-type") or "application/octet-stream", headers=headers
    )
