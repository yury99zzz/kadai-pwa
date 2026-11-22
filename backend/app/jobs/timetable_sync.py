"""学部時間割の取り込み（毎日 1 回、日本時間の昼に確認する）。

流れ: Sheets API で読む → 解析 → DB に反映 → 前回との差分（timetable_changes）を記録。
差分の通知は別（jobs/timetable_notify）。Google への問い合わせは 1 日 1 回（失敗時だけ間隔を延ばして再試行）。

守ること:
- 初回（その年度の行がまだ無い）は変更の記録を作らない（全部が「追加」になって通知が洪水になるため）
- シートが壊れた・途中で切れた疑いがあるとき（行が半分以下になった）は、何も反映せずに失敗にする
- 一度に大きく変わったとき（行の 3 割以上）は反映するが、通知は出さない（シートの作り直しの可能性）
- シート全体のハッシュが前回と同じなら、解析も DB の更新もしない
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..google_sheets import GoogleAuthError, GoogleError, SheetData, SheetsClient, year_from_title
from ..models import TimetableChange, TimetableRow
from ..timetable import (
    RoomSpec,
    TimetableEntry,
    TimetableParseError,
    display_rooms,
    parse_sheet_values,
)
from . import state

logger = logging.getLogger(__name__)

JST = ZoneInfo("Asia/Tokyo")

# sync_state のキー
LAST_OK_AT = "timetable_last_ok_at"
LAST_CHECK_AT = "timetable_last_check_at"
LAST_ERROR = "timetable_last_error"
LAST_ERROR_AT = "timetable_last_error_at"
FAIL_COUNT = "timetable_fail_count"
NEXT_RETRY_AT = "timetable_next_retry_at"
SHEET_HASH = "timetable_sheet_hash"
LAST_SUMMARY = "timetable_last_summary"
AUTH_INVALID = "timetable_auth_invalid"

RETRY_BASE_SEC = 30 * 60
RETRY_MAX_SEC = 6 * 3600
# 行が半分以下になったら、シートが壊れたとみて反映しない
SHRINK_RATIO = 0.5
# 行の 3 割以上が一度に変わったら、通知を出さない
MASS_CHANGE_RATIO = 0.3
MIN_ROWS_FOR_GUARDS = 100


@dataclass
class ApplyResult:
    year: int
    first_import: bool = False
    total: int = 0
    added: int = 0
    removed: int = 0
    changed: int = 0
    suspicious: bool = False  # 一度に大きく変わった。変更は記録するが通知しない
    changes: list[TimetableChange] = field(default_factory=list)

    def summary(self) -> str:
        return json.dumps(
            {
                "year": self.year,
                "first_import": self.first_import,
                "total": self.total,
                "added": self.added,
                "removed": self.removed,
                "changed": self.changed,
                "suspicious": self.suspicious,
            },
            ensure_ascii=False,
        )


class TimetableShrunkError(TimetableParseError):
    """取れた行が前回の半分以下。シートの一部だけが読めた疑いがあるので反映しない。"""


def _entry_label(e: TimetableEntry) -> str:
    return f"{e.name} {e.slot_text} {display_rooms(e.rooms, e.period.quarter)}".strip()


def _row_label(r: TimetableRow) -> str:
    rooms = display_rooms(RoomSpec.from_json(r.rooms_json), r.quarter)
    return f"{r.name} {r.slot_text} {rooms}".strip()


def _apply_fields(row: TimetableRow, e: TimetableEntry, now: datetime) -> None:
    row.dept = e.dept
    row.name = e.name
    row.teachers = e.teachers
    row.period_text = e.period.text
    row.quarter = e.period.quarter
    row.half = e.period.half
    row.intensive = e.period.intensive
    row.slot_text = e.slot_text
    row.weekday = e.slot[0] if e.slot else None
    row.period_no = e.slot[1] if e.slot else None
    row.grade = e.grade
    row.campus = e.campus
    row.rooms_raw = e.rooms_raw
    row.rooms_kind = e.rooms.kind
    row.rooms_json = e.rooms.to_json()
    row.restriction = e.restriction
    row.updated_label = e.updated_label
    row.row_hash = e.row_hash
    row.is_active = True
    row.last_seen_at = now


def apply_entries(db: Session, entries: list[TimetableEntry], year: int, now: datetime) -> ApplyResult:
    """解析した行を DB に反映し、差分を timetable_changes に記録する。呼び出し側がコミットする。"""
    existing = {
        (r.year, r.code, r.seq, r.nth): r
        for r in db.execute(select(TimetableRow).where(TimetableRow.year == year)).scalars()
    }
    active_before = sum(1 for r in existing.values() if r.is_active)
    result = ApplyResult(year=year, first_import=not existing, total=len(entries))

    if active_before >= MIN_ROWS_FOR_GUARDS and len(entries) < active_before * SHRINK_RATIO:
        raise TimetableShrunkError(
            f"行が {active_before} から {len(entries)} に減った。シートが壊れた疑いがあるので反映しない"
        )

    def record(code: str, seq: int, nth: int, field_: str, old: str | None, new: str | None) -> None:
        ch = TimetableChange(
            year=year, code=code, seq=seq, nth=nth, field=field_,
            old_value=old, new_value=new, detected_at=now,
        )
        result.changes.append(ch)

    seen: set[tuple[int, str, int, int]] = set()
    changed_rows = 0
    for e in entries:
        seen.add(e.key)
        row = existing.get(e.key)
        if row is None:
            db.add(_new_row(e, now))
            result.added += 1
            if not result.first_import:
                record(e.code, e.seq, e.nth, "added", None, _entry_label(e))
            continue
        if row.row_hash == e.row_hash and row.is_active:
            row.last_seen_at = now
            continue
        # 内容が変わった（または一度消えて戻ってきた）
        if not result.first_import:
            if not row.is_active:
                record(e.code, e.seq, e.nth, "added", None, _entry_label(e))
            else:
                if row.rooms_json != e.rooms.to_json():
                    old_room = display_rooms(RoomSpec.from_json(row.rooms_json), row.quarter)
                    record(e.code, e.seq, e.nth, "rooms", old_room, display_rooms(e.rooms, e.period.quarter))
                if row.slot_text != e.slot_text:
                    record(e.code, e.seq, e.nth, "slot", row.slot_text, e.slot_text)
                if row.period_text != e.period.text:
                    record(e.code, e.seq, e.nth, "period", row.period_text, e.period.text)
                if row.teachers != e.teachers:
                    record(e.code, e.seq, e.nth, "teachers", row.teachers, e.teachers)
        _apply_fields(row, e, now)
        changed_rows += 1
    result.changed = changed_rows

    for key, row in existing.items():
        if key not in seen and row.is_active:
            row.is_active = False
            result.removed += 1
            if not result.first_import:
                record(row.code, row.seq, row.nth, "removed", _row_label(row), None)

    touched = result.added + result.removed + result.changed
    if (
        not result.first_import
        and max(active_before, 1) >= MIN_ROWS_FOR_GUARDS
        and touched >= active_before * MASS_CHANGE_RATIO
    ):
        result.suspicious = True
        for ch in result.changes:
            ch.notified_at = now  # 通知しない印（通知判定の対象から外す）

    db.add_all(result.changes)
    db.flush()
    return result


def _new_row(e: TimetableEntry, now: datetime) -> TimetableRow:
    row = TimetableRow(year=e.year, code=e.code, seq=e.seq, nth=e.nth, first_seen_at=now)
    _apply_fields(row, e, now)
    return row


# ---- いつ取るか ----------------------------------------------------------------


def todays_run_time(now: datetime, hour: int, minute: int) -> datetime:
    """日本時間で今日の hour:minute を UTC で返す。"""
    local = now.astimezone(JST).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return local.astimezone(timezone.utc)


def is_due(db: Session, now: datetime, hour: int, minute: int) -> bool:
    """今、取りに行くべきか。

    - 認可が無効（取り消された）なら取らない（再認可するまで）
    - 失敗の再試行待ちの間は取らない
    - まだ一度も成功していなければすぐ取る
    - 成功済みなら、日本時間の今日の指定時刻を過ぎていて、その時刻より前の取得なら取る
    """
    if state.get_value(db, AUTH_INVALID) == "1":
        return False
    retry_at = state.get_dt(db, NEXT_RETRY_AT)
    if retry_at is not None and now < retry_at:
        return False
    last_ok = state.get_dt(db, LAST_OK_AT)
    if last_ok is None:
        return True
    run_time = todays_run_time(now, hour, minute)
    return now >= run_time and last_ok < run_time


# ---- 実行 --------------------------------------------------------------------


@dataclass
class SyncOutcome:
    status: str  # ok / unchanged / failed / auth_invalid / disabled
    result: ApplyResult | None = None
    message: str = ""


def _hash_values(year: int, values: list[list[str]]) -> str:
    """シート全体のハッシュ。年度も含める（同じ中身でも年度の読み方が変われば反映し直す）。"""
    return hashlib.sha256(json.dumps([year, values], ensure_ascii=False).encode("utf-8")).hexdigest()


def _record_failure(db: Session, now: datetime, message: str) -> int:
    fails = state.get_int(db, FAIL_COUNT) + 1
    wait = min(RETRY_BASE_SEC * 2 ** (fails - 1), RETRY_MAX_SEC)
    state.set_value(db, FAIL_COUNT, str(fails))
    state.set_value(db, LAST_ERROR, message[:500])
    state.set_dt(db, LAST_ERROR_AT, now)
    state.set_dt(db, NEXT_RETRY_AT, now + timedelta(seconds=wait))
    return fails


def sync_timetable(
    db: Session,
    fetch: Callable[[], SheetData],
    now: datetime,
    *,
    fallback_year: int | None = None,
    force: bool = False,
) -> SyncOutcome:
    """取得 → 反映。成功・失敗の記録（sync_state）まで行う。呼び出し側がコミットする。

    force: シート全体のハッシュが前回と同じでも、解析して反映し直す（運営者の「今すぐ取得」）。
    """
    state.set_dt(db, LAST_CHECK_AT, now)
    try:
        sheet = fetch()
        year = year_from_title(sheet.spreadsheet_title) or fallback_year
        if year is None:
            raise TimetableParseError(f"年度を読めない: {sheet.spreadsheet_title}")
        digest = _hash_values(year, sheet.values)
        if not force and state.get_value(db, SHEET_HASH) == digest:
            _record_success(db, now)
            return SyncOutcome("unchanged", message="前回から変わっていない")
        entries = parse_sheet_values(sheet.values, year)
        if not entries:
            raise TimetableParseError("データ行が 1 行も読めない")
        result = apply_entries(db, entries, year, now)
    except GoogleAuthError as e:
        state.set_value(db, AUTH_INVALID, "1")
        _record_failure(db, now, str(e))
        return SyncOutcome("auth_invalid", message=str(e))
    except (GoogleError, TimetableParseError) as e:
        _record_failure(db, now, str(e))
        return SyncOutcome("failed", message=str(e))

    state.set_value(db, SHEET_HASH, digest)
    state.set_value(db, LAST_SUMMARY, result.summary())
    _record_success(db, now)
    return SyncOutcome("ok", result=result)


def _record_success(db: Session, now: datetime) -> None:
    state.set_dt(db, LAST_OK_AT, now)
    state.set_value(db, FAIL_COUNT, "0")
    state.set_value(db, LAST_ERROR, None)
    state.set_value(db, NEXT_RETRY_AT, None)
    state.set_value(db, AUTH_INVALID, "0")


WARNED_AT = "timetable_warned_at"
# この回数続けて失敗したら運営者に知らせる（30分・1時間・2時間と間隔が延びるので、約 3.5 時間続いた時）
WARN_AFTER_FAILS = 3
WARN_INTERVAL = timedelta(hours=24)


def notify_timetable_problem(
    db: Session, now: datetime, sender: Callable[..., tuple[int, int]] | None = None
) -> int:
    """時間割の取り込みが止まっているとき、運営者に 1 日 1 回だけ知らせる（送った人数を返す）。"""
    auth_invalid = state.get_value(db, AUTH_INVALID) == "1"
    fails = state.get_int(db, FAIL_COUNT)
    if not auth_invalid and fails < WARN_AFTER_FAILS:
        return 0
    last = state.get_dt(db, WARNED_AT)
    if last is not None and now - last < WARN_INTERVAL:
        return 0

    from ..models import Notification, User
    from ..push import TAG_ADMIN, send_to_user

    title = "時間割の取り込みが止まっています"
    body = (
        "Google の許可が無効です。scripts/google_auth.py でやり直してください。"
        if auth_invalid
        else f"学部時間割の取得が{fails}回続けて失敗しています。"
    )
    send = sender or (lambda db_, user_id, **kw: send_to_user(db_, user_id, tag=TAG_ADMIN, **kw))
    count = 0
    for admin in db.execute(select(User).where(User.is_admin.is_(True))).scalars().all():
        sent, _removed = send(db, admin.id, title=title, body=body, url="/admin")
        db.add(
            Notification(
                user_id=admin.id, assignment_id=None, kind="admin", due_at_snapshot=None,
                status="sent" if sent else "skipped", created_at=now, sent_at=now if sent else None,
            )
        )
        count += sent
    state.set_dt(db, WARNED_AT, now)
    db.flush()
    return count


def run_timetable_job(
    session_factory: Callable[[], Session],
    now: datetime | None = None,
    *,
    fetch: Callable[[], SheetData] | None = None,
    force: bool = False,
) -> SyncOutcome | None:
    """スケジューラから呼ぶ入口。取る時刻でなければ何もしない（None）。

    fetch を渡せば Google に触らずに動かせる（テスト用）。force は「今すぐ取得」用で、時刻の判定を飛ばす。
    """
    settings = get_settings()
    if fetch is None and not settings.timetable_enabled:
        return None
    now = now or datetime.now(timezone.utc)
    client: SheetsClient | None = None
    with session_factory() as db:
        if not force and not is_due(db, now, settings.timetable_sync_hour, settings.timetable_sync_minute):
            return None
        if fetch is None:
            client = SheetsClient(
                settings.google_oauth_client_id,
                settings.google_oauth_client_secret,
                settings.google_refresh_token,
            )
            fetch = lambda: client.fetch(settings.timetable_sheet_id, settings.timetable_sheet_gid)  # noqa: E731
        try:
            outcome = sync_timetable(db, fetch, now, force=force)
            if outcome.status in ("failed", "auth_invalid"):
                notify_timetable_problem(db, now)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            if client is not None:
                client.close()
    logger.info("時間割の取り込み: %s %s", outcome.status, outcome.result.summary() if outcome.result else outcome.message)
    return outcome
