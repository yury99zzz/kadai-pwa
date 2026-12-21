"""1人・1種類の通知の失敗が、ほかの人・ほかの通知に広がらないこと（spec「通知仕様」）。

確定（commit）と取り消し（rollback）の動きそのものを見るので、本物のファイルの DB を使う。
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import sessionmaker

from app import main
from app.db import create_db_engine
from app.jobs import notify
from app.models import Assignment, Course, Notification, PushSubscription, User, UserCourse

NOW = datetime(2026, 9, 28, 3, 0, tzinfo=timezone.utc)  # 日本時間の正午


@pytest.fixture
def factory(migrated_engine: Engine, tmp_path: Path) -> Iterator[sessionmaker]:
    src = Path(str(migrated_engine.url.database))
    dst = tmp_path / "isolated.db"
    shutil.copy(src, dst)
    engine = create_db_engine(f"sqlite:///{dst.as_posix()}")
    make = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with make() as db:
        created = NOW - timedelta(days=30)
        db.add(Course(id=1, name="測量学(3Q)", first_synced_at=created, is_active=True))
        db.flush()
        db.add(
            Assignment(
                id="assignment:1", course_id=1, type="assignment", title="課題No.1",
                due_at=NOW + timedelta(hours=20), first_seen_at=created - timedelta(days=1),
            )
        )
        for i in range(1, 5):
            db.add(User(id=i, display_name=f"人{i}", created_at=created, quiet_start=0, quiet_end=7))
            db.flush()
            db.add(UserCourse(user_id=i, course_id=1))
            db.add(PushSubscription(user_id=i, endpoint=f"https://example.invalid/{i}", p256dh="k", auth="a"))
        db.commit()
    yield make
    engine.dispose()


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int, dict]]:
    """送信の代わりに (user_id, 有効時間, 中身) を記録する。"""
    calls: list[tuple[int, int, dict]] = []

    def fake(_db: object, sub: PushSubscription, payload: dict, *, ttl: int = 0, urgent: bool = False) -> bool:
        calls.append((sub.user_id, ttl, payload))
        return True

    monkeypatch.setattr("app.push.send_one", fake)
    return calls


def _break_user(monkeypatch: pytest.MonkeyPatch, user_id: int) -> None:
    real = notify.collect_for_user

    def broken(db: object, user: User, now: datetime) -> list:
        if user.id == user_id:
            raise RuntimeError("想定外のデータ")
        return real(db, user, now)  # type: ignore[arg-type]

    monkeypatch.setattr(notify, "collect_for_user", broken)


def test_1人の判定が失敗しても残りの全員に1回ずつ届く(factory, sent, monkeypatch) -> None:
    _break_user(monkeypatch, 3)
    for i in range(3):
        result = notify.run_notify_job(factory, NOW + timedelta(minutes=i))
        assert result is not None and result.errors == 1
    assert sorted(u for u, _t, _p in sent) == [1, 2, 4]
    with factory() as db:
        done = db.execute(select(Notification.user_id).where(Notification.status == "sent")).scalars().all()
        assert sorted(done) == [1, 2, 4]


def test_直った後は飛ばした人にも届く(factory, sent, monkeypatch) -> None:
    with monkeypatch.context() as m:
        _break_user(m, 3)
        notify.run_notify_job(factory, NOW)
    result = notify.run_notify_job(factory, NOW + timedelta(minutes=1))
    assert result is not None and result.errors == 0
    assert sorted(u for u, _t, _p in sent) == [1, 2, 3, 4]


def test_運用者への警告が失敗してもほかの種類は動く(factory, sent, monkeypatch) -> None:
    called: list[str] = []

    def bad(_db: object, _now: datetime) -> int:
        raise RuntimeError("x")

    def good(_db: object, _now: datetime) -> int:
        called.append("links")
        return 0

    monkeypatch.setattr(notify, "notify_admins", bad)
    monkeypatch.setattr(notify, "notify_invalid_links", good)
    result = notify.run_notify_job(factory, NOW)
    assert result is not None and result.errors == 1
    assert called == ["links"]


def test_有効時間は次の段階まで(factory, sent) -> None:
    notify.run_notify_job(factory, NOW)
    # 締切は20時間後。24時間前の通知は、3時間前の通知が出るまで（17時間）役に立つ
    assert {t for _u, t, _p in sent} == {17 * 3600}
    assert all(datetime.fromisoformat(p["due_at"]) == NOW + timedelta(hours=20) for _u, _t, p in sent)


@pytest.mark.parametrize(
    ("kind", "due", "expected"),
    [
        ("3h", timedelta(hours=2, minutes=30), 90 * 60),
        ("1h", timedelta(minutes=40), 40 * 60),
        ("1h", timedelta(seconds=5), 60),
        ("mismatch", timedelta(hours=3), 3 * 3600),
        ("new", None, 24 * 3600),
        ("new", timedelta(days=10), 24 * 3600),
        ("new", timedelta(hours=-1), 24 * 3600),
    ],
)
def test_種類ごとの有効時間(kind: str, due: timedelta | None, expected: int) -> None:
    due_at = None if due is None else NOW + due
    c = notify.Candidate(1, "assignment:1", kind, due_at, "題", "コース", due_at)  # type: ignore[arg-type]
    assert notify.message_ttl([c], NOW) == expected


def test_締切を過ぎた新着は本文の後ろに回す() -> None:
    def cand(title: str, kind: str, due: datetime) -> notify.Candidate:
        return notify.Candidate(1, title, kind, due, title, "コース", due)  # type: ignore[arg-type]

    _title, body, _url = notify.compose_message(
        [cand("過ぎた", "new", NOW - timedelta(hours=1)), cand("近い", "3h", NOW + timedelta(hours=2))], NOW
    )
    assert body.index("近い") < body.index("過ぎた")


def test_通知ジョブは1種類が失敗しても続け_失敗の間は正常時刻を進めない(monkeypatch) -> None:
    called: list[str] = []
    before = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(main.notify_health, "last_ok", before)

    def step(name: str, fail: bool = False):
        def run(_factory: object) -> None:
            called.append(name)
            if fail:
                raise RuntimeError(name)

        return run

    monkeypatch.setattr(main, "run_notify_job", step("judge", fail=True))
    for name in ("notify_quiz_answers", "notify_patch", "_portal_notify", "_calendar_notify"):
        monkeypatch.setattr(main, name, step(name))
    main._notify_job(lambda: None)  # type: ignore[arg-type,return-value]
    assert called == ["judge", "notify_quiz_answers", "notify_patch", "_portal_notify", "_calendar_notify"]
    assert main.notify_health.last_ok == before

    monkeypatch.setattr(main, "run_notify_job", step("judge"))
    main._notify_job(lambda: None)  # type: ignore[arg-type,return-value]
    assert main.notify_health.last_ok > before
