"""パッチノート（spec「パッチノート」）。ログイン済みの全メンバーが読める。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import User
from .. import patch_notes as notes
from ..push import send_to_user
from .deps import get_current_user, require_admin

router = APIRouter(prefix="/api/patch-notes", tags=["patch-notes"])


@router.get("")
def list_patch_notes(response: Response, user: User = Depends(get_current_user)):
    """全件（新しい順）。通知用の旗は返さない。"""
    response.headers["Cache-Control"] = "no-store"
    return [{k: n[k] for k in ("id", "date", "title", "summary", "items")} for n in notes.load_notes()]


@router.post("/test-push")
def test_push(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """運用者の端末だけに、最新のパッチの通知を試しに送る（記録は残さない。全員には送らない）。"""
    note = notes.load_notes()[0]
    sent, _ = send_to_user(db, admin.id, title=f"【テスト】アプリを更新しました：{note['title']}", body=note["summary"],
                           url=f"/patch-notes#{note['id']}", tag=notes.TAG_PATCH)
    return {"sent": sent, "id": note["id"], "max_age_days": notes.MAX_AGE_DAYS}
