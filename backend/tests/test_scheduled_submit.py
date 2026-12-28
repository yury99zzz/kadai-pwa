"""予約提出（spec「予約提出」）。Canvas も通知の送信も偽物に差し替える。本物には触らない。

現在時刻は引数で渡し、「公開の直前・直後」「失敗して再試行」「あきらめる」「再起動」「二重提出」「取り消し」を確認する。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import me as me_api
from app.api import scheduled_submit as sched_api
from app.api import submit as submit_api
from app.canvas.client import CanvasAuthError, CanvasError, CanvasForbidden
from app.canvas.token_crypto import encrypt_token
from app.config import Settings
from app.db import get_db
from app.jobs import scheduled_submit as job
from app.jobs.scheduled_submit import GIVE_UP_AFTER, run_scheduled_submit_job
from app.main import app
from conftest import existing_login
from app.models import (
    Assignment,
    CanvasLink,
    Course,
    Invite,
    ScheduledSubmission,
    UserAssignmentState,
)
from app.security import register_limiter

PDF = b"%PDF-1.7\n" + b"secret answer " * 50
KEY = Fernet.generate_key().decode()
TOKEN = "1234~" + "t" * 60
UNLOCK = datetime(2026, 10, 20, 2, 30, tzinfo=timezone.utc)  # 日本時間 11:30
SUBMIT_AT = UNLOCK + timedelta(seconds=5)
BEFORE = UNLOCK - timedelta(hours=3)


class FakeCanvas:
    """提出の呼び出しを数える偽の Canvas。submit_errors は呼ばれるたびに1つずつ使う。"""

    def __init__(self) -> None:
        self.uploads: list[str] = []
        self.submits: list[list[int]] = []
        self.submit_errors: list[Exception] = []
        self.my_submission: dict[str, Any] = {}
        self.priority: list[bool] = []

    def __call__(self, _base: str, _token: str, priority: bool = False) -> "FakeClient":
        self.priority.append(priority)
        return FakeClient(self)


class FakeClient:
    def __init__(self, c: FakeCanvas) -> None:
        self.c = c

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_a: object) -> None:
        pass

    async def upload_submission_file(self, _course: int, _aid: int, name: str, _data: bytes, _ct: str) -> int:
        self.c.uploads.append(name)
        return 100 + len(self.c.uploads)

    async def submit_files(self, _course: int, _aid: int, file_ids: list[int]) -> dict:
        if self.c.submit_errors:
            raise self.c.submit_errors.pop(0)
        self.c.submits.append(file_ids)
        return {}

    async def fetch_my_submission(self, _course: int, _aid: int) -> dict:
        return self.c.my_submission


@pytest.fixture
def canvas() -> FakeCanvas:
    return FakeCanvas()


@pytest.fixture
def pushes() -> list[tuple[int, str, str]]:
    return []


@pytest.fixture
def settings_(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    s = Settings(
        canvas_base_url="https://nu.instructure.com", canvas_token_key=KEY,
        scheduled_dir=str(tmp_path / "scheduled"),
    )
    for mod in (sched_api, submit_api, job, me_api):
        monkeypatch.setattr(mod, "get_settings", lambda s=s: s)
    monkeypatch.setattr(sched_api, "_now", lambda: BEFORE)  # 予約を作る時刻は、公開の3時間前
    return s


@pytest.fixture
def client(db: Session, session_factory: Any, settings_: Settings) -> Iterator[TestClient]:
    register_limiter.reset()
    sched_api.schedule_limiter.reset()
    db.add(Invite(code="ABC123", max_uses=10))
    db.add(Course(id=10, name="構造力学及び演習Ⅱ(3Q)", first_synced_at=BEFORE))
    db.flush()
    db.add(Assignment(id="assignment:20", course_id=10, type="assignment", title="第０８回授業内演習",
                      unlock_at=UNLOCK, first_seen_at=BEFORE))
    db.add(Assignment(id="assignment:21", course_id=10, type="assignment", title="公開済みの課題",
                      unlock_at=BEFORE - timedelta(days=1), first_seen_at=BEFORE))
    db.add(Assignment(id="quiz:22", course_id=10, type="quiz", title="確認テスト", unlock_at=UNLOCK,
                      first_seen_at=BEFORE))
    db.flush()
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        res = existing_login(c, "a")
        from app.models import UserCourse
        db.merge(UserCourse(user_id=res.json()["id"], course_id=10))
        db.flush()
        c.uid = res.json()["id"]  # type: ignore[attr-defined]
        yield c
    app.dependency_overrides.clear()
    register_limiter.reset()
    sched_api.schedule_limiter.reset()


def link(db: Session, uid: int, *, expires_at: datetime | None = None) -> CanvasLink:
    lk = CanvasLink(user_id=uid, token_enc=encrypt_token(TOKEN, KEY), canvas_user_id=5001, expires_at=expires_at)
    db.add(lk)
    db.flush()
    return lk


def files(*names: str, data: bytes = PDF) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("files", (n, data, "application/pdf")) for n in names]


def schedule(client: TestClient, aid: str = "assignment:20", *names: str):  # noqa: ANN201
    return client.post(f"/api/assignments/{aid}/schedule-submit", files=files(*(names or ("31203－第８回.pdf",))))


def rows(db: Session) -> list[ScheduledSubmission]:
    db.expire_all()
    return list(db.execute(select(ScheduledSubmission).order_by(ScheduledSubmission.id)).scalars())


def run_job(session_factory: Any, canvas: FakeCanvas, pushes: list, now: datetime) -> job.ScheduledResult | None:
    def sender(_sf: Any, user_id: int, title: str, body: str, _url: str) -> int:
        pushes.append((user_id, title, body))
        return 1

    return asyncio.run(run_scheduled_submit_job(session_factory, now, canvas, sender))


# ---------- 予約を作る・取り消す（API） ----------


def test_ロック中の課題を予約でき_PDFは暗号化されて置かれる(client: TestClient, db: Session, settings_: Settings) -> None:
    link(db, client.uid)  # type: ignore[attr-defined]
    res = schedule(client)
    assert res.status_code == 201
    body = res.json()
    assert body["status"] == "pending" and body["file_names"] == ["31203－第８回.pdf"]
    assert body["submit_at"].startswith("2026-10-20T02:30:05")  # 公開の5秒後（UTC）

    row = rows(db)[0]
    stored = Path(settings_.scheduled_dir) / str(row.id) / "0.bin"
    assert stored.exists() and b"secret answer" not in stored.read_bytes()  # 平文では置かない
    # 状態を見られる（中身は返さない）
    got = client.get("/api/assignments/assignment:20/schedule-submit").json()
    assert got["status"] == "pending" and "file" not in json.dumps(got).replace("file_names", "")


def test_もう公開されている課題やクイズは予約できない(client: TestClient, db: Session) -> None:
    link(db, client.uid)  # type: ignore[attr-defined]
    assert schedule(client, "assignment:21").status_code == 400
    assert schedule(client, "quiz:22").status_code == 400
    assert schedule(client, "assignment:999").status_code == 404
    assert rows(db) == []


def test_連携していない人は予約できない(client: TestClient, db: Session) -> None:
    res = schedule(client)
    assert res.status_code == 400 and "連携" in res.json()["detail"]


def test_トークンが公開より前に切れるなら予約できない(client: TestClient, db: Session) -> None:
    link(db, client.uid, expires_at=UNLOCK - timedelta(hours=1))  # type: ignore[attr-defined]
    res = schedule(client)
    assert res.status_code == 400 and "発行し直して" in res.json()["detail"]
    assert rows(db) == []


def test_PDFでないファイルは予約できない(client: TestClient, db: Session) -> None:
    link(db, client.uid)  # type: ignore[attr-defined]
    res = client.post("/api/assignments/assignment:20/schedule-submit",
                      files=files("a.pdf", data=b"<html>not a pdf</html>"))
    assert res.status_code == 400 and rows(db) == []


def test_同じ課題の二重予約は断り_取り消せば作り直せる(client: TestClient, db: Session, settings_: Settings) -> None:
    link(db, client.uid)  # type: ignore[attr-defined]
    assert schedule(client).status_code == 201
    assert schedule(client).status_code == 409
    sid = rows(db)[0].id

    res = client.delete("/api/assignments/assignment:20/schedule-submit")
    assert res.status_code == 200 and res.json()["status"] == "cancelled"
    assert not (Path(settings_.scheduled_dir) / str(sid)).exists()  # 取り消したらPDFをすぐ消す

    assert schedule(client).status_code == 201  # 終わった予約は置き換える
    assert len(rows(db)) == 1


def test_予約は同時に5件まで(client: TestClient, db: Session) -> None:
    link(db, client.uid)  # type: ignore[attr-defined]
    for i in range(30, 36):
        db.add(Assignment(id=f"assignment:{i}", course_id=10, type="assignment", title=f"課題{i}",
                          unlock_at=UNLOCK, first_seen_at=BEFORE))
    db.flush()
    codes = [schedule(client, f"assignment:{i}").status_code for i in range(30, 36)]
    assert codes == [201] * 5 + [400]


def test_他の人の予約は見えず_取り消せない(client: TestClient, db: Session) -> None:
    link(db, client.uid)  # type: ignore[attr-defined]
    schedule(client)
    other = TestClient(app)
    existing_login(other, "b")
    assert other.get("/api/assignments/assignment:20/schedule-submit").json() == {
        "status": "none", "submit_at": None, "attempts": 0, "last_error": None,
        "finished_at": None, "file_names": []}
    assert other.delete("/api/assignments/assignment:20/schedule-submit").json()["status"] == "none"
    assert rows(db)[0].status == "pending"  # 自分の予約はそのまま


def test_止め弁がfalseなら予約できない(client: TestClient, db: Session, settings_: Settings) -> None:
    link(db, client.uid)  # type: ignore[attr-defined]
    settings_.scheduled_submit_enabled = False
    assert schedule(client).status_code == 503


def test_アカウントを消すと予約のPDFも消える(client: TestClient, db: Session, settings_: Settings) -> None:
    link(db, client.uid)  # type: ignore[attr-defined]
    schedule(client)
    sid = rows(db)[0].id
    assert (Path(settings_.scheduled_dir) / str(sid)).exists()
    assert client.delete("/api/me").status_code == 204
    assert not (Path(settings_.scheduled_dir) / str(sid)).exists()
    assert rows(db) == []


# ---------- 自動提出（ジョブ） ----------


def make(client: TestClient, db: Session) -> int:
    link(db, client.uid)  # type: ignore[attr-defined]
    assert schedule(client).status_code == 201
    return rows(db)[0].id


def test_公開の前は何もせず_公開の5秒後に提出して通知する(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list, settings_: Settings
) -> None:
    sid = make(client, db)
    run_job(session_factory, canvas, pushes, UNLOCK)  # ちょうど公開の時刻。まだ5秒前
    run_job(session_factory, canvas, pushes, SUBMIT_AT - timedelta(seconds=1))
    assert canvas.submits == [] and pushes == []

    res = run_job(session_factory, canvas, pushes, SUBMIT_AT)
    assert res is not None and res.done == [sid]
    assert canvas.uploads == ["31203－第８回.pdf"] and len(canvas.submits) == 1
    assert canvas.priority == [True]  # 提出は優先して送る

    row = rows(db)[0]
    assert row.status == "done" and row.finished_at is not None and row.attempts == 1
    assert not (Path(settings_.scheduled_dir) / str(sid)).exists()  # 終わったらPDFを消す
    st = db.get(UserAssignmentState, {"user_id": client.uid, "assignment_id": "assignment:20"})  # type: ignore[attr-defined]
    assert st is not None and st.done_source == "canvas"
    assert [(t, "第０８回授業内演習" in b) for _, t, b in pushes] == [("自動で提出しました", True)]

    # もう一度回しても、二重に出さず、二重に通知しない
    run_job(session_factory, canvas, pushes, SUBMIT_AT + timedelta(minutes=1))
    assert len(canvas.submits) == 1 and len(pushes) == 1


def test_失敗したら30秒おきに再試行して_成功したら一度だけ通知する(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list
) -> None:
    sid = make(client, db)
    canvas.submit_errors = [CanvasForbidden("403 ロック中"), CanvasError("500")]

    res = run_job(session_factory, canvas, pushes, SUBMIT_AT)
    assert res is not None and res.retry == [sid] and rows(db)[0].status == "pending"
    run_job(session_factory, canvas, pushes, SUBMIT_AT + timedelta(seconds=29))  # まだ30秒たっていない
    assert canvas.submits == [] and len(canvas.uploads) == 1

    run_job(session_factory, canvas, pushes, SUBMIT_AT + timedelta(seconds=30))  # 2回目も失敗
    assert canvas.submits == [] and rows(db)[0].attempts == 2
    run_job(session_factory, canvas, pushes, SUBMIT_AT + timedelta(seconds=60))  # 3回目で成功
    assert len(canvas.submits) == 1 and rows(db)[0].status == "done"
    assert len(pushes) == 1  # 失敗の途中では通知しない


def test_再試行の前に提出済みなら再提出しない(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list
) -> None:
    """前の試みが実は成功していた（応答が返る前に切れた）時に、二重に出さない。"""
    sid = make(client, db)
    canvas.submit_errors = [CanvasError("通信に失敗した")]
    run_job(session_factory, canvas, pushes, SUBMIT_AT)
    assert rows(db)[0].status == "pending"
    created = rows(db)[0].created_at
    canvas.my_submission = {"submitted_at": (created + timedelta(seconds=1)).isoformat()}

    res = run_job(session_factory, canvas, pushes, SUBMIT_AT + timedelta(seconds=30))
    assert res is not None and res.done == [sid]
    assert canvas.submits == []  # 2回目は出していない
    assert rows(db)[0].status == "done"


def test_公開から30分たっても出せなければ失敗にして一度だけ知らせる(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list, settings_: Settings
) -> None:
    sid = make(client, db)
    canvas.submit_errors = [CanvasError("500")] * 100
    last = SUBMIT_AT + GIVE_UP_AFTER
    run_job(session_factory, canvas, pushes, SUBMIT_AT)
    run_job(session_factory, canvas, pushes, last - timedelta(seconds=1))  # 期限の内：再試行
    assert rows(db)[0].status == "pending" and pushes == []
    # 直前の試み（last − 1秒）の30秒後。30分を過ぎているので、再試行せずに失敗にする
    res = run_job(session_factory, canvas, pushes, last + timedelta(seconds=30))
    assert res is not None and res.failed == [sid]
    row = rows(db)[0]
    assert row.status == "failed" and row.last_error
    assert not (Path(settings_.scheduled_dir) / str(sid)).exists()
    assert [t for _, t, _ in pushes] == ["自動提出できませんでした"]
    run_job(session_factory, canvas, pushes, last + timedelta(minutes=5))
    assert len(pushes) == 1  # 通知は一度だけ


def test_トークンが無効なら連携を切れた扱いにして失敗にする(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list
) -> None:
    make(client, db)
    canvas.submit_errors = [CanvasAuthError("401")]
    res = run_job(session_factory, canvas, pushes, SUBMIT_AT)
    assert res is not None and len(res.failed) == 1
    assert rows(db)[0].status == "failed"
    db.expire_all()
    assert db.get(CanvasLink, client.uid).status == "invalid"  # type: ignore[attr-defined]
    assert "連携し直して" in pushes[0][2]


def test_先生が公開時刻を後ろにずらしたら待ち直す(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list
) -> None:
    sid = make(client, db)
    later = UNLOCK + timedelta(hours=2)
    db.get(Assignment, "assignment:20").unlock_at = later
    db.flush()
    run_job(session_factory, canvas, pushes, SUBMIT_AT)
    row = rows(db)[0]
    assert row.status == "pending" and row.submit_at == later + timedelta(seconds=5) and row.attempts == 0
    assert canvas.submits == []
    run_job(session_factory, canvas, pushes, later + timedelta(seconds=5))
    assert rows(db)[0].id == sid and rows(db)[0].status == "done"


def test_同じ予約を二重に処理しない(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list
) -> None:
    make(client, db)

    async def twice() -> None:
        sender = lambda *_a: 1  # noqa: E731
        await asyncio.gather(
            run_scheduled_submit_job(session_factory, SUBMIT_AT, canvas, sender),
            run_scheduled_submit_job(session_factory, SUBMIT_AT, canvas, sender),
        )

    asyncio.run(twice())
    assert len(canvas.submits) == 1


def test_処理中に落ちても貸し出しの期限が切れたら引き継ぎ_出ていれば再提出しない(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list
) -> None:
    sid = make(client, db)
    row = rows(db)[0]
    # 提出中のまま落ちた状態（貸し出しの期限は5分後）
    row.status, row.attempts, row.next_try_at = "submitting", 1, SUBMIT_AT + timedelta(minutes=5)
    db.flush()
    run_job(session_factory, canvas, pushes, SUBMIT_AT + timedelta(minutes=4))
    assert canvas.submits == [] and rows(db)[0].status == "submitting"  # 期限の内は触らない

    canvas.my_submission = {"submitted_at": (row.created_at + timedelta(minutes=1)).isoformat()}
    res = run_job(session_factory, canvas, pushes, SUBMIT_AT + timedelta(minutes=5, seconds=1))
    assert res is not None and res.done == [sid]
    assert canvas.submits == [] and rows(db)[0].status == "done"


def test_取り消した予約は提出されない(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list
) -> None:
    make(client, db)
    client.delete("/api/assignments/assignment:20/schedule-submit")
    run_job(session_factory, canvas, pushes, SUBMIT_AT)
    assert canvas.submits == [] and pushes == []


def test_提出中は取り消せない(client: TestClient, db: Session) -> None:
    make(client, db)
    row = rows(db)[0]
    row.status = "submitting"
    db.flush()
    res = client.delete("/api/assignments/assignment:20/schedule-submit")
    assert res.status_code == 409 and rows(db)[0].status == "submitting"


def test_止め弁がfalseならジョブは何もしない(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list, settings_: Settings
) -> None:
    make(client, db)
    settings_.scheduled_submit_enabled = False
    assert run_job(session_factory, canvas, pushes, SUBMIT_AT) is None
    assert canvas.submits == [] and rows(db)[0].status == "pending"  # 予約はそのまま残る


def test_終わってから7日たった予約の表示は消える(
    client: TestClient, db: Session, session_factory: Any, canvas: FakeCanvas, pushes: list
) -> None:
    make(client, db)
    run_job(session_factory, canvas, pushes, SUBMIT_AT)
    assert rows(db)[0].status == "done"
    run_job(session_factory, canvas, pushes, SUBMIT_AT + timedelta(days=6))
    assert len(rows(db)) == 1
    run_job(session_factory, canvas, pushes, SUBMIT_AT + timedelta(days=8))
    assert rows(db) == []
