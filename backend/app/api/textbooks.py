"""教科書の書誌情報と紙面別の補助データ。PDF・表紙にはアクセスしない。"""

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from ..models import User
from ..security import RateLimiter
from ..textbook_answers import SCIENCE_ENGLISH_ANSWERS, SCIENCE_ENGLISH_TITLE
from ..textbook_vocab import SCIENCE_ENGLISH_VOCAB, VOCAB_LABEL
from .deps import get_current_user

router = APIRouter(prefix="/api", tags=["textbooks"])
textbooks_limiter = RateLimiter(max_calls=120)


class TextbookOut(BaseModel):
    template_id: int
    name: str
    edition: int | None
    isbn: str
    order: int
    lesson: int | None = None
    companion: str | None = None
    page_mapping: str = "anchors-labels-physical"
    size: int = 0  # 旧クライアント互換。実サイズは端末で取得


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


@router.get("/textbooks")
def list_textbooks(user: User = Depends(get_current_user)) -> list[TextbookOut]:
    textbooks_limiter.check(f"user:{user.id}")
    return CATALOG


@router.get("/textbooks/answers")
def get_textbook_answers(
    id: int, response: Response, user: User = Depends(get_current_user)
) -> dict[str, dict[str, list[str]]]:
    textbooks_limiter.check(f"user:{user.id}")
    response.headers["Cache-Control"] = "private, no-store"
    if id == SCIENCE:
        merged = {page: dict(groups) for page, groups in SCIENCE_ENGLISH_ANSWERS.items()}
        for page, words in SCIENCE_ENGLISH_VOCAB.items():
            merged.setdefault(page, {})[VOCAB_LABEL] = words
        return merged
    return {}
