"""取得元が複数ある時の反映（spec「取得元が複数になることへの対応」）と、
提出済みの自動判定・取得直後の通知判定（spec「課題の解放から1分以内に気づく」）。
"""

from __future__ import annotations

import asyncio
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import main
from app.canvas.client import CanvasClient, PlannerItem
from app.jobs import notify
from app.jobs.sync import (
    ADMIN_SOURCE,
    SyncResult,
    apply_planner_items,
    apply_submissions,
    upsert_courses,
    user_source,
)
from app.models import (
    Assignment,
    AssignmentSource,
    CanvasLink,
    CanvasLinkCourse,
    Course,
    User,
    UserAssignmentState,
)

NOW = datetime(2026, 9, 29, 3, 0, tzinfo=timezone.utc)
C1, C2 = 101, 102


def item(
    canvas_id: int, course_id: int = C1, *, submitted: bool = False, due_days: int = 3
) -> PlannerItem:
    return PlannerItem(
        assignment_id=f"assignment:{canvas_id}",
        canvas_id=canvas_id,
        type="assignment",
        course_id=course_id,
        title=f"課題{canvas_id}",
        due_at=NOW + timedelta(days=due_days),
        html_url=None,
        canvas_updated_at=NOW,
        submitted=submitted,
    )


@pytest.fixture
def courses(db: Session) -> None:
    for cid in (C1, C2):
        db.add(Course(id=cid, name=f"コース{cid}", first_synced_at=NOW - timedelta(days=30)))
    db.flush()


def _sources(db: Session, assignment_id: str) -> set[str]:
    return set(
        db.execute(
            select(AssignmentSource.source).where(AssignmentSource.assignment_id == assignment_id)
        ).scalars()
    )


# --- 取得元ごとの削除判定 ---


def test_ある人にだけ見える課題は運用者の取得で消えない(db: Session, courses: None) -> None:
    apply_planner_items(db, [item(1)], NOW)
    apply_planner_items(db, [item(1), item(2)], NOW, source=user_source(7))

    # 運用者の取得には課題2が返ってこないが、メンバー7には見えているので消さない
    result = apply_planner_items(db, [item(1)], NOW + timedelta(minutes=1))
    assert result.deleted == []
    assert db.get(Assignment, "assignment:2").deleted_at is None
    assert _sources(db, "assignment:1") == {ADMIN_SOURCE, "user:7"}
    assert _sources(db, "assignment:2") == {"user:7"}

    # 何度くり返しても消えたり戻ったりしない
    for m in range(2, 5):
        r1 = apply_planner_items(db, [item(1)], NOW + timedelta(minutes=m))
        r2 = apply_planner_items(db, [item(1), item(2)], NOW + timedelta(minutes=m), source=user_source(7))
        assert r1.deleted == [] and r2.restored == [] and r2.created == []


def test_どの取得元にも見えなくなったら消す(db: Session, courses: None) -> None:
    apply_planner_items(db, [item(1), item(2)], NOW)
    apply_planner_items(db, [item(2)], NOW, source=user_source(7))

    r = apply_planner_items(db, [item(1)], NOW + timedelta(minutes=1))
    assert r.deleted == []  # メンバー7にはまだ見えている
    r = apply_planner_items(db, [], NOW + timedelta(minutes=2), source=user_source(7))
    assert r.deleted == ["assignment:2"]
    assert db.get(Assignment, "assignment:2").deleted_at is not None


def test_コースを絞った取得では他のコースの課題を消さない(db: Session, courses: None) -> None:
    apply_planner_items(db, [item(1, C1), item(2, C2)], NOW, source=user_source(7))

    # 高速取得：コース2だけに絞って取った結果。コース1の課題1は返ってこないが対象外
    r = apply_planner_items(
        db, [item(2, C2)], NOW + timedelta(minutes=1), source=user_source(7), scope_course_ids={C2}
    )
    assert r.deleted == []
    assert _sources(db, "assignment:1") == {"user:7"}

    # コース2の課題2が消えた
    r = apply_planner_items(
        db, [], NOW + timedelta(minutes=2), source=user_source(7), scope_course_ids={C2}
    )
    assert r.deleted == ["assignment:2"]


def test_消えた課題が別の取得元で戻ったら復活する(db: Session, courses: None) -> None:
    apply_planner_items(db, [item(1)], NOW)
    apply_planner_items(db, [], NOW + timedelta(minutes=1))
    assert db.get(Assignment, "assignment:1").deleted_at is not None
    r = apply_planner_items(db, [item(1)], NOW + timedelta(minutes=2), source=user_source(7))
    assert r.restored == ["assignment:1"]


