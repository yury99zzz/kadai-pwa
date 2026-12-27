"""「出したつもり」の検知と、採点・コメント・再提出の通知、自分の提出の表示。

現在時刻は引数で渡す。Canvas は偽物に差し替える。
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import submit as submit_api
from app.canvas.client import CanvasClient, PlannerItem
from app.canvas.token_crypto import encrypt_token
from app.config import Settings
from app.db import get_db
from app.jobs.notify import compose_message, notify_once
from app.jobs.sync import apply_planner_items, user_source
from app.main import app
from app.models import (
    Assignment,
    AssignmentSource,
    CanvasLink,
    Course,
    FeedbackEvent,
    Invite,
    Notification,
    PushSubscription,
    User,
    UserAssignmentState,
    UserCourse,
)
from app.security import register_limiter

# 日本時間 2026-09-29 12:00（深夜ではない）
NOW = datetime(2026, 9, 29, 3, 0, tzinfo=timezone.utc)
KEY = Fernet.generate_key().decode()


class Sender:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, _db: Session, user_id: int, title: str, body: str, url: str) -> tuple[int, int]:
        self.calls.append({"user_id": user_id, "title": title, "body": body, "url": url})
        return 1, 0


def item(n: int, *, type_: str = "assignment", submitted: bool = False, graded: bool = False,
         feedback: bool = False, redo: bool = False, due: timedelta = timedelta(hours=2)) -> PlannerItem:
    return PlannerItem(
        assignment_id=f"{type_}:{n}", canvas_id=n, type=type_, course_id=1, title=f"課題Ｎｏ．{n}",
        due_at=NOW + due, html_url=None, canvas_updated_at=NOW, submitted=submitted,
        graded=graded, has_feedback=feedback, redo_request=redo,
    )


@pytest.fixture
def world(db: Session) -> dict:
    """構造力学のコース、連携している友人（通知先あり、コース選択済み）。"""
    db.add(Course(id=1, name="構造力学及び演習Ⅱ(3Q)", first_synced_at=NOW - timedelta(days=30)))
    # 新着の通知は、この試験で見たい通知と混ざらないようにオフにする
    user = User(display_name="友人", created_at=NOW - timedelta(days=10), notify_new=False)
    db.add(user)
    db.flush()
    db.merge(UserCourse(user_id=user.id, course_id=1))
    db.add(PushSubscription(user_id=user.id, endpoint="https://example.test/f", p256dh="k", auth="a"))
    db.add(CanvasLink(user_id=user.id, token_enc=encrypt_token("tok", KEY), canvas_user_id=9,
                      initial_synced_at=NOW - timedelta(days=1)))
    db.flush()
    return {"user": user, "source": user_source(user.id)}


def events(db: Session) -> list[tuple[str, str]]:
    return [(e.assignment_id, e.kind) for e in db.execute(select(FeedbackEvent).order_by(FeedbackEvent.id)).scalars()]


# --- 採点・コメント・再提出の「なし→あり」 ---


def test_最初の記録では通知の出来事を作らない(db: Session, world: dict) -> None:
    """すでに採点されている課題で、連携した瞬間に一斉に通知しない。"""
    apply_planner_items(db, [item(1, graded=True, feedback=True)], NOW,
                        source=world["source"], owner_user_id=world["user"].id)
    assert events(db) == []


def test_なしからありに変わったら出来事を作る(db: Session, world: dict) -> None:
    src, uid = world["source"], world["user"].id
    apply_planner_items(db, [item(1), item(2)], NOW, source=src, owner_user_id=uid)
    apply_planner_items(db, [item(1, graded=True, feedback=True), item(2, redo=True)],
                        NOW + timedelta(minutes=1), source=src, owner_user_id=uid)
    assert events(db) == [("assignment:1", "graded"), ("assignment:1", "feedback"), ("assignment:2", "redo")]
    # 変わらなければ二度作らない
    apply_planner_items(db, [item(1, graded=True, feedback=True), item(2, redo=True)],
                        NOW + timedelta(minutes=2), source=src, owner_user_id=uid)
    assert len(events(db)) == 3


def test_同じ人に別の取得元から同じ出来事が来ても1つだけ(db: Session, world: dict) -> None:
    """運用者が自分でも連携している時、運用者の取得と本人の取得の両方で採点を見つける。"""
    uid = world["user"].id
    for src in ("admin", world["source"]):
        apply_planner_items(db, [item(1)], NOW, source=src, owner_user_id=uid)
    for src in ("admin", world["source"]):
        apply_planner_items(db, [item(1, graded=True)], NOW + timedelta(minutes=1), source=src, owner_user_id=uid)
    assert events(db) == [("assignment:1", "graded")]


def test_クイズの採点は通知しない(db: Session, world: dict) -> None:
    src, uid = world["source"], world["user"].id
    apply_planner_items(db, [item(5, type_="quiz")], NOW, source=src, owner_user_id=uid)
    apply_planner_items(db, [item(5, type_="quiz", graded=True, feedback=True)], NOW, source=src, owner_user_id=uid)
    assert events(db) == [("quiz:5", "feedback")]


def test_採点は公開されてから(db: Session) -> None:
    """Planner の graded が真でも posted_at がなければ（非公開なら）採点済みにしない。"""

    def handler(_req: httpx.Request) -> httpx.Response:
        base = {"plannable_type": "assignment", "course_id": 1, "plannable": {"title": "t", "due_at": None}}
        return httpx.Response(200, json=[
            {**base, "plannable_id": 1, "submissions": {"submitted": True, "graded": True, "posted_at": None}},
            {**base, "plannable_id": 2, "submissions": {"submitted": True, "graded": True, "posted_at": "2026-09-29T00:00:00Z",
                                                        "has_feedback": True, "redo_request": True}},
        ])

    import asyncio

    async def run() -> list[PlannerItem]:
        async with CanvasClient("https://x", "t", client=httpx.AsyncClient(transport=httpx.MockTransport(handler))) as c:
            return await c.fetch_planner_items()

    a, b = asyncio.run(run())
    assert (a.graded, b.graded, b.has_feedback, b.redo_request) == (False, True, True, True)


def test_採点などの通知を送り_送ったら二度送らない(db: Session, world: dict) -> None:
    src, uid = world["source"], world["user"].id
    apply_planner_items(db, [item(1, due=timedelta(days=5))], NOW, source=src, owner_user_id=uid)
    apply_planner_items(db, [item(1, graded=True, due=timedelta(days=5))], NOW, source=src, owner_user_id=uid)
    sender = Sender()
    notify_once(db, NOW, sender)
    assert [c["title"] for c in sender.calls] == ["採点結果が公開されました"]
    assert sender.calls[0]["url"] == "/a/assignment:1"
    notify_once(db, NOW + timedelta(minutes=1), sender)
    assert len(sender.calls) == 1


def test_深夜は採点などの通知を送らず明けてから送る(db: Session, world: dict) -> None:
    uid = world["user"].id
    db.add(Assignment(id="assignment:1", course_id=1, type="assignment", title="課題Ｎｏ．１", first_seen_at=NOW))
    db.flush()
    night = datetime(2026, 9, 29, 17, 0, tzinfo=timezone.utc)  # 日本時間 2:00
    db.add(FeedbackEvent(user_id=uid, assignment_id="assignment:1", kind="feedback", created_at=night))
    db.flush()
    sender = Sender()
    notify_once(db, night, sender)
    assert sender.calls == []
    notify_once(db, datetime(2026, 9, 29, 22, 0, tzinfo=timezone.utc), sender)  # 日本時間 7:00
    assert [c["title"] for c in sender.calls] == ["先生からコメントが届きました"]


def test_通知オフや古い出来事は送らずに済ませる(db: Session, world: dict) -> None:
    user = world["user"]
    db.add(Assignment(id="assignment:1", course_id=1, type="assignment", title="t", first_seen_at=NOW))
    db.flush()
    db.add(FeedbackEvent(user_id=user.id, assignment_id="assignment:1", kind="graded", created_at=NOW - timedelta(days=8)))
    db.flush()
    sender = Sender()
    notify_once(db, NOW, sender)
    assert sender.calls == []
    user.notify_feedback = False
    db.add(FeedbackEvent(user_id=user.id, assignment_id="assignment:1", kind="redo", created_at=NOW))
    db.flush()
    notify_once(db, NOW, sender)
    assert sender.calls == []
    assert all(e.notified_at is not None for e in db.execute(select(FeedbackEvent)).scalars())


# --- 出したつもり ---


def _setup_mismatch(db: Session, world: dict, *, types: list[str], canvas_submitted: bool,
                    done_source: str = "manual", due: timedelta = timedelta(hours=2)) -> None:
    src, uid = world["source"], world["user"].id
    apply_planner_items(db, [item(1, submitted=canvas_submitted, due=due)], NOW - timedelta(days=1),
                        source=src, owner_user_id=uid)
    a = db.get(Assignment, "assignment:1")
    a.submission_types = json.dumps(types)
    db.add(UserAssignmentState(user_id=uid, assignment_id="assignment:1", done_at=NOW - timedelta(hours=5),
                               done_source=done_source))
    # 24h・3h のリマインドは送信済みとして、出したつもりだけを見る
    for kind in ("24h", "3h", "1h"):
        db.add(Notification(user_id=uid, assignment_id="assignment:1", kind=kind,
                            due_at_snapshot=a.due_at, status="sent", created_at=NOW))
    db.flush()


def test_手で提出済みにしたのにCanvasでは未提出なら締切3時間前に知らせる(db: Session, world: dict) -> None:
    _setup_mismatch(db, world, types=["online_upload"], canvas_submitted=False)
    sender = Sender()
    notify_once(db, NOW, sender)
    assert [c["title"] for c in sender.calls] == ["Canvasでは未提出です"]
    assert "提出済みにしていますが" in sender.calls[0]["body"]
    notify_once(db, NOW + timedelta(minutes=1), sender)
    assert len(sender.calls) == 1  # 1回だけ


def test_締切まで3時間より前は知らせない(db: Session, world: dict) -> None:
    _setup_mismatch(db, world, types=["online_upload"], canvas_submitted=False, due=timedelta(hours=5))
    sender = Sender()
    notify_once(db, NOW, sender)
    assert sender.calls == []


@pytest.mark.parametrize(
    ("types", "submitted", "source"),
    [
        (["on_paper"], False, "manual"),  # 紙で出す課題は Canvas で分からない
        (["external_tool"], False, "manual"),
        (["online_upload"], True, "manual"),  # Canvas でも提出済み
        (["online_upload"], False, "canvas"),  # 手で付けたものではない
    ],
)
def test_出したつもりにならない場合(db: Session, world: dict, types: list[str], submitted: bool, source: str) -> None:
    _setup_mismatch(db, world, types=types, canvas_submitted=submitted, done_source=source)
    sender = Sender()
    notify_once(db, NOW, sender)
    assert sender.calls == []


def test_連携していなければ出したつもりは分からない(db: Session, world: dict) -> None:
    _setup_mismatch(db, world, types=["online_upload"], canvas_submitted=False)
    db.delete(db.get(CanvasLink, world["user"].id))
    db.flush()
    sender = Sender()
    notify_once(db, NOW, sender)
    assert sender.calls == []


def test_出したつもりの文面() -> None:
    from app.jobs.notify import Candidate

    title, body, _ = compose_message(
        [Candidate(1, "assignment:1", "mismatch", NOW, "課題Ｎｏ．３", "構造力学", NOW)], NOW
    )
    assert title == "Canvasでは未提出です"
    assert "課題Ｎｏ．３" in body


# --- API ---


class FakeCanvas:
    def __init__(self) -> None:
        self.sub: dict = {}

    def __call__(self, _base: str, _token: str, priority: bool = False) -> "FakeClient":
        return FakeClient(self)


class FakeClient:
    def __init__(self, c: FakeCanvas) -> None:
        self.c = c

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_a: object) -> None:
        pass

    async def fetch_my_submission(self, _c: int, _a: int) -> dict:
        if getattr(self.c, "sub_error", None) is not None:
            raise self.c.sub_error
        return self.c.sub


@pytest.fixture
def client(db: Session, session_factory: object, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    canvas = FakeCanvas()
    monkeypatch.setattr(submit_api, "get_settings", lambda: Settings(canvas_base_url="https://x", canvas_token_key=KEY))
    register_limiter.reset()
    submit_api.my_submission_limiter.reset()
    db.add(Invite(code="ABC123", max_uses=10))
    db.add(Course(id=1, name="構造力学及び演習Ⅱ(3Q)", first_synced_at=NOW))
    db.flush()
    db.add(Assignment(id="assignment:1", course_id=1, type="assignment", title="課題Ｎｏ．１",
                      first_seen_at=NOW, due_at=datetime.now(timezone.utc) + timedelta(hours=2),
                      submission_types='["online_upload"]'))
    db.flush()
    app.state.session_factory = session_factory
    app.state.canvas_client_factory = canvas
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        # 運用者を先に作り、2人目（テストの人）は運用者にしない
        c.post("/api/register", json={"invite_code": "ABC123", "display_name": "運用者"})
        c.cookies.clear()
        uid = c.post("/api/register", json={"invite_code": "ABC123", "display_name": "友人"}).json()["id"]
        db.merge(UserCourse(user_id=uid, course_id=1))
        db.flush()
        c.uid = uid  # type: ignore[attr-defined]
        c.canvas = canvas  # type: ignore[attr-defined]
        yield c
    app.dependency_overrides.clear()
    app.state.canvas_client_factory = None


def test_一覧と詳細に出したつもりの印が付く(client: TestClient, db: Session) -> None:
    uid = client.uid  # type: ignore[attr-defined]
    db.add(CanvasLink(user_id=uid, token_enc=encrypt_token("tok", KEY), canvas_user_id=9))
    db.add(AssignmentSource(assignment_id="assignment:1", source=user_source(uid), submitted=False, last_seen_at=NOW))
    db.flush()
    assert client.put("/api/assignments/assignment:1/done").status_code == 204
    done = client.get("/api/assignments?status=done").json()
    assert done[0]["canvas_unsubmitted"] is True
    assert client.get("/api/assignments/assignment:1").json()["canvas_unsubmitted"] is True
    # Canvas で提出済みになれば消える
    db.get(AssignmentSource, {"assignment_id": "assignment:1", "source": user_source(uid)}).submitted = True
    db.flush()
    assert client.get("/api/assignments/assignment:1").json()["canvas_unsubmitted"] is False


@pytest.mark.parametrize(("state", "graded"), [("graded", True), ("submitted", False), (None, False)])
def test_採点状態は点数と独立(client: TestClient, db: Session, state: str | None, graded: bool) -> None:
    uid = client.uid  # type: ignore[attr-defined]
    db.add(CanvasLink(user_id=uid, token_enc=encrypt_token("tok", KEY), canvas_user_id=9))
    db.flush()
    sub = {
        "grade": "0", "score": 0,
        "submission_comments": [{"author_name": "先生", "comment": str(i)} for i in range(6)],
    }
    if state is not None:
        sub["workflow_state"] = state
    client.canvas.sub = sub  # type: ignore[attr-defined]
    got = client.get("/api/assignments/assignment:1/my-submission").json()
    assert got["graded"] is graded and got["score"] == 0
    assert [c["comment"] for c in got["comments"]] == [str(i) for i in range(6)]


def test_自分の提出を見られる_採点は公開されてから(client: TestClient, db: Session) -> None:
    uid = client.uid  # type: ignore[attr-defined]
    assert client.get("/api/assignments/assignment:1/my-submission").json()["available"] is False

    db.add(CanvasLink(user_id=uid, token_enc=encrypt_token("tok", KEY), canvas_user_id=9))
    db.flush()
    client.canvas.sub = {  # type: ignore[attr-defined]
        "submitted_at": "2026-09-29T03:23:40Z", "attempt": 2, "posted_at": None, "grade": None, "score": None,
        "attachments": [{"display_name": "31203－Ｎｏ．１.pdf", "size": 1234}],
        "submission_comments": [{"author_name": "先生", "comment": "よくできました", "created_at": "2026-09-29T05:00:00Z"}],
    }
    got = client.get("/api/assignments/assignment:1/my-submission").json()
    assert got["available"] is True and got["attempt"] == 2
    assert got["files"] == [{"name": "31203－Ｎｏ．１.pdf", "size": 1234}]
    assert got["grade"] is None
    assert got["comments"][0]["comment"] == "よくできました"

    client.canvas.sub = {**client.canvas.sub, "posted_at": "2026-09-30T00:00:00Z", "grade": "10", "score": 10.0}  # type: ignore[attr-defined]
    got = client.get("/api/assignments/assignment:1/my-submission").json()
    assert (got["grade"], got["score"]) == ("10", 10.0)


@pytest.mark.parametrize("exc", ["forbidden", "not_found"])
def test_受講していないコースなど自分の提出がない時は欄を出さない(client: TestClient, db: Session, exc: str) -> None:
    from app.canvas.client import CanvasForbidden, CanvasNotFound

    uid = client.uid  # type: ignore[attr-defined]
    db.add(CanvasLink(user_id=uid, token_enc=encrypt_token("tok", KEY), canvas_user_id=9))
    db.flush()
    client.canvas.sub_error = CanvasForbidden("401") if exc == "forbidden" else CanvasNotFound("404")  # type: ignore[attr-defined]
    res = client.get("/api/assignments/assignment:1/my-submission")
    assert res.status_code == 200 and res.json()["available"] is False
    assert db.get(CanvasLink, uid).status == "ok"


def test_採点などの通知をオフにできる(client: TestClient) -> None:
    assert client.get("/api/me").json()["notify_feedback"] is True
    assert client.patch("/api/me", json={"notify_feedback": False}).json()["notify_feedback"] is False


def test_詳細は1回に10件まで_新しい課題を先に(db: Session) -> None:
    """一度に何十件も詳細を取って DB の書き込みの錠を長く持たない。"""
    import asyncio

    from app.jobs.sync import collect_details

    db.add(Course(id=1, name="c", first_synced_at=NOW))
    db.flush()
    items = [item(n) for n in range(1, 16)]
    for it in items[:13]:  # 14・15 はまだ DB にない（新しい課題）
        db.add(Assignment(id=it.assignment_id, course_id=1, type="assignment", title="t", first_seen_at=NOW))
    db.flush()

    fetched: list[int] = []

    class C:
        async def fetch_assignment_detail(self, _c: int, n: int) -> dict:
            fetched.append(n)
            return {"description": "", "unlock_at": None, "submission_types": ["online_upload"]}

    asyncio.run(collect_details(db, C(), items))  # type: ignore[arg-type]
    assert not db.new and not db.dirty  # 集めている間は何も書かない
    assert len(fetched) == 10
    assert fetched[:2] == [14, 15]  # 新しい課題が先
