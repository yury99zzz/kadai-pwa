"""パッチノート：通知は取り消せない全員宛てなので、誤送信を防ぐ条件を1つずつ確かめる。"""
import json
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import patch_notes as pn
from app.api.deps import get_current_user
from app.config import Settings
from app.db import get_db
from app.main import app
from app.models import PatchNotice, User

NOTES = [
    {"id": "2026-12-03", "date": "2026-12-03", "title": "新機能", "summary": "説明", "notify": True, "items": ["a"]},
    {"id": "2026-12-01", "date": "2026-12-01", "title": "前回", "summary": "前回の説明", "notify": True, "items": ["b"]},
    {"id": "2026-11-30", "date": "2026-11-30", "title": "過去", "summary": "過去", "notify": False, "items": ["c"]},
]
NOW = datetime(2026, 12, 3, 3, tzinfo=timezone.utc)  # 日本時間 12:00（深夜ではない）


@pytest.fixture(autouse=True)
def notes(monkeypatch):
    monkeypatch.setattr(pn, "load_notes", lambda: sorted(NOTES, key=lambda n: n["date"], reverse=True))


def settings(pid):
    return Settings(patch_notify_id=pid)


class Sender:
    def __init__(self, sent=1): self.calls, self.sent = [], sent
    def __call__(self, db, uid, **kw):
        self.calls.append((uid, kw)); return self.sent, 0


@pytest.fixture
def users(db):
    us = [User(display_name=f"u{i}", quiet_start=0, quiet_end=0) for i in range(3)]
    db.add_all(us); db.commit()
    return us


def test_nothing_is_sent_unless_the_id_is_explicit(db, users, session_factory):
    s = Sender()
    assert pn.notify_patch(session_factory, now=NOW, settings=settings(""), sender=s) == 0
    assert pn.notify_patch(session_factory, now=NOW, settings=Settings(), sender=s) == 0   # 既定は送らない
    assert s.calls == []


@pytest.mark.parametrize("pid", ["2026-12-01", "2026-11-30", "nope", " "])
def test_only_the_newest_flagged_patch_can_be_sent(db, users, session_factory, pid):
    # 古いパッチ・notify:false のパッチ・存在しないIDは、IDを指定しても送らない
    s = Sender()
    assert pn.notify_patch(session_factory, now=NOW, settings=settings(pid), sender=s) == 0 and s.calls == []


def test_old_patch_is_not_sent_later(db, users, session_factory):
    s = Sender()
    later = NOW + timedelta(days=pn.MAX_AGE_DAYS + 1)
    assert pn.notify_patch(session_factory, now=later, settings=settings("2026-12-03"), sender=s) == 0
    before = NOW - timedelta(days=2)  # 日付より前には送らない
    assert pn.notify_patch(session_factory, now=before, settings=settings("2026-12-03"), sender=s) == 0
    assert s.calls == []


def test_sends_once_per_user_with_short_text_and_link(db, users, session_factory):
    s = Sender()
    assert pn.notify_patch(session_factory, now=NOW, settings=settings("2026-12-03"), sender=s) == 3
    kw = s.calls[0][1]
    assert kw["url"] == "/patch-notes#2026-12-03" and "新機能" in kw["title"] and kw["body"] == "説明"
    assert pn.notify_patch(session_factory, now=NOW, settings=settings("2026-12-03"), sender=s) == 0   # 2回目は送らない
    assert len(s.calls) == 3 and db.query(PatchNotice).count() == 3


def test_opt_out_quiet_hours_and_failed_sends(db, users, session_factory):
    users[0].notify_patch = False
    users[1].quiet_start, users[1].quiet_end = 11, 13   # 日本時間 12:00 は深夜扱い → 保留
    db.commit()
    s = Sender()
    assert pn.notify_patch(session_factory, now=NOW, settings=settings("2026-12-03"), sender=s) == 1
    assert [c[0] for c in s.calls] == [users[2].id]
    # 保留の人は、深夜が明けたら送る
    assert pn.notify_patch(session_factory, now=NOW + timedelta(hours=2), settings=settings("2026-12-03"), sender=s) == 1
    # 送れなかった（通知先なし）時は記録を残さず、あとで再試行できる
    users[0].notify_patch = True; db.commit()
    failing = Sender(sent=0)
    assert pn.notify_patch(session_factory, now=NOW + timedelta(hours=2), settings=settings("2026-12-03"), sender=failing) == 0
    assert db.query(PatchNotice).filter_by(user_id=users[0].id).count() == 0


def test_real_notes_file_is_valid_and_only_the_newest_may_notify():
    notes = json.loads(pn.PATH.read_text(encoding="utf-8"))
    ids = [n["id"] for n in notes]
    assert len(ids) == len(set(ids)) and len(ids) >= 2
    for n in notes:
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", n["date"]) and n["title"] and n["summary"] and n["items"]
        assert isinstance(n["notify"], bool)
    newest = max(n["date"] for n in notes)
    assert all(not n["notify"] for n in notes if n["date"] != newest)   # 古いパッチに旗が残っていないこと


def test_api_lists_all_newest_first_without_notify_flag(db, users):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: users[0]
    try:
        res = TestClient(app).get("/api/patch-notes")
        assert res.status_code == 200 and [n["id"] for n in res.json()] == ["2026-12-03", "2026-12-01", "2026-11-30"]
        assert all("notify" not in n for n in res.json())
        # 運用者でなければ試験送信は使えない
        assert TestClient(app).post("/api/patch-notes/test-push").status_code in (401, 403)
    finally:
        app.dependency_overrides.clear()


def test_me_has_patch_setting(db, users):
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: users[0]
    try:
        c = TestClient(app)
        assert c.get("/api/me").json()["notify_patch"] is True
        assert c.patch("/api/me", json={"notify_patch": False}).json()["notify_patch"] is False
    finally:
        app.dependency_overrides.clear()


def test_concurrent_notify_patch_sends_only_once(db, users, session_factory):
    """定期の _notify_job と _sync_job 経由の呼び出しが重なっても二重送信・IntegrityError にならない。"""
    import threading

    entered = threading.Event()
    release = threading.Event()
    calls: list[int] = []
    errors: list[Exception] = []
    results: list[int] = []

    def slow_sender(_db, uid, **_kw):
        calls.append(uid)
        if len(calls) == 1:
            entered.set()
            assert release.wait(timeout=5)
        return 1, 0

    def worker():
        try:
            results.append(pn.notify_patch(session_factory, now=NOW, settings=settings("2026-12-03"), sender=slow_sender))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start()
    assert entered.wait(timeout=5)
    t2.start()
    # t2 がロック待ちに入る時間を少し置いてから t1 を解放する
    t2.join(timeout=0.05)
    assert t2.is_alive()
    release.set()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert not errors
    assert sorted(results) == [0, 3]
    assert len(calls) == 3
    assert db.query(PatchNotice).count() == 3
