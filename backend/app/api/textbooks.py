"""閲覧を許可されたメンバー向けの教科書 PDF（spec「教科書」）。

- 置き場所は `<MATERIALS_DIR>/textbooks/*.pdf`。サーバーに直接コピーする（数百MBなのでアプリ経由では上げない）
- URL に来た名前は、そのフォルダの一覧と照らすだけで、パスには使わない
- 少しずつ読めるよう Range 要求に応える（FileResponse が対応）。大きな PDF をスマホで開くため
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..config import get_settings
from ..models import User
from ..security import RateLimiter
from ..textbook_answers import SCIENCE_ENGLISH_ANSWERS, SCIENCE_ENGLISH_TITLE
from ..textbook_vocab import SCIENCE_ENGLISH_VOCAB, VOCAB_LABEL
from .deps import get_current_user
from .materials import _disposition

router = APIRouter(prefix="/api", tags=["textbooks"])

# PDF の閲覧画面は Range 要求を何十回も出すため、ユーザーごとの上限を大きくする
textbooks_limiter = RateLimiter(max_calls=1200)


class TextbookOut(BaseModel):
    name: str
    size: int
    cover_id: str | None = None


def _covers(names: list[str]) -> dict[str, tuple[str, Path]]:
    """PDF と同名の JPEG。分冊の授業は共通の表紙を一度だけ読む。"""
    root = get_settings().textbooks_path / "covers"
    if root.is_symlink() or not root.is_dir():
        return {}
    files: dict[Path, str] = {}
    result = {}
    for name in names:
        title = re.sub(r" 第\d+回（\d+月\d+日）$", "", name)
        path = root / f"{title}.jpg"
        try:
            if path not in files:
                if path.is_symlink() or not path.is_file() or path.stat().st_size > 2_000_000:
                    continue
                data = path.read_bytes()
                if not data.startswith(b"\xff\xd8\xff"):
                    continue
                files[path] = hashlib.sha256(data).hexdigest()
            result[name] = (files[path], path)
        except OSError:
            continue
    return result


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


def require_textbook_access(user: User = Depends(get_current_user)) -> User:
    if not user.can_view_textbooks:
        raise HTTPException(status_code=403, detail="教科書は、運営者が許可した人だけが見られます")
    return user


@router.get("/textbooks", response_model=list[TextbookOut], response_model_exclude_none=True)
def list_textbooks(user: User = Depends(get_current_user)) -> list[TextbookOut]:
    if not user.can_view_textbooks:
        return []
    textbooks_limiter.check(f"user:{user.id}")
    books = _listing()
    covers = _covers(list(books))
    return [TextbookOut(name=n, size=s, cover_id=covers[n][0] if n in covers else None)
            for n, (_f, s) in books.items()]


@router.get("/textbooks/cover")
def get_cover(id: str, user: User = Depends(require_textbook_access)) -> FileResponse:
    textbooks_limiter.check(f"user:{user.id}")
    for key, path in _covers(list(_listing())).values():
        if key == id:
            return FileResponse(path, media_type="image/jpeg",
                                headers={"Cache-Control": "private, no-store"})
    raise HTTPException(status_code=404, detail="表紙が見つかりません")


@router.get("/textbooks/answers")
def get_textbook_answers(
    name: str, response: Response, user: User = Depends(require_textbook_access)
) -> dict[str, dict[str, list[str]]]:
    """掲載中の基礎英語Ⅰの解答例を紙面ページ番号で返す。"""
    textbooks_limiter.check(f"user:{user.id}")
    response.headers["Cache-Control"] = "private, no-store"
    if name == SCIENCE_ENGLISH_TITLE and name in _listing():
        # 練習問題の解答例に、本文ページの単語の意味を足して返す
        merged = {page: dict(groups) for page, groups in SCIENCE_ENGLISH_ANSWERS.items()}
        for page, words in SCIENCE_ENGLISH_VOCAB.items():
            merged.setdefault(page, {})[VOCAB_LABEL] = words
        return merged
    return {}


@router.get("/textbooks/file")
def get_textbook(name: str, user: User = Depends(require_textbook_access)) -> FileResponse:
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
            "Cache-Control": "private, no-store",
        },
    )
