"""大学ポータルの取り込み（日本時間の朝 7 時と夕方 17 時。PORTAL_SYNC_TIMES）。

流れ: ログイン → 教務掲示一覧（学部全体の休講・補講・時間割変更）→ 新しい掲示だけ詳細 →
メッセージ受信一覧（お知らせ）→ 新しいお知らせだけ詳細（添付ファイルも保存）→ ログアウト。

守ること（CLAUDE.md）:
- 読むだけ。申請・登録・送信・削除・既読/未読の切り替えはしない（お知らせの詳細を開くとポータル上で既読になる）
- 問い合わせは少なく：決まった時刻だけ。失敗したら 30 分後に 1 回だけやり直し、だめなら次の時刻まで待つ
- ログインできない時（ID・パスワードの誤り）は、運用者が「再開」するまで止まる（ロックを避ける）
- ID・パスワードはログ・画面・DB に出さない
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import PortalClassNotice, PortalMessage
from ..portal import parse
from ..portal.client import FetchedFile, PortalAuthError, PortalClient, PortalError
from . import state

logger = logging.getLogger(__name__)

JST = ZoneInfo("Asia/Tokyo")

# sync_state のキー
LAST_OK_AT = "portal_last_ok_at"
LAST_CHECK_AT = "portal_last_check_at"
LAST_ERROR = "portal_last_error"
LAST_ERROR_AT = "portal_last_error_at"
FAIL_COUNT = "portal_fail_count"
NEXT_RETRY_AT = "portal_next_retry_at"
AUTH_INVALID = "portal_auth_invalid"
LAST_SUMMARY = "portal_last_summary"
WARNED_AT = "portal_warned_at"

RETRY_AFTER = timedelta(minutes=30)
# お知らせの本文を取るのは、受け取ってからこの日数以内のものだけ（初回に古いものまで開かない）
MESSAGE_DETAIL_DAYS = 45
# 1 回の取り込みで開くお知らせの詳細の上限
MAX_MESSAGE_DETAILS = 40
MESSAGE_KIND = "お知らせ"
# 一覧が急に空になった時、前回これより多く出ていたら「消えた」とはみなさない（画面の異常の疑い）
EMPTY_GUARD = 20

_run_lock = threading.Lock()


def academic_year(now: datetime) -> int:
    local = now.astimezone(JST)
    return local.year if local.month >= 4 else local.year - 1


# ---- いつ取るか ----------------------------------------------------------------


def latest_slot(now: datetime, times: list[tuple[int, int]]) -> datetime:
    """now 以前で一番新しい取得時刻（UTC）。"""
    local = now.astimezone(JST)
    candidates: list[datetime] = []
    for days in (0, 1):
        base = local - timedelta(days=days)
        for h, m in times:
            t = base.replace(hour=h, minute=m, second=0, microsecond=0)
            if t <= local:
                candidates.append(t)
    return max(candidates).astimezone(timezone.utc)


def is_due(db: Session, now: datetime, times: list[tuple[int, int]]) -> bool:
    if state.get_value(db, AUTH_INVALID) == "1":
        return False
    retry_at = state.get_dt(db, NEXT_RETRY_AT)
    if retry_at is not None:
        return now >= retry_at
    if state.get_dt(db, LAST_OK_AT) is None and state.get_dt(db, LAST_CHECK_AT) is None:
        return True  # まだ一度も取っていない
    last = state.get_dt(db, LAST_CHECK_AT)
    return last is None or last < latest_slot(now, times)


# ---- 反映 --------------------------------------------------------------------


@dataclass
class SyncSummary:
    notices_total: int = 0
    notices_new: int = 0
    notice_details: int = 0
    notices_gone: int = 0
    messages_new: int = 0
    message_details: int = 0
    files: int = 0
    requests: int = 0
    errors: list[str] = field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(self.__dict__, ensure_ascii=False)


def _apply_notice(n: PortalClassNotice, c: parse.ClassNotice) -> None:
    n.kind = c.kind
    n.code = c.code
    n.year = c.year
    n.course_name = c.course_name
    n.slot_text = c.slot_text
    n.weekday = c.weekday
    n.period_no = c.period_no if c.period_no is None or 1 <= c.period_no <= 7 else None
    n.teachers = c.teachers
    n.rooms_before = c.rooms_before
    n.period_text = c.period_text
    n.dates_json = json.dumps([d.isoformat() for d in c.dates])
    n.is_range = c.is_range
    n.date_from = c.date_from
    n.date_to = c.date_to
    n.new_period = c.new_period
    n.new_slot_text = c.new_slot_text
    n.new_rooms = c.new_rooms
    n.new_teachers = c.new_teachers
    n.reason = c.reason
    n.makeup_info = c.makeup_info
    n.remark = c.remark
    n.sender = c.sender
    n.detail_ok = True


def apply_kkir(
    db: Session,
    rows: list[parse.KkirRow],
    details: dict[str, parse.KkirDetail],
    total: int,
    now: datetime,
    summary: SyncSummary,
) -> None:
    known = {n.key: n for n in db.execute(select(PortalClassNotice)).scalars()}
    seen: set[str] = set()
    fallback_year = academic_year(now)
    for r in rows:
        seen.add(r.key)
        n = known.get(r.key)
        if n is None:
            n = PortalClassNotice(
                key=r.key,
                kind=r.kind,
                course_name=r.course_name,
                slot_text=r.slot_text,
                teachers=r.teachers,
                summary=r.summary,
                posted_at=r.posted_at,
                first_seen_at=now,
                last_seen_at=now,
            )
            db.add(n)
            known[r.key] = n
            summary.notices_new += 1
        n.last_seen_at = now
        n.gone_at = None
        d = details.get(r.key)
        if d is not None and not n.detail_ok:
            _apply_notice(n, parse.build_notice(r, d, fallback_year))
            summary.notice_details += 1
    summary.notices_total = total
    complete = len(seen) >= total
    active_before = sum(1 for n in known.values() if n.gone_at is None and n.key not in seen)
    if complete and not (total == 0 and active_before > EMPTY_GUARD):
        for n in known.values():
            if n.key not in seen and n.gone_at is None:
                n.gone_at = now
                summary.notices_gone += 1
    db.flush()


_SAFE_EXT = re.compile(r"^\.[0-9A-Za-z]{1,8}$")


def _save_file(dir_: Path, msg_id: int, i: int, f: FetchedFile) -> str:
    ext = Path(f.filename or "").suffix.lower()
    if not _SAFE_EXT.match(ext):
        ext = ".bin"
    name = f"{msg_id}_{i}{ext}"
    dir_.mkdir(parents=True, exist_ok=True)
    (dir_ / name).write_bytes(f.content)
    return name


def apply_messages(
    db: Session,
    rows: list[parse.MessageRow],
    details: dict[int, tuple[parse.MessageDetail, list[FetchedFile | None]]],
    now: datetime,
    files_dir: Path,
    summary: SyncSummary,
) -> None:
    known = {m.msg_id: m for m in db.execute(select(PortalMessage)).scalars()}
    for r in rows:
        if r.kind != MESSAGE_KIND:
            continue  # 学生呼出・伝言は本人あての連絡なので保存しない
        m = known.get(r.msg_id)
        if m is None:
            m = PortalMessage(
                msg_id=r.msg_id, title=r.title, sender=r.sender, received_at=r.received_at, first_seen_at=now
            )
            db.add(m)
            known[r.msg_id] = m
            summary.messages_new += 1
        got = details.get(r.msg_id)
        if got is None or m.detail_ok:
            continue
        detail, files = got
        m.title = detail.title or r.title
        m.sender = detail.sender or r.sender
        m.body = detail.body
        m.urls_json = json.dumps(detail.urls, ensure_ascii=False)
        atts = []
        for i, (a, f) in enumerate(zip(detail.attachments, files, strict=True)):
            entry: dict[str, object] = {"name": a.name, "file": None, "filename": None, "size": None}
            if f is not None:
                entry["file"] = _save_file(files_dir, r.msg_id, i, f)
                entry["filename"] = f.filename
                entry["size"] = len(f.content)
                summary.files += 1
            atts.append(entry)
        m.attachments_json = json.dumps(atts, ensure_ascii=False)
        m.posted_from = detail.posted_from
        m.posted_to = detail.posted_to
        m.recipients_students = detail.recipients_students
        m.detail_ok = True
        m.fetched_at = now
        summary.message_details += 1
    db.flush()


def want_message_detail(db: Session, now: datetime) -> Callable[[parse.MessageRow], bool]:
    done = {
        mid for (mid,) in db.execute(select(PortalMessage.msg_id).where(PortalMessage.detail_ok.is_(True))).all()
    }
    cutoff = now - timedelta(days=MESSAGE_DETAIL_DAYS)

    def want(r: parse.MessageRow) -> bool:
        return r.kind == MESSAGE_KIND and r.msg_id not in done and (r.received_at is None or r.received_at >= cutoff)

    return want


def want_notice_detail(db: Session) -> Callable[[parse.KkirRow], bool]:
    done = {k for (k,) in db.execute(select(PortalClassNotice.key).where(PortalClassNotice.detail_ok.is_(True))).all()}
    return lambda r: r.key not in done


# ---- 実行 --------------------------------------------------------------------


@dataclass
class PortalOutcome:
    status: str  # ok / partial / failed / auth_invalid / disabled / busy / not_due
    summary: SyncSummary | None = None
    message: str = ""


def _record_failure(db: Session, now: datetime, message: str) -> None:
    fails = state.get_int(db, FAIL_COUNT) + 1
    state.set_value(db, FAIL_COUNT, str(fails))
    state.set_value(db, LAST_ERROR, message[:500])
    state.set_dt(db, LAST_ERROR_AT, now)
    # 1 回目の失敗だけ 30 分後にやり直す。続けて失敗したら次の決まった時刻まで待つ
    if fails == 1:
        state.set_dt(db, NEXT_RETRY_AT, now + RETRY_AFTER)
    else:
        state.set_value(db, NEXT_RETRY_AT, None)


def sync_portal(db: Session, client: PortalClient, now: datetime, files_dir: Path) -> PortalOutcome:
    """取得 → 反映。成功・失敗の記録まで行う。呼び出し側がコミットする。"""
    state.set_dt(db, LAST_CHECK_AT, now)
    summary = SyncSummary()
    try:
        client.login()
        rows, details, total = client.kkir_all(want_notice_detail(db))
        apply_kkir(db, rows, details, total, now, summary)
        try:
            mrows, mdetails = client.messages(want_message_detail(db, now), MAX_MESSAGE_DETAILS)
            apply_messages(db, mrows, mdetails, now, files_dir, summary)
        except (PortalError, parse.PortalLayoutError) as e:
            # お知らせが読めなくても、休講・教室変更は反映する
            summary.errors.append(f"お知らせ: {e}")
            logger.warning("ポータルのお知らせを読めない: %s", e)
    except PortalAuthError as e:
        state.set_value(db, AUTH_INVALID, "1")
        _record_failure(db, now, str(e))
        summary.requests = client.requests
        return PortalOutcome("auth_invalid", summary, str(e))
    except (PortalError, parse.PortalLayoutError) as e:
        _record_failure(db, now, str(e))
        summary.requests = client.requests
        return PortalOutcome("failed", summary, str(e))
    summary.requests = client.requests
    state.set_dt(db, LAST_OK_AT, now)
    state.set_value(db, FAIL_COUNT, "0")
    state.set_value(db, LAST_ERROR, "; ".join(summary.errors)[:500] or None)
    state.set_value(db, NEXT_RETRY_AT, None)
    state.set_value(db, LAST_SUMMARY, summary.to_json())
    return PortalOutcome("partial" if summary.errors else "ok", summary)


def make_client() -> PortalClient:
    s = get_settings()
    return PortalClient(
        s.portal_base_url, s.portal_user_id, s.portal_password, interval=s.portal_request_interval_sec
    )


def run_portal_job(
    session_factory: Callable[[], Session],
    *,
    now: datetime | None = None,
    force: bool = False,
    client_factory: Callable[[], PortalClient] = make_client,
) -> PortalOutcome:
    """スケジューラ（10 分ごと）と運用者の「今すぐ取得」から呼ぶ。時刻でなければ何もしない。"""
    settings = get_settings()
    if not settings.portal_enabled:
        return PortalOutcome("disabled")
    if not _run_lock.acquire(blocking=False):
        return PortalOutcome("busy")
    try:
        now = now or datetime.now(timezone.utc)
        with session_factory() as db:
            if not force and not is_due(db, now, settings.portal_sync_time_list):
                return PortalOutcome("not_due")
            if force:
                state.set_value(db, AUTH_INVALID, "0")
                state.set_value(db, NEXT_RETRY_AT, None)
            files_dir = Path(settings.materials_dir) / "portal"
            with client_factory() as client:
                outcome = sync_portal(db, client, now, files_dir)
            db.commit()
            logger.info(
                "ポータルの取り込み: %s %s", outcome.status, outcome.summary.to_json() if outcome.summary else ""
            )
            from .portal_notify import notify_portal_notices, warn_portal_problem

            notify_portal_notices(db, now)
            warn_portal_problem(db, now)
            db.commit()
            return outcome
    finally:
        _run_lock.release()


def is_running() -> bool:
    return _run_lock.locked()


def portal_files_dir() -> Path:
    return Path(get_settings().materials_dir) / "portal"


def notice_dates(n: PortalClassNotice) -> list[date]:
    try:
        return [date.fromisoformat(x) for x in json.loads(n.dates_json or "[]")]
    except (ValueError, TypeError):
        return []
