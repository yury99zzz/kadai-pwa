"""メンバーの Canvas 連携の API（spec「メンバーのCanvas連携」「API設計」）。

- トークンはどのレスポンスにも含めない。ログにも出さない
- 入力の検証は自前で行う。pydantic の 422 は入力値をそのまま返すため、トークンが出てしまう
- トークンの送り先は CANVAS_BASE_URL に固定する（ユーザーから URL は受け取らない）
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..canvas.client import CanvasAuthError, CanvasClient, CanvasError
from ..canvas.token_crypto import encrypt_token, is_available
from ..config import get_settings
from ..db import SessionLocal, get_db
from ..jobs.member_sync import remove_link, sync_member_now
from ..jobs.token_expiry import read_expiry, set_link_expiry
from .submit import uses_admin_token
from ..models import CanvasBlock, CanvasIdentity, CanvasLink, SyncState, User
from ..schemas import CanvasLinkOut, CanvasRefreshOut
from ..security import RateLimiter, client_ip
from .deps import get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/me/canvas", tags=["canvas"])

# async の API では、DB への書き込みを別スレッドで行う（run_in_threadpool）。
# 1分ごとの取得ジョブは同じイベントループの上で、Canvas を待つ間も書き込みの錠を持っている。
# ここでループを止めたまま書き込もうとすると、ジョブが先に進めず錠も外れないので、
# busy_timeout（5秒）まで待って「database is locked」になる。別スレッドなら待つ間もジョブが進む

# 連携（トークンの確認）は同じIPから1分に10回まで。有効なトークンかを試す道具にさせない
canvas_link_limiter = RateLimiter()

# Canvas のアクセストークンは「数字~英数字」の形。貼り付け時の空白や改行は落とす
_TOKEN_RE = re.compile(r"^[A-Za-z0-9~_\-]{20,200}$")

# 裏で走らせている初回取得。参照を持っておかないと途中で回収されることがある
_background: set[asyncio.Task[Any]] = set()


def _client_factory(request: Request) -> Any:
    """テストで偽の Canvas に差し替えられるようにする。"""
    return getattr(request.app.state, "canvas_client_factory", None) or CanvasClient


def _session_factory(request: Request) -> Any:
    return getattr(request.app.state, "session_factory", None) or SessionLocal


def _to_out(link: CanvasLink | None, admin_token: bool = False) -> CanvasLinkOut:
    settings = get_settings()
    return CanvasLinkOut(
        available=bool(settings.canvas_base_url) and is_available(settings.canvas_token_key),
        linked=link is not None,
        status=None if link is None else link.status,
        linked_at=None if link is None else link.linked_at,
        initial_synced=link is not None and link.initial_synced_at is not None,
        last_sync_at=None if link is None else link.last_sync_at,
        expires_at=None if link is None else link.expires_at,
        auto_extend=True if link is None else link.auto_extend,
        last_extended_at=None if link is None else link.last_extended_at,
        extend_state=None if link is None else link.extend_state,
        admin_token=admin_token,
        token_page_url=f"{settings.canvas_base_url_clean}/profile/settings"
        if settings.canvas_base_url
        else None,
    )


def start_initial_sync(request: Request, user_id: int) -> None:
    """連携直後の初回取得を裏で始める。数十件の詳細を取ると数十秒かかることがある。"""

    async def run() -> None:
        try:
            await sync_member_now(
                _session_factory(request), user_id, client_factory=_client_factory(request)
            )
        except Exception:  # noqa: BLE001 - 裏の処理で落ちても次の1分ごとの取得で拾われる
            logger.exception("連携直後の初回取得に失敗: user_id=%s", user_id)

    task = asyncio.get_running_loop().create_task(run())
    _background.add(task)
    task.add_done_callback(_background.discard)


@router.get("", response_model=CanvasLinkOut)
def get_link(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> CanvasLinkOut:
    return _to_out(db.get(CanvasLink, user.id), uses_admin_token(db, user, get_settings()))


def lock_identity(db: Session, canvas_user_id: int, user_id: int | None = None) -> bool:
    """SQLiteの書き込み権を先に取り、重複判定と初回判定を直列化する。"""
    from sqlalchemy.dialects.sqlite import insert

    first = db.execute(insert(SyncState).values(
        key="registration_started", value="0"
    ).on_conflict_do_nothing()).rowcount == 1
    if db.get(CanvasBlock, canvas_user_id):
        raise HTTPException(403, "このCanvasアカウントは利用できません")
    owner = db.scalar(select(CanvasLink.user_id).where(CanvasLink.canvas_user_id == canvas_user_id))
    if owner is not None and owner != user_id:
        raise HTTPException(409, "これまでの端末でワンタイムコードを発行して追加してください")
    return first and db.scalar(select(User.id).limit(1)) is None


def remember_identity(db: Session, user_id: int, canvas_user_id: int) -> None:
    """連携を解除しても、削除した時にブロックできるように残す。"""
    from sqlalchemy.dialects.sqlite import insert

    db.execute(insert(CanvasIdentity).values(
        user_id=user_id, canvas_user_id=canvas_user_id
    ).on_conflict_do_nothing())


async def verify_canvas(request: Request) -> tuple[int, str, bool, datetime | None]:
    settings = get_settings()
    if not settings.canvas_base_url or not is_available(settings.canvas_token_key):
        raise HTTPException(status_code=503, detail="Canvas連携は準備中です")

    try:
        body = await request.json()
    except ValueError:
        body = None
    raw = body.get("token") if isinstance(body, dict) else None
    token = re.sub(r"\s+", "", raw) if isinstance(raw, str) else ""
    if not _TOKEN_RE.match(token):
        raise HTTPException(
            status_code=400,
            detail="トークンの形式が正しくありません。Canvasで発行したトークンをそのまま貼り付けてください",
        )

    # DB に書く前に Canvas で確かめる（確認中に DB の書き込みを抱えない）
    try:
        async with _client_factory(request)(settings.canvas_base_url_clean, token) as client:
            me = await client.fetch_self()
            # トークンの期限（3か月以内で本人が決める）。読めなくても連携はできる
            expiry_known, expires_at = await read_expiry(client)
    except CanvasAuthError:
        raise HTTPException(
            status_code=400, detail="トークンが正しくないか、期限が切れています"
        ) from None
    except (CanvasError, ValueError):
        raise HTTPException(
            status_code=502, detail="Canvasに接続できませんでした。少し待ってからやり直してください"
        ) from None
    try:
        if type(me["id"]) not in (str, int):
            raise ValueError
        canvas_user_id = int(me["id"])
        if not 0 < canvas_user_id < 2**63:
            raise ValueError
    except (KeyError, ValueError, TypeError, OverflowError):
        raise HTTPException(502, "Canvasの本人確認に失敗しました") from None
    return canvas_user_id, encrypt_token(token, settings.canvas_token_key), expiry_known, expires_at


@router.put("", response_model=CanvasLinkOut)
async def put_link(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CanvasLinkOut:
    """トークンを確かめて連携する。連携し直し（切れた後など）にも使う。"""
    canvas_link_limiter.check(client_ip(request))
    canvas_user_id, token_enc, expiry_known, expires_at = await verify_canvas(request)

    def save() -> CanvasLink:
        lock_identity(db, canvas_user_id, user.id)
        remember_identity(db, user.id, canvas_user_id)
        now = datetime.now(timezone.utc)
        link = db.get(CanvasLink, user.id)
        if link is not None and link.canvas_user_id != canvas_user_id:
            # 別の Canvas アカウントに付け替える時は、前の受講コースと取得元の記録を消して最初から
            remove_link(db, user.id)
            link = None
        if link is None:
            link = CanvasLink(user_id=user.id, canvas_user_id=canvas_user_id, linked_at=now)
            db.add(link)
        link.token_enc = token_enc
        link.auth_kind = "token"
        link.status = "ok"
        link.fail_count = 0
        link.retry_after = None
        link.last_error = None
        link.invalid_notified_at = None
        link.extend_state = None  # 貼り直したので、延長がうまくいっていない記録も消す
        link.next_sync_at = None  # すぐ取得する
        if expiry_known:
            set_link_expiry(link, expires_at, now)
        else:
            link.expiry_notified_stage = None
        db.commit()
        return link

    link = await run_in_threadpool(save)
    logger.info("Canvas と連携した: user_id=%s", user.id)

    start_initial_sync(request, user.id)
    return _to_out(link)


@router.patch("", response_model=CanvasLinkOut)
async def patch_link(
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CanvasLinkOut:
    """期限の自動延長のオン／オフ（本人）。入力の検証は自前で行う。"""
    try:
        body = await request.json()
    except ValueError:
        body = None
    value = body.get("auto_extend") if isinstance(body, dict) else None
    if not isinstance(value, bool):
        raise HTTPException(status_code=400, detail="auto_extend は true か false で指定してください")

    def save() -> CanvasLink | None:
        link = db.get(CanvasLink, user.id)
        if link is None:
            return None
        link.auto_extend = value
        if value:
            link.extend_state = None  # オンに戻したら、次の読み直しでもう一度試す
        db.commit()
        return link

    link = await run_in_threadpool(save)
    if link is None:
        raise HTTPException(status_code=404, detail="Canvasと連携していません")
    return _to_out(link)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def delete_link(db: Session = Depends(get_db), user: User = Depends(get_current_user)) -> Response:
    """連携を解除し、トークンをすぐ消す。自動で付いた提出済みの記録は残す。"""
    remove_link(db, user.id)
    db.commit()
    logger.info("Canvas 連携を解除した: user_id=%s", user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/refresh", response_model=CanvasRefreshOut)
async def refresh(
    request: Request, force: bool = False, user: User = Depends(get_current_user)
) -> CanvasRefreshOut:
    """アプリを開いた時・引っ張って更新した時に、自分の分だけすぐ取る（1分に1回まで）。

    force=true は提出した直後用で、間隔を10秒に縮める（提出済みをすぐ反映するため）。
    """
    result = await sync_member_now(
        _session_factory(request), user.id, client_factory=_client_factory(request), force=force
    )
    return CanvasRefreshOut(refreshed=result is not None)
