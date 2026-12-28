"""大学ポータルから取り込んだ情報の画面用 API。

- 休講・補講・教室変更：自分が選んだコースの分だけ
- 大学からのお知らせ：学生全体など多くの人に送られたものだけ（少人数宛は本人向けの可能性があるので出さない。
  運用者は全部見られ、出す・隠すを切り替えられる）
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal, get_db
from ..jobs import portal_sync, state
from ..models import PortalClassNotice, PortalMessage, User
from ..portal.parse import KIND_LABEL
from ..portal_overlay import describe, today_jst, when_text, withdrawn
from ..terms import course_term
from ..timetable import course_code_from_canvas
from .deps import get_current_user, require_admin
from .timetable import my_courses

router = APIRouter(prefix="/api/portal", tags=["portal"])
admin_router = APIRouter(prefix="/api/admin/portal", tags=["admin"], dependencies=[Depends(require_admin)])

# 宛先の学生がこの人数以上なら、多くの人あてのお知らせとしてメンバーに出す
PUBLIC_MIN_RECIPIENTS = 300


def visible_to_members(m: PortalMessage) -> bool:
    if m.visibility == "show":
        return m.detail_ok
    if m.visibility == "hide":
        return False
    return m.detail_ok and (m.recipients_students or 0) >= PUBLIC_MIN_RECIPIENTS


# ---- 休講・補講・教室変更 ----


class ClassNoticeOut(BaseModel):
    id: int
    kind: Literal["cancel", "makeup", "change"]
    kind_label: str
    course_id: int
    course_name: str
    text: str
    when: str
    slot_text: str
    date_from: str | None
    date_to: str | None
    new_rooms: str
    rooms_before: str
    reason: str
    remark: str
    posted_at: datetime | None


@router.get("/class-notices", response_model=list[ClassNoticeOut])
def my_class_notices(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[ClassNoticeOut]:
    """自分が選んだコースの、これからの休講・補講・教室変更（日付の近い順）。"""
    courses = my_courses(db, user)
    by_code: dict[str, list] = {}
    for c in courses:
        code = course_code_from_canvas(c.course_code)
        if code:
            by_code.setdefault(code, []).append(c)
    if not by_code:
        return []
    today = today_jst(datetime.now(timezone.utc))
    rows = db.execute(
        select(PortalClassNotice).where(
            PortalClassNotice.code.in_(by_code.keys()),
            PortalClassNotice.detail_ok.is_(True),
            PortalClassNotice.date_to >= today,
        )
    ).scalars()
    out: list[ClassNoticeOut] = []
    for n in rows:
        if withdrawn(n):
            continue
        for c in by_code.get(n.code or "", []):
            year = course_term(c).year
            if year is not None and n.year is not None and year != n.year:
                continue
            name = c.display_name or c.name
            out.append(
                ClassNoticeOut(
                    id=n.id,
                    kind=n.kind,  # type: ignore[arg-type]
                    kind_label=KIND_LABEL[n.kind],
                    course_id=c.id,
                    course_name=name,
                    text=describe(n, name),
                    when=when_text(n),
                    slot_text=n.slot_text,
                    date_from=n.date_from.isoformat() if n.date_from else None,
                    date_to=n.date_to.isoformat() if n.date_to else None,
                    new_rooms=n.new_rooms,
                    rooms_before=n.rooms_before,
                    reason=n.reason,
                    remark=n.remark,
                    posted_at=n.posted_at,
                )
            )
            break
    out.sort(key=lambda x: (x.date_from or "", x.course_name))
    return out


# ---- 大学からのお知らせ ----


class AttachmentOut(BaseModel):
    index: int
    name: str
    filename: str | None
    size: int | None
    available: bool


class MessageOut(BaseModel):
    id: int
    title: str
    sender: str
    received_at: datetime | None
    has_attachments: bool
    # 運用者だけに返す
    visible: bool | None = None
    visibility: str | None = None
    recipients_students: int | None = None
    detail_ok: bool | None = None


class MessageDetailOut(MessageOut):
    body: str
    urls: list[str]
    attachments: list[AttachmentOut]
    posted_to: datetime | None


def _attachments(m: PortalMessage) -> list[dict]:
    try:
        data = json.loads(m.attachments_json or "[]")
    except ValueError:
        return []
    return data if isinstance(data, list) else []


def _out(m: PortalMessage, admin: bool) -> MessageOut:
    out = MessageOut(
        id=m.id,
        title=m.title,
        sender=m.sender,
        received_at=m.received_at,
        has_attachments=bool(_attachments(m)),
    )
    if admin:
        out.visible = visible_to_members(m)
        out.visibility = m.visibility
        out.recipients_students = m.recipients_students
        out.detail_ok = m.detail_ok
    return out


def _get_visible(db: Session, user: User, message_id: int) -> PortalMessage:
    m = db.get(PortalMessage, message_id)
    if m is None or not (user.is_admin or visible_to_members(m)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "見つかりません")
    return m


@router.get("/messages", response_model=list[MessageOut])
def list_messages(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> list[MessageOut]:
    rows = db.execute(
        select(PortalMessage).order_by(PortalMessage.received_at.desc(), PortalMessage.id.desc()).limit(300)
    ).scalars()
    out = [_out(m, user.is_admin) for m in rows if user.is_admin or visible_to_members(m)]
    return out[:150]


@router.get("/messages/{message_id}", response_model=MessageDetailOut)
def get_message(
    message_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> MessageDetailOut:
    m = _get_visible(db, user, message_id)
    base = _out(m, user.is_admin)
    try:
        urls = [u for u in json.loads(m.urls_json or "[]") if isinstance(u, str)]
    except ValueError:
        urls = []
    return MessageDetailOut(
        **base.model_dump(),
        body=m.body,
        urls=urls,
        attachments=[
            AttachmentOut(
                index=i,
                name=str(a.get("name") or "添付ファイル"),
                filename=a.get("filename"),
                size=a.get("size"),
                available=bool(a.get("file")),
            )
            for i, a in enumerate(_attachments(m))
        ],
        posted_to=m.posted_to,
    )


@router.get("/messages/{message_id}/files/{index}")
def get_message_file(
    message_id: int, index: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> FileResponse:
    m = _get_visible(db, user, message_id)
    atts = _attachments(m)
    if not 0 <= index < len(atts) or not atts[index].get("file"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "見つかりません")
    a = atts[index]
    base = portal_sync.portal_files_dir().resolve()
    path = (base / str(a["file"])).resolve()
    if base not in path.parents or not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "見つかりません")
    filename = str(a.get("filename") or f"{a.get('name') or 'file'}{path.suffix}")
    # 拡張子だけを偽った HTML などもダウンロードに限定する。
    with path.open("rb") as stream:
        head = stream.read(8)
    media = "application/octet-stream"
    if filename.lower().endswith(".pdf") and head.startswith(b"%PDF-"):
        media = "application/pdf"
    elif filename.lower().endswith((".jpg", ".jpeg")) and head.startswith(b"\xff\xd8\xff"):
        media = "image/jpeg"
    elif filename.lower().endswith(".png") and head == b"\x89PNG\r\n\x1a\n":
        media = "image/png"
    disposition = "attachment" if media == "application/octet-stream" else "inline"
    return FileResponse(
        path,
        media_type=media,
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(filename, safe='')}",
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ---- 運用者 ----


class PortalStatusOut(BaseModel):
    enabled: bool
    running: bool
    sync_times: list[str]
    last_ok_at: datetime | None
    last_check_at: datetime | None
    last_error: str | None
    last_error_at: datetime | None
    auth_invalid: bool
    next_retry_at: datetime | None
    summary: dict | None
    notices_active: int
    messages_total: int
    messages_visible: int


@admin_router.get("/status", response_model=PortalStatusOut)
def portal_status(db: Session = Depends(get_db)) -> PortalStatusOut:
    s = get_settings()
    raw = state.get_value(db, portal_sync.LAST_SUMMARY)
    try:
        summary = json.loads(raw) if raw else None
    except ValueError:
        summary = None
    notices = db.execute(select(PortalClassNotice).where(PortalClassNotice.gone_at.is_(None))).scalars().all()
    messages = db.execute(select(PortalMessage)).scalars().all()
    return PortalStatusOut(
        enabled=s.portal_enabled,
        running=portal_sync.is_running(),
        sync_times=[f"{h:02d}:{m:02d}" for h, m in s.portal_sync_time_list],
        last_ok_at=state.get_dt(db, portal_sync.LAST_OK_AT),
        last_check_at=state.get_dt(db, portal_sync.LAST_CHECK_AT),
        last_error=state.get_value(db, portal_sync.LAST_ERROR),
        last_error_at=state.get_dt(db, portal_sync.LAST_ERROR_AT),
        auth_invalid=state.get_value(db, portal_sync.AUTH_INVALID) == "1",
        next_retry_at=state.get_dt(db, portal_sync.NEXT_RETRY_AT),
        summary=summary,
        notices_active=len(notices),
        messages_total=len(messages),
        messages_visible=sum(1 for m in messages if visible_to_members(m)),
    )


@admin_router.post("/sync", status_code=status.HTTP_202_ACCEPTED)
async def portal_sync_now(request: Request) -> dict[str, str]:
    """今すぐ取得（ログインできずに止まっていた時は、これで再開する）。終わるのを待たない。"""
    if not get_settings().portal_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, ".env に PORTAL_USER_ID と PORTAL_PASSWORD がありません")
    if portal_sync.is_running():
        raise HTTPException(status.HTTP_409_CONFLICT, "取得中です")
    # 1 分以内の連打は受け付けない（ポータルへの問い合わせを増やさない）
    factory = getattr(request.app.state, "session_factory", SessionLocal)
    with factory() as db:
        last = state.get_dt(db, portal_sync.LAST_CHECK_AT)
    if last is not None and datetime.now(timezone.utc) - last < timedelta(minutes=1):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "少し待ってからもう一度押してください")
    asyncio.get_running_loop().run_in_executor(
        None, lambda: portal_sync.run_portal_job(factory, force=True)
    )
    return {"status": "started"}


class VisibilityIn(BaseModel):
    visibility: Literal["auto", "show", "hide"]


@admin_router.put("/messages/{message_id}/visibility", status_code=status.HTTP_204_NO_CONTENT, response_class=Response)
def set_visibility(message_id: int, body: VisibilityIn, db: Session = Depends(get_db)) -> Response:
    m = db.get(PortalMessage, message_id)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "見つかりません")
    m.visibility = body.visibility
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

