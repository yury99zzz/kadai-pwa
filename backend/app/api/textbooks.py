"""教科書（運用者だけが見られる自分用の PDF。spec「教科書」）。

購入した市販の教科書を、運用者が自分で読むために置く。ほかのメンバーには出さない（再配布になるため）。
- 置き場所は `<MATERIALS_DIR>/textbooks/*.pdf`。サーバーに直接コピーする（数百MBなのでアプリ経由では上げない）
- URL に来た名前は、そのフォルダの一覧と照らすだけで、パスには使わない
- 少しずつ読めるよう Range 要求に応える（FileResponse が対応）。大きな PDF をスマホで開くため
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..config import get_settings
from ..models import User
from ..security import RateLimiter
from .deps import require_admin
from .materials import _disposition

router = APIRouter(prefix="/api", tags=["textbooks"])

# PDF の閲覧画面は Range 要求を何十回も出す。運用者だけなので大きくする（429 で読み込みが止まった）
textbooks_limiter = RateLimiter(max_calls=1200)


class TextbookOut(BaseModel):
    name: str
    size: int


def _listing() -> dict[str, tuple[str, int]]:
    """表示名（拡張子なし）→（ファイル名, 大きさ）。通常のファイルの .pdf だけ（リンクは除く）。"""
    root = get_settings().textbooks_path
    out: dict[str, tuple[str, int]] = {}
    if not root.is_dir():
        return out
    for p in sorted(root.iterdir()):
        if p.suffix.lower() == ".pdf" and p.is_file() and not p.is_symlink():
            out[p.stem] = (p.name, p.stat().st_size)
    return out


@router.get("/textbooks", response_model=list[TextbookOut])
def list_textbooks(user: User = Depends(require_admin)) -> list[TextbookOut]:
    textbooks_limiter.check(f"user:{user.id}")
    return [TextbookOut(name=n, size=s) for n, (_f, s) in _listing().items()]


@router.get("/textbooks/file")
def get_textbook(name: str, user: User = Depends(require_admin)) -> FileResponse:
    """教科書の PDF。Range 要求に応える。名前は一覧にあるものだけ。"""
    textbooks_limiter.check(f"user:{user.id}")
    found = _listing().get(name)
    if found is None:
        raise HTTPException(status_code=404, detail="教科書が見つかりません")
    return FileResponse(
        get_settings().textbooks_path / found[0],
        media_type="application/pdf",
        headers={
            "Content-Disposition": _disposition(found[0], "inline"),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-cache",
        },
    )
