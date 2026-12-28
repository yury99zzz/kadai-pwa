"""メンバーの取得ジョブ（spec「メンバーのCanvas連携」「課題の解放から1分以内に気づく」）。

Canvas は偽物に差し替え、トークンごとに返す内容を決める。現在時刻は引数で渡す。
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.canvas.client import CanvasAuthError, CanvasError, CanvasForbidden, PlannerItem
from app.canvas.token_crypto import encrypt_token
from app.config import Settings
from app.jobs import member_sync, notify
from app.jobs.member_sync import (
    plan_fast_fetch,
    run_member_sync,
    sync_member_now,
)
from app.models import (
    Assignment,
    AssignmentSource,
    CanvasLink,
    CanvasLinkCourse,
    Course,
    User,
    UserAssignmentState,
    UserCourse,
)
from app.terms import current_quarter_from_db

# 2026年度 3Q の中（日本時間 9/29 12:00）
NOW = datetime(2026, 9, 29, 3, 0, tzinfo=timezone.utc)
KEY = Fernet.generate_key().decode()
ADMIN_COURSE = 100  # 運用者も受講している3Q
X, Y, Z = 201, 202, 203  # 運用者が受講していない3Q
OLD = 204  # 運用者が受講していない1Q


def settings() -> Settings:
    return Settings(
        canvas_base_url="https://nu.instructure.com",
        canvas_token="admin-token",
        canvas_token_key=KEY,
        member_sync_interval_sec=900,
    )


def raw_course(cid: int, q: int) -> dict[str, Any]:
    half = "前" if q <= 2 else "後"
    return {"id": cid, "name": f"科目{cid}({q}Q)", "course_code": f"nu-2026-{cid}",
            "term": {"name": f"2026{half}学期"}}


def item(cid: int, course_id: int, *, submitted: bool = False, due: bool = True) -> PlannerItem:
    return PlannerItem(
        assignment_id=f"assignment:{cid}", canvas_id=cid, type="assignment", course_id=course_id,
        title=f"課題{cid}", due_at=NOW + timedelta(days=2) if due else None, html_url=None,
        canvas_updated_at=NOW, submitted=submitted,
    )


class FakeCanvas:
    """トークンごとの応答を持つ偽の Canvas。呼ばれた内容を calls に残す。"""

    def __init__(self) -> None:
        self.courses: dict[str, list[dict]] = {}
        self.planner: dict[str, list[PlannerItem]] = {}
        self.conditions = {}
        self.undated: dict[tuple[str, int], list[PlannerItem]] = {}
        self.errors: dict[str, Exception] = {}
        self.expires: dict[str, str] = {}
        self.calls: list[tuple[str, str, Any]] = []
        self.planner_days_back: list[int] = []

    def factory(self, _base: str, token: str) -> FakeClient:
        return FakeClient(self, token)


class FakeClient:
    def __init__(self, canvas: FakeCanvas, token: str) -> None:
        self.c, self.token = canvas, token

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *_a: object) -> None:
        pass

    def _check(self, name: str, arg: Any = None) -> None:
        self.c.calls.append((self.token, name, arg))
        if self.token in self.c.errors:
            raise self.c.errors[self.token]

    async def fetch_token_info(self) -> dict | None:
        self._check("token")
        return {"expires_at": self.c.expires.get(self.token)}

    async def fetch_courses(self) -> list[dict]:
        self._check("courses")
        return self.c.courses.get(self.token, [])

    async def fetch_planner_items(self, *, days_back: int = 1, course_ids: list[int] | None = None) -> list[PlannerItem]:
        self._check("planner", course_ids)
        if course_ids is None:  # 全コースを取る通常取得だけ記録する（高速取得は除く）
            self.c.planner_days_back.append(days_back)
        items = self.c.planner.get(self.token, [])
        return [i for i in items if course_ids is None or i.course_id in course_ids]

    async def fetch_quiz_conditions(self, course_id, classic):
        self._check("conditions", (course_id, classic))
        result = self.c.conditions[course_id]
        if isinstance(result, Exception):
            raise result
        return result

    async def fetch_undated_items(self, course_id: int) -> list[PlannerItem]:
        self._check("undated", course_id)
        return self.c.undated.get((self.token, course_id), [])

    async def fetch_assignment_detail(self, _course_id: int, _cid: int) -> dict:
        return {"description": "<p>説明</p>", "unlock_at": None}

    async def fetch_quiz_detail(self, _course_id: int, _cid: int) -> dict:
        return {"description": "", "unlock_at": None}


@pytest.fixture(autouse=True)
def _settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(member_sync, "get_settings", settings)


@pytest.fixture
def canvas() -> FakeCanvas:
    return FakeCanvas()


@pytest.fixture
def base(db: Session) -> dict[str, int]:
    """運用者1人（運用者のコース1つ）と、友人3人（未連携の状態）。"""
    admin = User(display_name="運用者", is_admin=True, created_at=NOW - timedelta(days=10))
    db.add(admin)
    c = Course(id=ADMIN_COURSE, name="運用者の科目(3Q)", first_synced_at=NOW - timedelta(days=10),
               term_year=2026, term_half="後", quarter=3, admin_enrolled=True)
    db.add(c)
    ids = {"admin": 0}
    db.flush()
    ids["admin"] = admin.id
    for name in ("a", "b", "c"):
        u = User(display_name=name, created_at=NOW - timedelta(days=10))
        db.add(u)
        db.flush()
        ids[name] = u.id
    return ids


def link(db: Session, user_id: int, token: str, *, synced: bool = False, courses: tuple[int, ...] = ()) -> CanvasLink:
    lk = CanvasLink(user_id=user_id, token_enc=encrypt_token(token, KEY), canvas_user_id=user_id * 1000)
    if synced:
        lk.initial_synced_at = NOW - timedelta(days=1)
        lk.last_sync_at = NOW - timedelta(minutes=1)
        lk.next_sync_at = NOW + timedelta(minutes=14)
        lk.courses_synced_at = NOW - timedelta(minutes=1)
        lk.backfilled_at = NOW - timedelta(days=1)
    db.add(lk)
    db.flush()
    for cid in courses:
        db.add(CanvasLinkCourse(user_id=user_id, course_id=cid))
    db.flush()
    return lk


def add_course(db: Session, cid: int, q: int = 3, *, admin: bool = False) -> None:
    db.add(Course(id=cid, name=f"科目{cid}", first_synced_at=NOW - timedelta(days=10),
                  term_year=2026, term_half="前" if q <= 2 else "後", quarter=q, admin_enrolled=admin))
    db.flush()


def run(sf: sessionmaker, canvas: FakeCanvas, now: datetime = NOW):  # noqa: ANN201
    return asyncio.run(run_member_sync(sf, now, client_factory=canvas.factory))


# --- 連携直後の初回取得（通常取得） ---


def test_連携直後の初回取得(db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict) -> None:
    uid = base["a"]
    link(db, uid, "tok-a")
    canvas.courses["tok-a"] = [raw_course(ADMIN_COURSE, 3), raw_course(X, 3), raw_course(OLD, 1)]
    canvas.planner["tok-a"] = [item(1, X, submitted=True), item(2, X), item(3, ADMIN_COURSE)]

    out = run(session_factory, canvas)
    assert out is not None and out.needs_notify

    lk = db.get(CanvasLink, uid)
    assert lk.initial_synced_at == NOW and lk.last_sync_at == NOW
    assert lk.next_sync_at == NOW + timedelta(seconds=900)
    # 運用者が受講していないコースは作って全員の一覧に出す
    x = db.get(Course, X)
    assert (x.admin_enrolled, x.is_active, x.quarter) == (False, True, 3)
    # 今のQの受講コースに自動でチェックが入る（1Q の OLD は入らない）
    sel = set(db.execute(select(UserCourse.course_id).where(UserCourse.user_id == uid)).scalars())
    assert sel == {ADMIN_COURSE, X}
    # 初回取得で見つかった課題は新着にしない。提出済みは自動で付く
    assert db.get(Assignment, "assignment:1").no_new_notice is True
    st = db.get(UserAssignmentState, {"user_id": uid, "assignment_id": "assignment:1"})
    assert st.done_source == "canvas"
    # 運用者のコースの課題も、取得元として記録される
    assert db.get(AssignmentSource, {"assignment_id": "assignment:3", "source": f"user:{uid}"})


def test_連携ごとに1回だけ過去の課題をさかのぼって反映する(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict
) -> None:
    """締切が過ぎた課題は普段の取得範囲に入らず、出したのに「未提出（期限切れ）」で並び続けていた。"""
    uid = base["a"]
    link(db, uid, "tok-a")
    canvas.courses["tok-a"] = [raw_course(X, 3)]
    past = NOW - timedelta(days=30)
    submitted_old = replace(item(10, X, submitted=True), due_at=past)
    missed_old = replace(item(11, X), due_at=past)
    canvas.planner["tok-a"] = [submitted_old, missed_old, item(12, X)]

    run(session_factory, canvas)
    assert canvas.planner_days_back == [member_sync.BACKFILL_DAYS]
    lk = db.get(CanvasLink, uid)
    assert lk.backfilled_at == NOW
    # 過去に出した課題は提出済み、出していない課題はそのまま（記録なし）
    st = db.get(UserAssignmentState, {"user_id": uid, "assignment_id": "assignment:10"})
    assert st is not None and st.done_source == "canvas"
    assert db.get(UserAssignmentState, {"user_id": uid, "assignment_id": "assignment:11"}) is None
    # さかのぼりで見つかった課題は新着にしない
    assert db.get(Assignment, "assignment:10").no_new_notice is True

    # 2回目からは普段の範囲（昨日から先）だけ
    run(session_factory, canvas, NOW + timedelta(minutes=16))
    assert canvas.planner_days_back == [member_sync.BACKFILL_DAYS, 1]
    assert db.get(CanvasLink, uid).backfilled_at == NOW


def test_すでに連携している人も次の通常取得で1回さかのぼる(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict
) -> None:
    uid = base["b"]
    add_course(db, X, 3)
    lk = link(db, uid, "tok-b", synced=True, courses=(X,))
    lk.backfilled_at = None  # この機能を入れる前から連携していた人
    lk.next_sync_at = NOW - timedelta(minutes=1)
    old = replace(item(20, X, submitted=True), due_at=NOW - timedelta(days=20))
    canvas.planner["tok-b"] = [old]
    # 取得範囲の外にある（返ってこない）課題を、さかのぼりの取得で「消えた」と判定しない
    db.add(Assignment(id="assignment:99", course_id=X, type="assignment", title="別の課題",
                      due_at=NOW + timedelta(days=3), first_seen_at=NOW))
    db.flush()

    run(session_factory, canvas)
    assert canvas.planner_days_back == [member_sync.BACKFILL_DAYS]
    st = db.get(UserAssignmentState, {"user_id": uid, "assignment_id": "assignment:20"})
    assert st is not None and st.done_source == "canvas"
    assert db.get(Assignment, "assignment:99").deleted_at is None
    db.refresh(lk)  # 取得ジョブは別のセッションで書くので、読み直す
    assert lk.backfilled_at == NOW


def test_さかのぼりでは採点やコメントの通知を作らない(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict
) -> None:
    """見ていない間に採点された古い課題が、今の「採点されました」として全員に届いてしまった。"""
    from app.models import FeedbackEvent

    uid = base["b"]
    add_course(db, X, 3, admin=True)  # 高速取得（昨日から先だけ）の対象にしない
    lk = link(db, uid, "tok-b", synced=True, courses=(X,))
    lk.backfilled_at = None
    lk.next_sync_at = NOW - timedelta(minutes=1)
    old = replace(item(40, X, submitted=True), due_at=NOW - timedelta(days=20), graded=True, has_feedback=True)
    db.add(Assignment(id="assignment:40", course_id=X, type="assignment", title="課題40",
                      due_at=old.due_at, first_seen_at=NOW))
    # 前に見た時は採点もコメントもなかった（その後、見ていない間に付いた）
    db.add(AssignmentSource(assignment_id="assignment:40", source=f"user:{uid}", submitted=True,
                            graded=False, has_feedback=False, flags_initialized=True, last_seen_at=NOW - timedelta(days=25)))
    db.flush()
    canvas.planner["tok-b"] = [old]

    run(session_factory, canvas)
    assert db.execute(select(FeedbackEvent).where(FeedbackEvent.user_id == uid)).first() is None
    # 状態は更新される（次からは「変わった時」だけ通知）
    src = db.get(AssignmentSource, {"assignment_id": "assignment:40", "source": f"user:{uid}"})
    db.refresh(src)
    assert src.graded is True and src.has_feedback is True


def test_手で付けた提出済みはさかのぼりでも変えない(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict
) -> None:
    uid = base["c"]
    add_course(db, X, 3)
    lk = link(db, uid, "tok-c", synced=True, courses=(X,))
    lk.backfilled_at = None
    lk.next_sync_at = NOW - timedelta(minutes=1)
    old = replace(item(30, X, submitted=False), due_at=NOW - timedelta(days=20))
    db.add(Assignment(id="assignment:30", course_id=X, type="assignment", title="課題30",
                      due_at=old.due_at, first_seen_at=NOW))
    db.flush()
    db.add(UserAssignmentState(user_id=uid, assignment_id="assignment:30", done_at=NOW, done_source="manual"))
    db.flush()
    canvas.planner["tok-c"] = [old]
    run(session_factory, canvas)
    st = db.get(UserAssignmentState, {"user_id": uid, "assignment_id": "assignment:30"})
    assert st.done_source == "manual" and st.done_at is not None


def test_通常取得は15分ごと(db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict) -> None:
    link(db, base["a"], "tok-a")
    canvas.courses["tok-a"] = [raw_course(X, 3)]
    run(session_factory, canvas)
    n = len(canvas.calls)

    run(session_factory, canvas, NOW + timedelta(minutes=1))
    run(session_factory, canvas, NOW + timedelta(minutes=14))
    normal = [c for c in canvas.calls[n:] if c[1] == "planner" and c[2] is None]
    assert normal == []

    run(session_factory, canvas, NOW + timedelta(minutes=15))
    normal = [c for c in canvas.calls[n:] if c[1] == "planner" and c[2] is None]
    assert len(normal) == 1


def test_2回目以降に見つかった課題は新着になる(db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict) -> None:
    link(db, base["a"], "tok-a")
    canvas.courses["tok-a"] = [raw_course(X, 3)]
    run(session_factory, canvas)
    canvas.planner["tok-a"] = [item(9, X)]
    run(session_factory, canvas, NOW + timedelta(minutes=15))
    assert db.get(Assignment, "assignment:9").no_new_notice is False


def test_通常取得は同時に10人までで失敗を隔離する(db, session_factory, canvas, base, monkeypatch):
    active = peak = 0
    original = FakeClient.fetch_courses

    async def delayed(self):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0)
        active -= 1
        return await original(self)

    monkeypatch.setattr(FakeClient, "fetch_courses", delayed)
    for i in range(22):
        user = User(display_name=f"学生{i}")
        db.add(user)
        db.flush()
        link(db, user.id, f"tok-{i}")
    canvas.errors["tok-2"] = RuntimeError("取得失敗")
    result = run(session_factory, canvas)
    assert peak == 10
    assert len([t for t, kind, _ in canvas.calls if kind == "planner" and t.startswith("tok-")]) == 19
    assert len({t for t, kind, _ in canvas.calls if kind == "courses"}) == 20
    run(session_factory, canvas, NOW + timedelta(minutes=1))
    assert len({t for t, kind, _ in canvas.calls if kind == "courses"}) == 22


# --- 高速取得 ---


def test_代表はできるだけ少ない人数で全コースを覆う(db: Session, base: dict) -> None:
    for cid in (X, Y, Z):
        add_course(db, cid)
    add_course(db, OLD, 1)
    link(db, base["a"], "tok-a", synced=True, courses=(X, Y, OLD))
    link(db, base["b"], "tok-b", synced=True, courses=(Y, Z))
    link(db, base["c"], "tok-c", synced=True, courses=(Z,))
    plan = plan_fast_fetch(db, NOW, current_quarter_from_db(db, NOW))
    # a が X,Y を、残りの Z は b と c が同数なので user_id の小さい b。終わったQの OLD は対象外
    assert plan == {base["a"]: [X, Y], base["b"]: [Z]}


def test_運用者のコースは高速取得しない(db: Session, base: dict) -> None:
    link(db, base["a"], "tok-a", synced=True, courses=(ADMIN_COURSE,))
    assert plan_fast_fetch(db, NOW, current_quarter_from_db(db, NOW)) == {}


def test_高速取得は1分ごとに運用者の受講していないコースだけを取る(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict
) -> None:
    add_course(db, X)
    link(db, base["a"], "tok-a", synced=True, courses=(ADMIN_COURSE, X))
    canvas.planner["tok-a"] = [item(1, X), item(2, ADMIN_COURSE)]

    out = run(session_factory, canvas)
    fast = [c for c in canvas.calls if c[1] == "planner" and c[2] is not None]
    assert fast == [("tok-a", "planner", [X])]
    # 新しい課題なので、取得直後の通知判定の対象
    assert out.needs_notify
    a1 = db.get(Assignment, "assignment:1")
    assert a1 is not None and a1.no_new_notice is False
    assert db.get(Assignment, "assignment:2") is None  # 運用者のコースは高速取得では取らない

    run(session_factory, canvas, NOW + timedelta(minutes=1))
    fast = [c for c in canvas.calls if c[1] == "planner" and c[2] is not None]
    assert len(fast) == 2


def test_失敗したら再試行を延ばし_代表を別の人に替える(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict
) -> None:
    add_course(db, X)
    link(db, base["a"], "tok-a", synced=True, courses=(X,))
    link(db, base["b"], "tok-b", synced=True, courses=(X,))
    canvas.errors["tok-a"] = CanvasError("500")

    run(session_factory, canvas)
    a = db.get(CanvasLink, base["a"])
    assert a.fail_count == 1 and a.retry_after == NOW + timedelta(seconds=60)

    # 次の分は a が延長中なので b が代表になる
    run(session_factory, canvas, NOW + timedelta(seconds=30))
    fast = [c[0] for c in canvas.calls if c[1] == "planner" and c[2] is not None]
    assert fast == ["tok-a", "tok-b"]

    # 失敗が続くと 1分・2分・4分…と延び、最大2時間
    for _ in range(12):
        member_sync.record_failure(a, NOW, "x")
    assert a.retry_after == NOW + timedelta(hours=2)


def test_401なら連携を切れた扱いにして本人に1回だけ知らせる(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict
) -> None:
    uid = base["a"]
    link(db, uid, "tok-a")
    canvas.errors["tok-a"] = CanvasAuthError("401")
    out = run(session_factory, canvas)
    assert out.invalidated == [uid] and out.needs_notify
    lk = db.get(CanvasLink, uid)
    assert lk.status == "invalid"

    sent: list[tuple[int, str]] = []

    def sender(_db: Session, user_id: int, **kw: Any) -> tuple[int, int]:
        sent.append((user_id, kw["title"]))
        return 1, 0

    # 深夜（日本時間 2時）は送らない
    night = datetime(2026, 9, 29, 17, 0, tzinfo=timezone.utc)
    assert notify.notify_invalid_links(db, night, sender) == 0
    assert notify.notify_invalid_links(db, NOW, sender) == 1
    assert notify.notify_invalid_links(db, NOW, sender) == 0
    assert sent == [(uid, "Canvas連携が切れました")]

    # 切れた人は取得しない
    run(session_factory, canvas, NOW + timedelta(hours=1))
    assert [c for c in canvas.calls if c[0] == "tok-a"] == [("tok-a", "courses", None)]


def test_権限がない401では連携を切らない(db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict) -> None:
    uid = base["a"]
    link(db, uid, "tok-a")
    canvas.errors["tok-a"] = CanvasForbidden("401（権限がない）")
    out = run(session_factory, canvas)
    assert out.invalidated == []
    lk = db.get(CanvasLink, uid)
    assert lk.status == "ok" and lk.fail_count == 1


def test_復号できなければ切れた扱い(db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict) -> None:
    lk = link(db, base["a"], "tok-a")
    lk.token_enc = encrypt_token("tok-a", Fernet.generate_key().decode())  # 別の鍵
    db.flush()
    out = run(session_factory, canvas)
    assert out.invalidated == [base["a"]]
    assert [c for c in canvas.calls if c[0] == "tok-a"] == []


def test_鍵が未設定ならメンバーの取得はせず運用者の締切なし確認だけ行う(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        member_sync, "get_settings",
        lambda: Settings(canvas_base_url="https://x", canvas_token="admin-token", canvas_token_key=""),
    )
    add_course(db, X)
    link(db, base["a"], "tok-a", synced=True, courses=(X,))
    run(session_factory, canvas)
    assert [(c[0], c[1]) for c in canvas.calls] == [("admin-token", "undated")]


# --- 締切のない課題の確認 ---


def test_締切のない課題は今のQの全コースを毎分確認する(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict
) -> None:
    add_course(db, X)
    add_course(db, OLD, 1)
    link(db, base["a"], "tok-a", synced=True, courses=(X, OLD))
    canvas.undated[("admin-token", ADMIN_COURSE)] = [item(50, ADMIN_COURSE, due=False)]
    canvas.undated[("tok-a", X)] = [item(51, X, due=False, submitted=True)]

    out = run(session_factory, canvas)
    run(session_factory, canvas, NOW + timedelta(minutes=1))
    undated = [(c[0], c[2]) for c in canvas.calls if c[1] == "undated"]
    # 運用者のコースは運用者のトークン、それ以外は受講している人のトークン。終わったQは見ない
    assert undated == [("admin-token", ADMIN_COURSE), ("tok-a", X)] * 2
    assert out.needs_notify  # 新しく見つかったので、取得直後に通知判定する
    assert db.get(Assignment, "assignment:50").due_at is None
    st = db.get(UserAssignmentState, {"user_id": base["a"], "assignment_id": "assignment:51"})
    assert st is not None and st.done_source == "canvas"


def test_設定で1分に1コースずつの巡回にできる(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        member_sync, "get_settings", lambda: settings().model_copy(update={"undated_check_all": False})
    )
    add_course(db, X)
    link(db, base["a"], "tok-a", synced=True, courses=(X,))
    for m in range(3):
        run(session_factory, canvas, NOW + timedelta(minutes=m))
    undated = [(c[0], c[2]) for c in canvas.calls if c[1] == "undated"]
    assert undated == [("admin-token", ADMIN_COURSE), ("tok-a", X), ("admin-token", ADMIN_COURSE)]


def test_締切のない課題の確認では他の課題を消さない(
    db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict
) -> None:
    canvas.undated[("admin-token", ADMIN_COURSE)] = []
    db.add(Assignment(id="assignment:7", course_id=ADMIN_COURSE, type="assignment", title="t",
                      due_at=NOW + timedelta(days=1), first_seen_at=NOW))
    db.flush()
    db.add(AssignmentSource(assignment_id="assignment:7", source="admin", last_seen_at=NOW))
    db.flush()
    link(db, base["a"], "tok-a", synced=True)
    run(session_factory, canvas)
    assert db.get(Assignment, "assignment:7").deleted_at is None


# --- アプリを開いた時の取得 ---


def test_開いた時の取得は1分に1回まで(db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict) -> None:
    uid = base["a"]
    link(db, uid, "tok-a")
    canvas.courses["tok-a"] = [raw_course(X, 3)]

    def now_sync(t: datetime):  # noqa: ANN202
        return asyncio.run(sync_member_now(session_factory, uid, t, client_factory=canvas.factory))

    assert now_sync(NOW) is not None
    assert now_sync(NOW + timedelta(seconds=59)) is None
    assert now_sync(NOW + timedelta(seconds=60)) is not None
    # 連携していない人は何もしない
    assert asyncio.run(sync_member_now(session_factory, base["b"], NOW, client_factory=canvas.factory)) is None


def test_提出直後の取得は10秒に縮まる(db: Session, session_factory: sessionmaker, canvas: FakeCanvas, base: dict) -> None:
    uid = base["a"]
    link(db, uid, "tok-a")
    canvas.courses["tok-a"] = [raw_course(X, 3)]

    def now_sync(t: datetime, force: bool):  # noqa: ANN202
        return asyncio.run(
            sync_member_now(session_factory, uid, t, client_factory=canvas.factory, force=force)
        )

    assert now_sync(NOW, False) is not None
    assert now_sync(NOW + timedelta(seconds=5), True) is None
    assert now_sync(NOW + timedelta(seconds=30), False) is None
    assert now_sync(NOW + timedelta(seconds=30), True) is not None


def test_受講をやめたコースは外し_終わったQのコースは残す(db: Session) -> None:
    user = User(display_name="友人")
    db.add(user)
    db.flush()
    link = CanvasLink(user_id=user.id, token_enc="x", canvas_user_id=1)
    db.add(link)
    db.flush()
    member_sync.upsert_member_courses(db, link, [raw_course(X, 3), raw_course(Y, 3), raw_course(OLD, 1)], NOW)
    db.add_all([UserCourse(user_id=user.id, course_id=c) for c in (X, Y, OLD)])
    db.flush()

    member_sync.upsert_member_courses(db, link, [raw_course(X, 3)], NOW)
    left = db.execute(select(UserCourse.course_id).where(UserCourse.user_id == user.id)).scalars()
    assert set(left) == {X, OLD}



def test_小テストの条件を代表だけが確認する(db, session_factory, canvas, base):
    from app.api.quiz import _info_cache

    add_course(db, X)
    add_course(db, OLD, 1)
    for name in ("a", "b"):
        link(db, base[name], name, synced=True, courses=(X, OLD))
    for cid, aid, kind, due in [
        (X, "assignment:11", "new", None),
        (ADMIN_COURSE, "quiz:22", "classic", NOW + timedelta(days=1)),
        (OLD, "assignment:33", "new", None),
        (X, "assignment:44", "classic", NOW),
    ]:
        db.add(Assignment(id=aid, course_id=cid, type=aid.split(":")[0], quiz_kind=kind, title=aid, due_at=due))
    db.commit()
    canvas.conditions[X] = ([{"id": 11, "allowed_attempts": 1}], [])
    canvas.conditions[ADMIN_COURSE] = ([{"id": 12, "quiz_id": 22}], [{"id": 22, "time_limit": 10}])
    run(session_factory, canvas)
    assert sorted((t, arg) for t, name, arg in canvas.calls if name == "conditions") == [
        ("a", (X, False)), ("admin-token", (ADMIN_COURSE, True))]
    db.expire_all()
    assert db.get(Assignment, "quiz:22").quiz_version == 0
    for uid in (1, 2):
        _info_cache[uid, "assignment:11"] = (0, {}, 0)
    canvas.conditions[X][0][0]["allowed_attempts"] = 2
    canvas.conditions[ADMIN_COURSE][1][0]["time_limit"] = 20
    run(session_factory, canvas, NOW + timedelta(minutes=1))
    run(session_factory, canvas, NOW + timedelta(minutes=2))
    db.expire_all()
    assert db.get(Assignment, "quiz:22").quiz_version == 1
    assert db.get(Assignment, "assignment:11").quiz_version == 1
    assert not any(key[1] == "assignment:11" for key in _info_cache)
    canvas.conditions[X] = CanvasAuthError("401")
    run(session_factory, canvas, NOW + timedelta(minutes=3))
    canvas.conditions[X] = ([], [])
    run(session_factory, canvas, NOW + timedelta(minutes=4))
    db.expire_all()
    assert ("b", "conditions", (X, False)) in canvas.calls
    assert db.get(Assignment, "assignment:11").quiz_version == 1


def test_partial_quiz_conditions():
    row = Assignment(id="quiz:22", type="quiz", quiz_kind="classic", quiz_version=0)
    item = {"id": 1, "quiz_id": 22}
    quiz = {"id": 22}

    def check(quizzes):
        return member_sync._quiz_changes([row], [item], quizzes)

    assert check([]) == []
    item["allowed_attempts"] = 2
    assert check([]) == [row.id]
    assert check([quiz]) == []
    assert check([{"id": 33}]) == []
    assert check([quiz]) == []
    for key, value in [("access_code", "secret"), ("one_question_at_a_time", True),
                       ("ip_filter", "restricted"), ("question_count", 10)]:
        assert check([]) == []
        quiz[key] = value
        assert check([quiz]) == [row.id]
    quiz.update(access_code="replaced", ip_filter="changed")
    assert check([quiz]) == []
    assert row.quiz_version == 5


def test_course_error_does_not_pause_conditions(db, session_factory, canvas, base):
    add_course(db, X)
    link(db, base["a"], "a", synced=True, courses=(X,))
    for cid in (X, ADMIN_COURSE):
        db.add(Assignment(id=f"quiz:{cid}", course_id=cid, type="quiz", title="quiz"))
        canvas.conditions[cid] = CanvasForbidden("403")
    db.commit()
    run(session_factory, canvas)
    db.expire_all()
    assert db.get(CanvasLink, base["a"]).last_error is None
    assert member_sync.state.may_run(db, NOW)


def test_100人の通常取得が15分ごとに重複なく回る(db, session_factory, canvas):
    tokens = [f"student-{i}" for i in range(100)]
    for token in tokens:
        user = User(display_name=token)
        db.add(user)
        db.flush()
        link(db, user.id, token)
    for cycle in range(2):
        canvas.calls.clear()
        for minute in range(15):
            run(session_factory, canvas, NOW + timedelta(minutes=cycle * 15 + minute))
        full = [t for t, kind, scope in canvas.calls if kind == "planner" and scope is None]
        assert sorted(full) == sorted(tokens)


def test_100人を独立したSQLite接続で並列同期する(tmp_path, migrated_engine, canvas, monkeypatch):
    from app.db import create_db_engine

    engine = create_db_engine(f"sqlite:///{(tmp_path / 'members.db').as_posix()}")
    sf = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    original = FakeClient.fetch_courses
    peak = 0

    async def delayed(self):
        nonlocal peak
        peak = max(peak, engine.pool.checkedout())
        await asyncio.sleep(0)
        return await original(self)

    monkeypatch.setattr(FakeClient, "fetch_courses", delayed)
    try:
        with migrated_engine.connect() as src, engine.connect() as dest:
            src.connection.driver_connection.backup(dest.connection.driver_connection)
        with sf.begin() as db:
            for i in range(100):
                user = User(display_name=f"学生{i}")
                db.add(user)
                db.flush()
                link(db, user.id, f"負荷試験{i}")
        for minute in range(5):
            run(sf, canvas, NOW + timedelta(minutes=minute))
            assert engine.pool.checkedout() == 0
            with sf() as db:
                links = list(db.scalars(select(CanvasLink)))
                assert all(row.fail_count == 0 for row in links)
                assert sum(row.last_sync_at is not None for row in links) == 20 * (minute + 1)
        assert peak == 10
    finally:
        engine.dispose()


@pytest.mark.parametrize("code", [429, 403])
def test_レート制限の本人だけ再試行する(db, session_factory, canvas, base, code, monkeypatch):
    import httpx
    from app.canvas.client import CanvasClient

    original = FakeClient.fetch_courses

    async def fetch_courses(self):
        if self.token == "a":
            transport = httpx.MockTransport(lambda _: httpx.Response(code, text="Rate Limit Exceeded"))
            async with httpx.AsyncClient(transport=transport) as http:
                await CanvasClient("https://canvas.example", self.token, client=http).fetch_courses()
        return await original(self)

    a = link(db, base["a"], "a")
    b = link(db, base["b"], "b")
    with monkeypatch.context() as patch:
        patch.setattr(FakeClient, "fetch_courses", fetch_courses)
        run(session_factory, canvas)
    db.expire_all()
    assert a.status == "ok" and a.retry_after == NOW + timedelta(minutes=1)
    assert b.last_sync_at == NOW and b.retry_after is None
    canvas.calls.clear()
    run(session_factory, canvas, NOW + timedelta(seconds=59))
    assert not any(t in {"a", "b"} for t, *_ in canvas.calls)
    run(session_factory, canvas, NOW + timedelta(minutes=1))
    db.expire_all()
    assert a.retry_after is None and a.last_sync_at == NOW + timedelta(minutes=1)
    assert b.last_sync_at == NOW
