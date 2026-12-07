"""パッチノート（spec「パッチノート」）。データは patch_notes.json の1ファイル（新しい順）。

通知は取り消せない全員宛てなので、次のすべてを満たした時だけ送る:
- PATCH_NOTIFY_ID に、そのパッチの id が明示されている
- そのパッチに "notify": true が付いている
- そのパッチが一覧の中で最も新しい日付である
- そのパッチの日付から7日以内である（古いパッチを後から送らない）
- 受け取る設定がオン・深夜でない・まだ送っていない人にだけ（1人1回）
"""
from __future__ import annotations

import json
import logging
import re
import threading
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import Settings, get_settings
from .jobs.notify import JST, in_quiet_hours
from .models import PatchNotice, User
from .push import send_to_user

logger = logging.getLogger(__name__)
PATH = Path(__file__).with_name("patch_notes.json")
MAX_AGE_DAYS = 7
TAG_PATCH = "kadai-patch"
# 定期の _notify_job と _sync_job 経由の呼び出しが重なって二重送信・IntegrityError になるのを防ぐ
_PATCH_NOTIFY_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def load_notes() -> list[dict]:
    notes = json.loads(PATH.read_text(encoding="utf-8"))
    return sorted(notes, key=lambda n: n["date"], reverse=True)


def target_note(settings: Settings, today: date) -> dict | None:
    """通知してよいパッチ。条件を1つでも満たさなければ None（何も送らない）。"""
    wanted = (settings.patch_notify_id or "").strip()
    if not wanted:
        return None
    notes = load_notes()
    note = next((n for n in notes if n["id"] == wanted), None)
    if note is None or note.get("notify") is not True or not notes or note is not notes[0]:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", note["date"]):
        return None
    age = today - date.fromisoformat(note["date"])
    if age < timedelta(0) or age > timedelta(days=MAX_AGE_DAYS):
        return None
    return note


def notify_patch(factory: Callable[[], Session], *, now: datetime | None = None, settings: Settings | None = None,
                 sender=send_to_user) -> int:
    """対象のパッチを、まだ受け取っていない人に送る。送れた人数を返す。"""
    settings = settings or get_settings()
    now = now or datetime.now(timezone.utc)
    note = target_note(settings, now.astimezone(JST).date())
    if note is None:
        return 0
    sent_total = 0
    with _PATCH_NOTIFY_LOCK:
        with factory() as db:
            done = set(db.scalars(select(PatchNotice.user_id).where(PatchNotice.patch_id == note["id"])))
            for user in db.scalars(select(User).where(User.notify_patch.is_(True)).order_by(User.id)).all():
                if user.id in done or in_quiet_hours(now, user.quiet_start, user.quiet_end):
                    continue
                sent, _ = sender(db, user.id, title=f"アプリを更新しました：{note['title']}", body=note["summary"],
                                 url=f"/patch-notes#{note['id']}", tag=TAG_PATCH)
                if sent:
                    db.add(PatchNotice(user_id=user.id, patch_id=note["id"], sent_at=now))
                    db.commit()
                    sent_total += 1
    if sent_total:
        logger.info("パッチノートを通知した: id=%s 人数=%s", note["id"], sent_total)
    return sent_total
