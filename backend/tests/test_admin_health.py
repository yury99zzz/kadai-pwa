"""管理画面の要対応・端末の種類・通知の失敗の記録。"""

from datetime import datetime, timedelta, timezone

from app import admin_health
from app.config import get_settings
from app.jobs import state
from app.models import PushSubscription, SyncState, User, UserSession
from app.push import send_to_user


def test_device_kind():
    assert admin_health.device_kind("anything", True) == "iOSアプリ"
    assert admin_health.device_kind("Mozilla (iPhone; CPU)", False) == "Web（iPhone）"
    assert admin_health.device_kind("Mozilla (Linux; Android 14)", False) == "Web（Android）"
    assert admin_health.device_kind(None, False) == "Web"


def test_devices_keep_latest_per_kind(session_factory):
    old = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with session_factory() as db:
        db.add(User(id=1, display_name="a"))
        db.flush()
        for token, days, ios in (("1", 0, False), ("2", 5, False), ("3", 1, True)):
            db.add(UserSession(user_id=1, token_hash=token, is_ios=ios, user_agent="iPhone",
                               last_seen_at=old + timedelta(days=days)))
        db.commit()
        rows = admin_health.devices_by_user(db)[1]
    assert [(d["kind"], d["last_seen_at"].day) for d in rows] == [("Web（iPhone）", 6), ("iOSアプリ", 2)]


def test_backup_and_user_problems(session_factory):
    now = datetime.now(timezone.utc)
    with session_factory() as db:
        db.add(User(id=1, display_name="a"))
        db.commit()
        assert admin_health.user_problems(db, now)[1] == ["Canvas未連携", "通知オフ"]
        status = admin_health.system_status(db, get_settings(), now)
        assert "バックアップがGitHubに届いた記録がまだありません" in status["problems"]
        state.set_dt(db, state.BACKUP_LAST_OK_AT, now - timedelta(hours=2))
        assert not admin_health.system_status(db, get_settings(), now)["problems"]
        state.set_dt(db, state.BACKUP_LAST_OK_AT, now - timedelta(hours=30))
        assert admin_health.system_status(db, get_settings(), now)["problems"] == [
            "バックアップが1日以上届いていません"]


def test_push_failure_is_recorded_and_cleared(session_factory, monkeypatch):
    with session_factory() as db:
        db.add(User(id=1, display_name="a"))
        db.flush()
        db.add(PushSubscription(user_id=1, endpoint="https://example.invalid/1", p256dh="p", auth="a"))
        db.commit()
        monkeypatch.setattr("app.push.send_one", lambda *a, **k: False)
        send_to_user(db, 1, title="t", body="b")
        assert db.get(SyncState, "push_failed:1") is not None
        monkeypatch.setattr("app.push.send_one", lambda *a, **k: True)
        send_to_user(db, 1, title="t", body="b")
        assert db.get(SyncState, "push_failed:1") is None
