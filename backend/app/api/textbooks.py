"""共通の教材一覧・紙面別データと、Webログイン専用のPDF閲覧・保存。"""

import json
import re
import struct
from collections.abc import Iterator
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from ..config import get_settings
from ..models import User, UserSession
from ..security import RateLimiter
from ..textbook_answers import SCIENCE_ENGLISH_ANSWERS, SCIENCE_ENGLISH_TITLE
from ..textbook_vocab import SCIENCE_ENGLISH_VOCAB, VOCAB_LABEL
from .deps import bearer_token, get_current_user, get_current_user_and_session
from .materials import _disposition

router = APIRouter(prefix="/api", tags=["textbooks"])
textbooks_limiter = RateLimiter(max_calls=1200)


class TextbookOut(BaseModel):
    template_id: int
    name: str
    edition: int | None
    isbn: str
    order: int
    lesson: int | None = None
    companion: str | None = None
    page_mapping: str = "anchors-labels-physical"
    size: int = 0  # Webで配信中のファイルのサイズ。iOSの取り込み状態とは独立。


SCIENCE = 400
LESSONS = (3, 4, 5, 6, 8, 9, 10, 11, 12, 13)
CATALOG = [
    TextbookOut(template_id=100, order=1, edition=2, isbn="9781108567299",
                name="Unlock 2 - Listening Speaking and Critical Thinking - Second Edition"),
    TextbookOut(template_id=200, order=2, edition=2, isbn="9781108690270",
                name="Unlock 2 - Reading Writing and Critical Thinking - Second Edition"),
    *(TextbookOut(template_id=300 + n, order=30 + n, edition=3, isbn="9784758121842",
                  name=f"やさしい基礎生物学 第{n:02}回", lesson=n) for n in LESSONS),
    TextbookOut(template_id=SCIENCE, order=50, edition=None, isbn="9784791960378",
                name=SCIENCE_ENGLISH_TITLE, companion="science-english-vocab-answers"),
]


def _template_id(name: str) -> int | None:
    names = {book.name: book.template_id for book in CATALOG}
    names.update({
        "Unlock 2 Listening & Speaking": 100,
        "Unlock 2 Reading & Writing": 200,
        "理工系学生のための基礎英語Ⅰ": SCIENCE,
    })
    key = names.get(name)
    match = re.fullmatch(r"やさしい基礎生物学 第([0-9]{1,2})回(?:（\d+月\d+日）)?", name)
    if match and int(match[1]) in LESSONS:
        key = 300 + int(match[1])
    return key


def _published() -> dict[int, tuple[Path, int]]:
    """既存の配信ディレクトリから教材枠に一致する通常ファイルだけを選ぶ。"""
    root = Path(get_settings().materials_dir) / "textbooks"
    files: dict[int, tuple[Path, int]] = {}
    try:
        if root.is_symlink() or not root.is_dir():
            return files
        paths = sorted(root.iterdir())
    except OSError:
        return files
    for path in paths:
        if path.suffix.lower() != ".pdf":
            continue
        key = _template_id(path.stem)
        if key is None:
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            size = path.stat().st_size
            if size > 0:
                files[key] = (path, size)
        except OSError:
            continue
    return files


@router.get("/textbooks")
def list_textbooks(request: Request, user: User = Depends(get_current_user)) -> list[TextbookOut]:
    textbooks_limiter.check(f"user:{user.id}")
    files = _published()
    books = []
    for book in CATALOG:
        if book.template_id in files:
            path, size = files[book.template_id]
            book = book.model_copy(update={
                "name": path.stem if book.lesson else book.name,
                "size": 0 if bearer_token(request) else size,
            })
        books.append(book)
    return books


def _web_user(
    request: Request, auth: tuple[User, UserSession] = Depends(get_current_user_and_session),
) -> User:
    user, session = auth
    if session.is_ios or bearer_token(request):
        raise HTTPException(status_code=403, detail="Web版から利用してください")
    return user


@router.get("/textbooks/file")
def web_pdf(
    request: Request, id: int | None = None, name: str | None = None,
    download: bool = False, user: User = Depends(_web_user),
) -> FileResponse:
    """Webの閲覧はRange対応。保存はブラウザのダウンロード機能へ直接渡す。"""
    textbooks_limiter.check(f"user:{user.id}")
    files = _published()
    # 旧Web版のリンクも一覧との完全一致で解決し、入力からパスを組み立てない。
    found = files.get(id) if id is not None else next(
        (entry for entry in files.values() if entry[0].stem == name), None
    )
    if not found:
        raise HTTPException(status_code=404, detail="教科書が見つかりません")
    path, _ = found
    return FileResponse(path, media_type="application/pdf", headers={
        "Content-Disposition": _disposition(path.name, "attachment" if download else "inline"),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/textbooks/export")
def export_for_ios(
    id: int, request: Request, user: User = Depends(_web_user)
) -> StreamingResponse:
    """Webから手動で保存する専用ファイル。既存PDFの内容やファイル名は変更しない。"""
    textbooks_limiter.check(f"user:{user.id}")
    item = _published().get(id)
    if not item:
        raise HTTPException(status_code=404, detail="教科書が見つかりません")
    path, size = item
    answers = json.dumps(_answers(id), ensure_ascii=False, separators=(",", ":")).encode()
    if not 0 < size <= 512 * 1024 * 1024 or len(answers) > 1024 * 1024:
        raise HTTPException(status_code=413, detail="教材のサイズが取り込み上限を超えています")
    header = struct.pack(">8sIQI", b"STROKE02", id, size, len(answers))

    def stream() -> Iterator[bytes]:
        with path.open("rb") as source:
            yield header
            yield answers
            while chunk := source.read(1024 * 1024):
                yield chunk

    return StreamingResponse(stream(), media_type="application/octet-stream", headers={
        "Content-Disposition": _disposition(path.stem + ".strokebook"),
        "Content-Length": str(len(header) + len(answers) + size),
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@router.get("/textbooks/answers")
def get_textbook_answers(
    response: Response, id: int | None = None, name: str | None = None,
    user: User = Depends(get_current_user)
) -> dict[str, dict[str, list[str]]]:
    textbooks_limiter.check(f"user:{user.id}")
    response.headers["Cache-Control"] = "private, no-store"
    if id is None and name:
        id = _template_id(re.sub(r"\.pdf$", "", name, flags=re.IGNORECASE))
    return _answers(id)


def _answers(id: int | None) -> dict[str, dict[str, list[str]]]:
    if id == SCIENCE:
        merged = {page: dict(groups) for page, groups in SCIENCE_ENGLISH_ANSWERS.items()}
        for page, words in SCIENCE_ENGLISH_VOCAB.items():
            merged.setdefault(page, {})[VOCAB_LABEL] = words
        return merged
    return {}