def test_運用者の一覧から消えてもメンバーが受講していればコースはアクティブ(db: Session) -> None:
    raw = [{"id": C1, "name": "a(3Q)"}, {"id": C2, "name": "b(3Q)"}]
    upsert_courses(db, raw, NOW)
    user = User(display_name="友人")
    db.add(user)
    db.flush()
    db.add(CanvasLink(user_id=user.id, token_enc="x", canvas_user_id=1))
    db.flush()
    db.add(CanvasLinkCourse(user_id=user.id, course_id=C2))
    db.flush()

    upsert_courses(db, [], NOW)  # 空の一覧は無視（取得失敗の可能性）
    upsert_courses(db, [{"id": 999, "name": "other"}], NOW)
    c1, c2 = db.get(Course, C1), db.get(Course, C2)
    assert (c1.is_active, c1.admin_enrolled) == (False, False)
    assert (c2.is_active, c2.admin_enrolled) == (True, False)


# --- 提出済みの自動判定 ---


@pytest.fixture
def user(db: Session, courses: None) -> User:
    u = User(display_name="運用者", is_admin=True)
    db.add(u)
    db.flush()
    apply_planner_items(db, [item(1), item(2), item(3)], NOW)
    return u


def _state(db: Session, user_id: int, n: int) -> UserAssignmentState | None:
    return db.get(UserAssignmentState, {"user_id": user_id, "assignment_id": f"assignment:{n}"})


def test_Canvasで提出したら自動で提出済みになる(db: Session, user: User) -> None:
    r = SyncResult()
    apply_submissions(db, user.id, [item(1, submitted=True), item(2)], NOW, r)
    assert r.auto_done == ["assignment:1"]
    s = _state(db, user.id, 1)
    assert s.done_at == NOW and s.done_source == "canvas"
    assert _state(db, user.id, 2) is None


def test_Canvasで未提出に戻ったら自動で付けた分だけ外す(db: Session, user: User) -> None:
    apply_submissions(db, user.id, [item(1, submitted=True)], NOW, SyncResult())
    r = SyncResult()
    apply_submissions(db, user.id, [item(1, submitted=False)], NOW, r)
    assert r.auto_undone == ["assignment:1"]
    assert _state(db, user.id, 1).done_at is None


def test_手で付けた提出済みはCanvasが未提出でも外さない(db: Session, user: User) -> None:
    db.add(UserAssignmentState(user_id=user.id, assignment_id="assignment:1", done_at=NOW, done_source="manual"))
    db.flush()
    r = SyncResult()
    apply_submissions(db, user.id, [item(1, submitted=False)], NOW, r)
    assert r.auto_undone == []
    assert _state(db, user.id, 1).done_at == NOW


def test_手で外した提出済みはCanvasが提出済みでも付け直さない(db: Session, user: User) -> None:
    db.add(UserAssignmentState(user_id=user.id, assignment_id="assignment:1", done_at=None, done_source="manual"))
    db.flush()
    r = SyncResult()
    apply_submissions(db, user.id, [item(1, submitted=True)], NOW, r)
    assert r.auto_done == []
    assert _state(db, user.id, 1).done_at is None


def test_ミュート中でも提出済みは付き_ミュートは残る(db: Session, user: User) -> None:
    db.add(UserAssignmentState(user_id=user.id, assignment_id="assignment:1", muted_at=NOW))
    db.flush()
    apply_submissions(db, user.id, [item(1, submitted=True)], NOW, SyncResult())
    s = _state(db, user.id, 1)
    assert s.done_source == "canvas" and s.muted_at == NOW


def test_手で付けた提出済みを外すと自動判定に戻る(client_api: object, db: Session) -> None:
    """押し間違いを直しただけなら、後で Canvas に提出した時に自動で提出済みになる。"""
    client, uid = client_api
    assert client.put("/api/assignments/assignment:1/done").status_code == 204
    assert _state(db, uid, 1).done_source == "manual"
    assert client.delete("/api/assignments/assignment:1/done").status_code == 204
    s = _state(db, uid, 1)
    assert s.done_at is None and s.done_source is None


