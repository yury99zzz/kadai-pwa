"""失敗時の間隔延長（spec「Canvas連携仕様」のレート制限と失敗時）。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.jobs import state

NOW = datetime(2026, 9, 28, 12, 0, tzinfo=timezone.utc)
BASE = 60


def test_失敗で間隔が2倍になり10分で止まる(db: Session) -> None:
    intervals = []
    now = NOW
    for _ in range(8):
        state.record_failure(db, now, BASE, "500 Internal Server Error")
        intervals.append(state.current_interval(db, BASE))
        now += timedelta(seconds=intervals[-1])

    assert intervals == [120, 240, 480, 600, 600, 600, 600, 600]
    assert state.get_int(db, state.FAIL_COUNT) == 8


def test_成功で元に戻る(db: Session) -> None:
    state.record_failure(db, NOW, BASE, "429")
    state.record_failure(db, NOW, BASE, "429")
    assert state.current_interval(db, BASE) == 240

    state.record_success(db, NOW + timedelta(minutes=5), BASE)
    assert state.current_interval(db, BASE) == BASE
    assert state.get_int(db, state.FAIL_COUNT) == 0
    assert state.get_value(db, state.LAST_ERROR) is None


def test_延長中は取得しない(db: Session) -> None:
    state.record_failure(db, NOW, BASE, "429")  # 次は 120 秒後
    assert state.may_run(db, NOW + timedelta(seconds=60)) is False
    assert state.may_run(db, NOW + timedelta(seconds=120)) is True


def test_一度も失敗していなければ取得する(db: Session) -> None:
    assert state.may_run(db, NOW) is True


def test_トークンが無効なら取得を止める(db: Session) -> None:
    state.mark_token_invalid(db, True)
    assert state.may_run(db, NOW + timedelta(days=1)) is False

    state.mark_token_invalid(db, False)
    assert state.may_run(db, NOW + timedelta(days=1)) is True


def test_最終取得からの経過秒(db: Session) -> None:
    assert state.stale_seconds(db, NOW) is None

    state.record_success(db, NOW, BASE)
    assert state.stale_seconds(db, NOW + timedelta(minutes=20)) == 1200


def test_失敗が10回続いたら警告の閾値に達する(db: Session) -> None:
    """spec「運用・監視」：取得の失敗が10回連続したら運用者にプッシュ通知。"""
    fails = 0
    for _ in range(10):
        fails = state.record_failure(db, NOW, BASE, "500")
    assert fails == state.FAIL_WARN_THRESHOLD
