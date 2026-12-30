"""sync_state の読み書きと、失敗時の間隔延長（spec「Canvas連携仕様」）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import SyncState

# sync_state のキー
LAST_SYNC_AT = "last_sync_at"
LAST_COURSES_SYNC_AT = "last_courses_sync_at"
LAST_ERROR = "last_error"
LAST_ERROR_AT = "last_error_at"
FAIL_COUNT = "fail_count"
INTERVAL_SEC = "interval_sec"
NEXT_ALLOWED_AT = "next_allowed_at"
TOKEN_INVALID = "token_invalid"
ADMIN_WARNED_AT = "admin_warned_at"

MAX_INTERVAL_SEC = 600  # 10分
# 取得の失敗がこの回数続いたら運用者に警告する
FAIL_WARN_THRESHOLD = 10


# 最後の通知をどの端末にも送れなかった人（値は日時。送れたら消す）
PUSH_FAILED_PREFIX = "push_failed:"
# scripts/backup.sh が GitHub まで送れた時に書く
BACKUP_LAST_OK_AT = "backup_last_ok_at"
BACKUP_FULL_OK_AT = "backup_full_ok_at"


def get_value(db: Session, key: str) -> str | None:
    row = db.get(SyncState, key)
    return row.value if row else None


def set_value(db: Session, key: str, value: str | None) -> None:
    row = db.get(SyncState, key)
    if row is None:
        db.add(SyncState(key=key, value=value))
    else:
        row.value = value
        row.updated_at = datetime.now(timezone.utc)
    # autoflush に頼らず、同じトランザクション内の get_value から見えるようにする
    db.flush()


def get_dt(db: Session, key: str) -> datetime | None:
    raw = get_value(db, key)
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def set_dt(db: Session, key: str, value: datetime) -> None:
    set_value(db, key, value.astimezone(timezone.utc).isoformat())


def get_int(db: Session, key: str, default: int = 0) -> int:
    raw = get_value(db, key)
    try:
        return int(raw) if raw is not None else default
    except ValueError:
        return default


def is_token_invalid(db: Session) -> bool:
    return get_value(db, TOKEN_INVALID) == "1"


def mark_token_invalid(db: Session, invalid: bool) -> None:
    set_value(db, TOKEN_INVALID, "1" if invalid else "0")


def may_run(db: Session, now: datetime) -> bool:
    """間隔を延ばしている最中なら False。"""
    if is_token_invalid(db):
        return False
    next_allowed = get_dt(db, NEXT_ALLOWED_AT)
    return next_allowed is None or now >= next_allowed


def current_interval(db: Session, base_interval_sec: int) -> int:
    return get_int(db, INTERVAL_SEC, base_interval_sec) or base_interval_sec


def record_success(db: Session, now: datetime, base_interval_sec: int) -> None:
    """成功したら間隔を元に戻し、失敗回数を消す。"""
    set_dt(db, LAST_SYNC_AT, now)
    set_value(db, FAIL_COUNT, "0")
    set_value(db, INTERVAL_SEC, str(base_interval_sec))
    set_value(db, LAST_ERROR, None)
    set_dt(db, NEXT_ALLOWED_AT, now)


def record_failure(db: Session, now: datetime, base_interval_sec: int, message: str) -> int:
    """失敗したら間隔を2倍にする（最大10分）。新しい失敗回数を返す。"""
    fails = get_int(db, FAIL_COUNT) + 1
    previous = current_interval(db, base_interval_sec)
    interval = min(previous * 2, MAX_INTERVAL_SEC)
    set_value(db, FAIL_COUNT, str(fails))
    set_value(db, INTERVAL_SEC, str(interval))
    set_value(db, LAST_ERROR, message[:500])
    set_dt(db, LAST_ERROR_AT, now)
    set_dt(db, NEXT_ALLOWED_AT, now + timedelta(seconds=interval))
    return fails


def stale_seconds(db: Session, now: datetime) -> float | None:
    """最終取得から何秒経ったか。まだ一度も取得していなければ None。"""
    last = get_dt(db, LAST_SYNC_AT)
    return None if last is None else (now - last).total_seconds()


def all_state(db: Session) -> dict[str, str | None]:
    """管理画面用に sync_state を丸ごと返す。"""
    rows = db.execute(select(SyncState)).scalars().all()
    return {row.key: row.value for row in rows}