def test_Canvasで付いた提出済みを手で外したら手動を優先する(client_api: object, db: Session) -> None:
    """出し直すつもりで外した人の印を、次の取得で勝手に戻さない。"""
    client, uid = client_api
    db.add(
        UserAssignmentState(
            user_id=uid, assignment_id="assignment:1", done_at=datetime.now(timezone.utc), done_source="canvas"
        )
    )
    db.commit()
    assert client.delete("/api/assignments/assignment:1/done").status_code == 204
    db.expire_all()
    s = _state(db, uid, 1)
    assert s.done_at is None and s.done_source == "manual"

    # 自動で付いたものは一覧で「Canvasで提出済み」と分かる
    apply_submissions(db, uid, [item(2, submitted=True)], NOW, SyncResult())
    done = client.get("/api/assignments?status=done").json()
    assert [(a["id"], a["done_by_canvas"]) for a in done] == [("assignment:2", True)]


@pytest.fixture
def client_api(db: Session, session_factory: object, courses: None):  # noqa: ANN201
    from fastapi.testclient import TestClient

    from app.db import get_db
    from app.main import app
    from app.models import Invite, UserCourse
    from app.security import register_limiter

    register_limiter.reset()
    db.add(Invite(code="ABC123", max_uses=5))
    apply_planner_items(db, [item(1), item(2)], NOW + timedelta(days=-1) + timedelta(days=1))
    db.flush()
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        res = c.post("/api/register", json={"invite_code": "ABC123", "display_name": "a"})
        uid = res.json()["id"]
        db.merge(UserCourse(user_id=uid, course_id=C1))
        db.flush()
        yield c, uid
    app.dependency_overrides.clear()
    register_limiter.reset()


# --- 取得直後の通知判定 ---


def test_新しい課題を見つけたら取得の直後に通知判定する(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_sync(_sf: object) -> SyncResult:
        calls.append("sync")
        return SyncResult(created=["assignment:1"])

    monkeypatch.setattr(main, "run_sync_job", fake_sync)
    monkeypatch.setattr(main, "_notify_job", lambda _sf: calls.append("notify"))
    asyncio.run(main._sync_job(object()))
    assert calls == ["sync", "notify"]


def test_変化がなければ取得の直後には判定しない(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_sync(_sf: object) -> SyncResult:
        return SyncResult(fetched=10)

    monkeypatch.setattr(main, "run_sync_job", fake_sync)
    monkeypatch.setattr(main, "_notify_job", lambda _sf: calls.append("notify"))
    asyncio.run(main._sync_job(object()))
    assert calls == []


def test_通知判定は同時に2つ走らない(monkeypatch: pytest.MonkeyPatch) -> None:
    """定期判定と取得直後の判定が重なっても二重送信しない。"""
    running = 0
    max_running = 0
    guard = threading.Lock()

    def slow_notify_once(_db: object, _now: datetime) -> notify.NotifyResult:
        nonlocal running, max_running
        with guard:
            running += 1
            max_running = max(max_running, running)
        time.sleep(0.05)
        with guard:
            running -= 1
        return notify.NotifyResult(sent_users=[])

    class DummySession:
        def __enter__(self) -> DummySession:
            return self

        def __exit__(self, *_a: object) -> None:
            pass

        def commit(self) -> None:
            pass

    monkeypatch.setattr(notify, "notify_once", slow_notify_once)
    monkeypatch.setattr(notify, "notify_admins", lambda _db, _now: 0)
    monkeypatch.setattr(notify, "notify_invalid_links", lambda _db, _now: 0)
    from app.jobs import token_expiry

    monkeypatch.setattr(token_expiry, "notify_token_expiry", lambda _db, _now: 0)
    from app.jobs import timetable_notify
    monkeypatch.setattr(timetable_notify, "notify_timetable_changes", lambda _db, _now: type("Result", (), {"sent_users": [], "deferred_users": []})())
    errors = []
    def run():
        try:
            notify.run_notify_job(DummySession)
        except BaseException as exc:
            errors.append(exc)
    threads = [threading.Thread(target=run) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert max_running == 1


def test_別々のクライアントでも通常通信は合計3本まで() -> None:
    """運用者とメンバーで通常通信3本の上限を共有する。"""
    in_flight = 0
    max_in_flight = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(200, json=[])

    def make(token: str) -> CanvasClient:
        return CanvasClient(
            "https://nu.instructure.com",
            token,
            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )

    async def run() -> None:
        async with make("admin") as a, make("member") as b:
            await asyncio.gather(
                *(a.fetch_planner_items() for _ in range(3)),
                *(b.fetch_planner_items() for _ in range(3)),
            )

    asyncio.run(run())
    assert max_in_flight == 3
