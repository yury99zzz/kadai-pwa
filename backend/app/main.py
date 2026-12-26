"""FastAPI の起動とスケジューラの登録。

uvicorn は必ずワーカー1つで動かす。複数にするとスケジューラも複数動き、
通知が二重に送られる（spec「システム構成・技術スタック」）。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import Depends, FastAPI, Response
from sqlalchemy.orm import Session

from .api import ios as ios_api, portal as portal_api, classic_quiz, admin, patch_notes as patch_notes_api, seat as seat_api, assignments, auth, canvas_link, materials, me, push, quiz, scheduled_submit, submit, syllabus as syllabus_api, textbooks, timetable as timetable_api, calendar as calendar_api, events as events_api
from .config import get_settings
from .api.deps import require_canvas_link
from .db import SessionLocal, get_db
from .jobs import state
from .jobs.notify import NotifyResult, run_notify_job
from .jobs.material_backup import run_material_backup_job
from .jobs.member_sync import run_member_sync
from .jobs.quiz_auto import run_auto
from .jobs.quiz_results import run_quiz_results_job, notify_quiz_answers, ensure_notice_start
from .patch_notes import notify_patch
from .jobs.scheduled_submit import run_scheduled_submit_job
from .jobs.sync import run_sync_job
from .jobs.timetable_sync import run_timetable_job
from .jobs.portal_sync import run_portal_job
from .jobs.portal_notify import notify_portal_notices
from .jobs.calendar_notify import notify_calendar_invites
from .jobs.unblock import run_unblock_job
from .locks import sync_job_lock
from .models import Invite, User
from .security import new_code

logger = logging.getLogger(__name__)
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
# httpx は INFO で URL を丸ごと残す。Canvas のログイン用の一時トークンや期限付きのダウンロードの URL が入るので出さない
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)


def _setup_file_log() -> None:
    """LOG_FILE があれば、ボリュームの中にもログを残す（5MB×5世代）。

    Docker のログはコンテナを作り直すと消えるので、デプロイの前に起きたことを後から調べられるように。
    """
    import os
    from logging.handlers import RotatingFileHandler

    path = os.environ.get("LOG_FILE")
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        handler = RotatingFileHandler(path, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    except OSError:
        logger.warning("ログのファイルを開けなかった: %s", path)
        return
    handler.setFormatter(logging.Formatter(LOG_FORMAT))
    logging.getLogger().addHandler(handler)


_setup_file_log()

# 最終取得がこれより古いと /healthz が 503 を返す。
# 取得間隔の延長は最大10分なので、延長中に誤警告は出ない（spec「運用・監視」）
HEALTH_STALE_SEC = 15 * 60
# 通知の判定（1分ごと）が、これより長く1度も問題なく終わっていなければ /healthz が 503 を返す
NOTIFY_STALE_SEC = 10 * 60


class NotifyHealth:
    """通知の判定が最後に問題なく終わった時刻。

    ワーカーは1つなのでメモリに持つ（DB に毎分書くと、取得ジョブの書き込みの錠を待つことになる）。
    起動した直後は、まだ1度も動いていなくても異常にしない。
    """

    def __init__(self) -> None:
        self.last_ok = datetime.now(timezone.utc)

    def age_sec(self, now: datetime) -> float:
        return (now - self.last_ok).total_seconds()


notify_health = NotifyHealth()


def ensure_bootstrap_invite(session_factory: Callable[[], Session]) -> None:
    """まだ誰も登録していなければ、最初の招待コードを1つ作ってログに出す。

    最初に登録した人が運用者になる。コードはログにしか出さないので、
    公開前に docker compose logs で確認して使う。
    """
    from sqlalchemy import func, select

    with session_factory() as db:
        has_user = db.execute(select(func.count()).select_from(User)).scalar_one() > 0
        has_invite = db.execute(select(func.count()).select_from(Invite)).scalar_one() > 0
        if has_user or has_invite:
            return
        code = new_code()
        db.add(Invite(code=code, max_uses=1))
        db.commit()
        logger.warning("最初の招待コード（運用者用、1回だけ使える）: %s", code)


async def _sync_job(session_factory: Callable[[], Session]) -> None:
    """スケジューラから呼ぶ取得ジョブ。例外は必ず内側で処理する。

    新しい課題などを見つけたら、次の定期判定（最大1分後）を待たずにその場で通知判定を
    行う（spec「課題の解放から1分以内に気づく」）。通知判定は同期処理なので別スレッドで回す。
    """
    needs_notify = False
    async with sync_job_lock():
        try:
            result = await run_sync_job(session_factory)
            needs_notify |= result is not None and result.needs_notify
        except Exception:  # noqa: BLE001 - ジョブが死ぬとスケジューラが止まるので握る
            logger.exception("取得ジョブで想定外の例外")
        # メンバーの連携分（高速取得・締切なしの確認・通常取得）。運用者の取得が失敗していても行う
        try:
            member = await run_member_sync(session_factory)
            needs_notify |= member is not None and member.needs_notify
        except Exception:  # noqa: BLE001
            logger.exception("メンバーの取得ジョブで想定外の例外")
    if needs_notify:
        await asyncio.to_thread(_notify_job, session_factory)


async def _material_backup_job(session_factory: Callable[[], Session]) -> None:
    """30分ごとの授業資料のバックアップ。例外は必ず内側で処理する。"""
    try:
        await run_material_backup_job(session_factory)
    except Exception:  # noqa: BLE001 - ジョブが死ぬとスケジューラが止まるので握る
        logger.exception("授業資料のバックアップで想定外の例外")


async def _unblock_job(session_factory: Callable[[], Session]) -> None:
    """5分ごとの解答表示版の作成。例外は必ず内側で処理する。"""
    try:
        await run_unblock_job(session_factory)
    except Exception:  # noqa: BLE001 - ジョブが死ぬとスケジューラが止まるので握る
        logger.exception("解答表示版のジョブで想定外の例外")


async def _scheduled_submit_job(session_factory: Callable[[], Session]) -> None:
    """30秒ごとの予約提出。例外は必ず内側で処理する。"""
    try:
        await run_scheduled_submit_job(session_factory)
    except Exception:  # noqa: BLE001 - ジョブが死ぬとスケジューラが止まるので握る
        logger.exception("予約提出のジョブで想定外の例外")


async def _timetable_job(session_factory: Callable[[], Session]) -> None:
    """学部時間割の取り込み。10 分ごとに「取る時刻か」を見るだけで、Google へは 1 日 1 回しか行かない。"""
    try:
        await asyncio.to_thread(run_timetable_job, session_factory)
    except Exception:  # noqa: BLE001 - ジョブが死ぬとスケジューラが止まるので握る
        logger.exception("時間割の取り込みジョブで想定外の例外")


async def _portal_job(session_factory: Callable[[], Session]) -> None:
    """大学ポータルの取り込み。10 分ごとに「取る時刻か」を見るだけで、ポータルへは決まった時刻にしか行かない。"""
    try:
        await asyncio.to_thread(run_portal_job, session_factory)
    except Exception:  # noqa: BLE001 - ジョブが死ぬとスケジューラが止まるので握る
        logger.exception("ポータルの取り込みジョブで想定外の例外")


def _portal_notify(session_factory: Callable[[], Session]) -> None:
    """深夜で待たせたポータルの通知を、明けてから送る。"""
    with session_factory() as db:
        notify_portal_notices(db, datetime.now(timezone.utc))
        db.commit()


def _calendar_notify(session_factory: Callable[[], Session]) -> None:
    """カレンダーの予定に選ばれた人へのお知らせ。"""
    with session_factory() as db:
        notify_calendar_invites(db, datetime.now(timezone.utc))
        db.commit()


def _notify_job(session_factory: Callable[[], Session]) -> None:
    """1分ごとの通知判定。DB だけを見る（Canvas には問い合わせない）。"""
    ok = True
    # 種類ごとに分けて実行する。1つが失敗しても、残りの通知は出す
    for step in (run_notify_job, notify_quiz_answers, notify_patch, _portal_notify, _calendar_notify):
        try:
            result = step(session_factory)
            if isinstance(result, NotifyResult) and result.errors:
                ok = False
        except Exception:  # noqa: BLE001 - ジョブが死ぬとスケジューラが止まるので握る
            ok = False
            logger.exception("通知ジョブで想定外の例外: %s", step.__name__)
    if ok:
        notify_health.last_ok = datetime.now(timezone.utc)


async def _quiz_results_job(session_factory: Callable[[], Session]) -> None:
    try:
        await run_quiz_results_job(session_factory)
        await run_auto(session_factory, get_settings())
        await asyncio.to_thread(notify_quiz_answers, session_factory)
    except Exception as exc:
        logger.warning("小テスト結果の監視失敗: %s", type(exc).__name__)


@asynccontextmanager
async def lifespan(app_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    logger.info("起動: sync_interval=%s秒", settings.sync_interval_sec)

    # テストから差し替えられるようにする（既定は本番の SessionLocal）
    session_factory = getattr(app_.state, "session_factory", SessionLocal)
    ensure_bootstrap_invite(session_factory)

    # スケジューラは起動ごとに作る（同じプロセスで2回起動してもジョブが衝突しない）
    scheduler = AsyncIOScheduler(timezone="UTC")
    app_.state.scheduler = scheduler
    if settings.quiz_sharing_enabled:
        await asyncio.to_thread(ensure_notice_start, session_factory)
        scheduler.add_job(_quiz_results_job, "interval", args=[session_factory], seconds=60,
            id="quiz_results", max_instances=1, coalesce=True, misfire_grace_time=30,
            next_run_time=datetime.now(timezone.utc) + timedelta(seconds=10))
    scheduler.add_job(
        _sync_job,
        "interval",
        args=[session_factory],
        seconds=settings.sync_interval_sec,
        id="sync",
        # 処理が1分を超えても同じジョブが重ならないようにする
        max_instances=1,
        coalesce=True,
        # 既定の1秒では、VM が忙しい時（画面のビルド中など）に1秒遅れただけで
        # その回が飛ばされていた。1分以内に気づく要件のため、30秒までの遅れなら実行する
        misfire_grace_time=30,
        # 起動直後に1回走らせる
        next_run_time=datetime.now(timezone.utc),
    )
    scheduler.add_job(
        _notify_job,
        "interval",
        args=[session_factory],
        seconds=60,  # 通知の判定は1分ごと（spec「通知仕様」）
        id="notify",
        max_instances=1,
        coalesce=True,
        # 既定の1秒では、VM が忙しい時（画面のビルド中など）に1秒遅れただけで
        # その回が飛ばされていた。1分以内に気づく要件のため、30秒までの遅れなら実行する
        misfire_grace_time=30,
    )
    scheduler.add_job(
        _scheduled_submit_job,
        "interval",
        args=[session_factory],
        seconds=30,
        id="scheduled_submit",
        max_instances=1,
        coalesce=True,
        misfire_grace_time=30,
    )
    if settings.material_backup_enabled:
        scheduler.add_job(
            _material_backup_job,
            "interval",
            args=[session_factory],
            minutes=30,
            id="material_backup",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
            next_run_time=datetime.now(timezone.utc) + timedelta(seconds=45),
        )
    if settings.unblock_course_id_list:
        scheduler.add_job(
            _unblock_job,
            "interval",
            args=[session_factory],
            minutes=5,
            id="unblock",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
            next_run_time=datetime.now(timezone.utc) + timedelta(seconds=20),
        )
    if settings.timetable_enabled:
        scheduler.add_job(
            _timetable_job,
            "interval",
            args=[session_factory],
            minutes=10,
            id="timetable",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=120,
            # 起動直後にも 1 回見る（まだ一度も取れていなければ、そこで取る）
            next_run_time=datetime.now(timezone.utc) + timedelta(seconds=45),
        )
    if settings.portal_enabled:
        scheduler.add_job(
            _portal_job,
            "interval",
            args=[session_factory],
            minutes=10,
            id="portal",
            max_instances=1,
            coalesce=True,
            misfire_grace_time=120,
            next_run_time=datetime.now(timezone.utc) + timedelta(seconds=60),
        )
    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(title="課題リマインダーPWA", lifespan=lifespan)

# 授業・課題のデータを返すものは、Canvas と連携した人（と運用者）だけ
linked_only = [Depends(require_canvas_link)]
app.include_router(auth.router)
app.include_router(me.router)
app.include_router(canvas_link.router)
app.include_router(assignments.router, dependencies=linked_only)
app.include_router(submit.router, dependencies=linked_only)
app.include_router(quiz.router, dependencies=linked_only)
app.include_router(classic_quiz.router, dependencies=linked_only)
app.include_router(scheduled_submit.router, dependencies=linked_only)
app.include_router(materials.router, dependencies=linked_only)
app.include_router(textbooks.router, dependencies=linked_only)
app.include_router(timetable_api.router, dependencies=linked_only)
app.include_router(calendar_api.router, dependencies=linked_only)
app.include_router(calendar_api.admin_router)
app.include_router(events_api.router, dependencies=linked_only)
app.include_router(portal_api.router, dependencies=linked_only)
app.include_router(portal_api.admin_router)
app.include_router(syllabus_api.router, dependencies=linked_only)
app.include_router(push.router)
app.include_router(admin.router)
app.include_router(patch_notes_api.router)
app.include_router(ios_api.router)
# 席決めページ（ログイン不要。課題アプリのデータには触れない）
app.include_router(seat_api.router)


# UptimeRobot などの監視は既定で HEAD を投げてくるので、HEAD も受ける
@app.api_route("/healthz", methods=["GET", "HEAD"])
def healthz(response: Response, db: Session = Depends(get_db)) -> dict[str, object]:
    """死活監視用。最終取得が15分以上前か、通知の判定が10分以上うまく終わっていなければ 503 を返す。"""
    now = datetime.now(timezone.utc)
    stale = state.stale_seconds(db, now)
    token_invalid = state.is_token_invalid(db)

    notify_age = notify_health.age_sec(now)
    ok = (
        not token_invalid
        and stale is not None
        and stale < HEALTH_STALE_SEC
        and notify_age < NOTIFY_STALE_SEC
    )
    if not ok:
        response.status_code = 503
    return {
        "status": "ok" if ok else "stale",
        "last_sync_age_sec": None if stale is None else int(stale),
        "last_notify_age_sec": int(notify_age),
        "token_invalid": token_invalid,
        "fail_count": state.get_int(db, state.FAIL_COUNT),
    }
