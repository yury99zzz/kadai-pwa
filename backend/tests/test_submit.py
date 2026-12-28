"""アプリからの提出（spec「提出用PDFの作成」）。

Canvas は httpx のモックか偽のクライアントに差し替える。本物には触らない。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from datetime import datetime, timezone


import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import submit as submit_api
from app.canvas.client import CanvasAuthError, CanvasClient, CanvasError, CanvasForbidden
from app.canvas.token_crypto import encrypt_token
from app.config import Settings
from app.db import get_db
from app.locks import PriorityLock
from app.main import app
from conftest import existing_login
from app.models import Assignment, CanvasLink, Course, Invite, UserAssignmentState
from app.security import register_limiter

PDF = b"%PDF-1.7\n" + b"x" * 1000
NOW = datetime.now(timezone.utc)
KEY = Fernet.generate_key().decode()
TOKEN = "1234~" + "t" * 60


# --- Canvas クライアントのアップロード手順 ---


def _run_upload(storage_response: httpx.Response, confirm_json: dict | None = None) -> tuple[int, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        url = str(req.url)
        if url.endswith("/submissions/self/files"):
            return httpx.Response(200, json={
                "upload_url": "https://inst-fs.example/upload?token=abc",
                "upload_params": {"filename": "a.pdf", "content_type": "application/pdf"},
            })
        if url.startswith("https://inst-fs.example/upload"):
            return storage_response
        if url.startswith("https://nu.instructure.com/api/v1/files/99/confirm"):
            return httpx.Response(200, json=confirm_json or {"id": 99})
        return httpx.Response(404)

    async def run() -> int:
        async with CanvasClient(
            "https://nu.instructure.com", TOKEN,
            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)), priority=True,
        ) as c:
            return await c.upload_submission_file(10, 20, "31356－Ｎｏ．３.pdf", PDF, "application/pdf")

    return asyncio.run(run()), seen


def test_保存用サーバーがファイルIDを返す形() -> None:
    fid, seen = _run_upload(httpx.Response(201, json={"id": 77}))
    assert fid == 77
    storage = [r for r in seen if r.url.host == "inst-fs.example"][0]
    # 保存用サーバーにはトークンを送らない
    assert "authorization" not in {k.lower() for k in storage.headers}
    assert "31356".encode() in storage.content and PDF in storage.content


def test_保存用サーバーが確認用URLへ転送する形() -> None:
    fid, seen = _run_upload(
        httpx.Response(302, headers={"Location": "https://nu.instructure.com/api/v1/files/99/confirm"})
    )
    assert fid == 99
    confirm = seen[-1]
    assert confirm.headers["Authorization"] == f"Bearer {TOKEN}"


def test_保存用サーバーが確認用URLを返す形() -> None:
    fid, _ = _run_upload(
        httpx.Response(201, json={"location": "https://nu.instructure.com/api/v1/files/99/confirm"}),
        confirm_json={"id": 99},
    )
    assert fid == 99


def test_提出はファイルIDをまとめて送る() -> None:
    sent: list[httpx.Request] = []

    async def handler(req: httpx.Request) -> httpx.Response:
        await req.aread()
        sent.append(req)
        return httpx.Response(201, json={"id": 1, "workflow_state": "submitted"})

    async def run() -> None:
        async with CanvasClient(
            "https://nu.instructure.com", TOKEN,
            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        ) as c:
            await c.submit_files(10, 20, [5, 6])

    asyncio.run(run())
    body = sent[0].content.decode()
    assert str(sent[0].url).endswith("/api/v1/courses/10/assignments/20/submissions")
    assert "submission%5Bsubmission_type%5D=online_upload" in body
    assert body.count("submission%5Bfile_ids%5D%5B%5D=") == 2


# --- 提出を優先する錠 ---


def test_提出は1分ごとの取得より先に通る() -> None:
    order: list[str] = []

    async def run() -> None:
        lock = PriorityLock()

        async def job(name: str, priority: bool, hold: float) -> None:
            async with lock.hold(priority=priority):
                order.append(name)
                await asyncio.sleep(hold)

        first = asyncio.create_task(job("取得1", False, 0.05))  # 送信中の1本
        await asyncio.sleep(0.01)
        rest = [asyncio.create_task(job(f"取得{i}", False, 0.01)) for i in (2, 3, 4)]
        await asyncio.sleep(0.01)
        submit = asyncio.create_task(job("提出", True, 0.01))
        await asyncio.gather(first, *rest, submit)

    asyncio.run(run())
    # 送信中の1本が終わったら、先に並んでいた取得より提出が先に通る
    assert order[:2] == ["取得1", "提出"]
    assert sorted(order[2:]) == ["取得2", "取得3", "取得4"]


# --- API ---


class FakeCanvas:
    def __init__(self) -> None:
        self.uploads: list[tuple[int, int, str, int]] = []
        self.submits: list[tuple[int, int, list[int]]] = []
        self.error: Exception | None = None
        self.priority: list[bool] = []
        self.tokens: list[str] = []

    def __call__(self, _base: str, token: str, priority: bool = False) -> FakeClient:
        self.priority.append(priority)
        self.tokens.append(token)
        return FakeClient(self)


class FakeClient:
    def __init__(self, c: FakeCanvas) -> None:
        self.c = c

    async def __aenter__(self) -> FakeClient:
        return self

    async def __aexit__(self, *_a: object) -> None:
        pass

    async def upload_submission_file(self, course_id: int, aid: int, name: str, data: bytes, _ct: str) -> int:
        if self.c.error:
            raise self.c.error
        self.c.uploads.append((course_id, aid, name, len(data)))
        return 100 + len(self.c.uploads)

    async def submit_files(self, course_id: int, aid: int, file_ids: list[int]) -> dict:
        self.c.submits.append((course_id, aid, file_ids))
        return {"workflow_state": "submitted"}


@pytest.fixture
def canvas() -> FakeCanvas:
    return FakeCanvas()


@pytest.fixture
def client(db: Session, session_factory: object, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(submit_api, "get_settings", lambda: Settings(
        canvas_base_url="https://nu.instructure.com", canvas_token_key=KEY))
    register_limiter.reset()
    submit_api.submit_limiter.reset()
    db.add(Invite(code="ABC123", max_uses=10))
    db.add(Course(id=10, name="構造力学及び演習Ⅱ(3Q)", first_synced_at=NOW))
    db.flush()
    db.add(Assignment(id="assignment:20", course_id=10, type="assignment", title="第０２回授業内演習", first_seen_at=NOW))
    db.add(Assignment(id="quiz:21", course_id=10, type="quiz", title="確認テスト", first_seen_at=NOW))
    db.flush()
    app.state.session_factory = session_factory
    app.state.canvas_client_factory = canvas
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        res = existing_login(c, "a")
        from app.models import UserCourse
        db.merge(UserCourse(user_id=res.json()["id"], course_id=10))
        db.flush()
        c.uid = res.json()["id"]  # type: ignore[attr-defined]
        yield c
    app.dependency_overrides.clear()
    app.state.canvas_client_factory = None
    register_limiter.reset()
    submit_api.submit_limiter.reset()


def _link(db: Session, uid: int) -> None:
    db.add(CanvasLink(user_id=uid, token_enc=encrypt_token(TOKEN, KEY), canvas_user_id=5001))
    db.flush()


def _files(*names: str, data: bytes = PDF) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("files", (n, data, "application/pdf")) for n in names]


def test_提出するとCanvasに送って提出済みになる(
    client: TestClient, db: Session, canvas: FakeCanvas, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    _link(db, client.uid)  # type: ignore[attr-defined]
    names = ["31356－第２回－Ｎｏ．１.pdf", "31356－第２回－Ｎｏ．２.pdf"]
    res = client.post("/api/assignments/assignment:20/submit", files=_files(*names))
    assert res.status_code == 200, res.text
    assert res.json()["submitted_files"] == 2
    assert [u[2] for u in canvas.uploads] == names
    assert canvas.submits == [(10, 20, [101, 102])]
    assert canvas.priority == [True]  # 1分ごとの取得より優先
    st = db.get(UserAssignmentState, {"user_id": client.uid, "assignment_id": "assignment:20"})  # type: ignore[attr-defined]
    assert st.done_source == "canvas" and st.done_at is not None
    # ファイル名（学生番号入り）や中身をログに出さない
    for r in caplog.records:
        assert "31356" not in r.getMessage() and "%PDF" not in r.getMessage()


def test_連携していなければ提出できない(client: TestClient, canvas: FakeCanvas) -> None:
    res = client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf"))
    assert res.status_code == 400 and "連携" in res.json()["detail"]
    assert canvas.uploads == []


def test_PDF以外は受け付けない(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    res = client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf", data=b"\xff\xd8JPEG"))
    assert res.status_code == 400
    res = client.post("/api/assignments/assignment:20/submit", files=_files("a.jpg"))
    assert res.status_code == 400
    assert canvas.uploads == []


def test_ファイル名のフォルダ部分は落とす(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    res = client.post("/api/assignments/assignment:20/submit", files=_files("../../etc/x.pdf"))
    assert res.status_code == 200
    assert canvas.uploads[0][2] == "x.pdf"


def test_多すぎ大きすぎは受け付けない(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    res = client.post("/api/assignments/assignment:20/submit", files=_files(*[f"{i}.pdf" for i in range(21)]))
    assert res.status_code == 400
    big = PDF + b"x" * (20 * 1024 * 1024)
    res = client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf", data=big))
    assert res.status_code == 413
    assert canvas.uploads == []


def test_クイズや存在しない課題には提出できない(client: TestClient, db: Session) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    assert client.post("/api/assignments/quiz:21/submit", files=_files("a.pdf")).status_code == 400
    assert client.post("/api/assignments/assignment:999/submit", files=_files("a.pdf")).status_code == 404


def test_401なら連携を切れた扱いにする(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.error = CanvasAuthError("401")
    res = client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf"))
    assert res.status_code == 400 and "連携が切れています" in res.json()["detail"]
    assert db.get(CanvasLink, client.uid).status == "invalid"  # type: ignore[attr-defined]


def test_権限がない401では連携を切らない(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    """締切後のロックなどで Canvas が「user not authorized」の 401 を返しても、トークンは有効。"""
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.error = CanvasForbidden("401（権限がない）")
    res = client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf"))
    assert res.status_code == 502 and "締切後" in res.json()["detail"]
    assert db.get(CanvasLink, client.uid).status == "ok"  # type: ignore[attr-defined]


def test_Canvasが受け付けなければ502で提出済みにしない(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.error = CanvasError("400 締切後")
    res = client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf"))
    assert res.status_code == 502
    assert db.get(UserAssignmentState, {"user_id": client.uid, "assignment_id": "assignment:20"}) is None  # type: ignore[attr-defined]


def test_提出は1分に10回まで(client: TestClient, db: Session) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    codes = [client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf")).status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_未登録では提出できない(client: TestClient) -> None:
    client.cookies.clear()
    assert client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf")).status_code == 401


# --- 運用者は .env のトークンで提出できる（連携しなくてよい） ---


def _admin_settings(monkeypatch: pytest.MonkeyPatch, token: str = "9999~envtokenenvtoken") -> None:
    settings = lambda: Settings(  # noqa: E731
        canvas_base_url="https://nu.instructure.com", canvas_token=token, canvas_token_key=KEY)
    monkeypatch.setattr(submit_api, "get_settings", settings)
    from app.api import canvas_link

    monkeypatch.setattr(canvas_link, "get_settings", settings)


def test_運用者は連携しなくてもenvのトークンで提出できる(
    client: TestClient, db: Session, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch
) -> None:
    _admin_settings(monkeypatch)  # client の最初の登録者が運用者
    assert client.get("/api/me/canvas").json()["admin_token"] is True
    res = client.post("/api/assignments/assignment:20/submit", files=_files("31203－Ｎｏ．１.pdf"))
    assert res.status_code == 200, res.text
    assert canvas.tokens == ["9999~envtokenenvtoken"]
    assert db.get(CanvasLink, client.uid) is None  # type: ignore[attr-defined]


def test_連携していれば運用者でも連携のトークンを使う(
    client: TestClient, db: Session, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch
) -> None:
    _admin_settings(monkeypatch)
    _link(db, client.uid)  # type: ignore[attr-defined]
    assert client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf")).status_code == 200
    assert canvas.tokens == [TOKEN]


def test_メンバーはenvのトークンを使えない(
    client: TestClient, db: Session, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch
) -> None:
    _admin_settings(monkeypatch)
    client.cookies.clear()
    existing_login(client, "友人")
    assert client.get("/api/me/canvas").json()["admin_token"] is False
    res = client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf"))
    assert res.status_code == 400 and "連携" in res.json()["detail"]
    assert canvas.tokens == []


def test_運用者のトークンが無効ならenvでは提出しない(
    client: TestClient, db: Session, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.jobs import state

    _admin_settings(monkeypatch)
    state.mark_token_invalid(db, True)
    db.flush()
    assert client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf")).status_code == 400
    assert canvas.tokens == []


def test_envのトークンで401なら差し替えを案内する(
    client: TestClient, db: Session, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch
) -> None:
    _admin_settings(monkeypatch)
    canvas.error = CanvasAuthError("401")
    res = client.post("/api/assignments/assignment:20/submit", files=_files("a.pdf"))
    assert res.status_code == 400 and ".env" in res.json()["detail"]
