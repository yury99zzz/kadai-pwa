"""授業資料（spec「授業資料」）。Canvas は偽物、ダウンロードも差し替える。"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timezone
from urllib.parse import unquote

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import materials as materials_api
from app.api import submit as submit_api
from app.canvas.client import CanvasForbidden
from app.canvas.token_crypto import encrypt_token
from app.config import Settings
from app.db import get_db
from app.main import app
from app.models import CanvasLink, Course, Invite
from app.security import register_limiter

KEY = Fernet.generate_key().decode()
NOW = datetime(2026, 9, 29, 3, 0, tzinfo=timezone.utc)
PDF = "%PDF-1.7 資料".encode("utf-8")


class FakeCanvas:
    def __init__(self) -> None:
        self.files: list[dict] = []
        self.modules: list[dict] = []
        self.file: dict = {}
        self.forbidden = False
        self.tokens: list[str] = []

    def __call__(self, _base: str, token: str, priority: bool = False) -> "FakeClient":
        self.tokens.append(token)
        return FakeClient(self)


class FakeClient:
    def __init__(self, c: FakeCanvas) -> None:
        self.c = c

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_a: object) -> None:
        pass

    async def fetch_course_files(self, _cid: int) -> list[dict]:
        if self.c.forbidden:
            raise CanvasForbidden("403")
        return self.c.files

    async def fetch_course_modules(self, _cid: int) -> list[dict]:
        if self.c.forbidden:
            raise CanvasForbidden("403")
        return self.c.modules

    async def fetch_file(self, _fid: int) -> dict:
        if self.c.forbidden:
            raise CanvasForbidden("403")
        return self.c.file


@pytest.fixture
def canvas() -> FakeCanvas:
    return FakeCanvas()


@pytest.fixture
def client(db: Session, session_factory: object, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    settings = lambda: Settings(canvas_base_url="https://nu.instructure.com", canvas_token_key=KEY)  # noqa: E731
    monkeypatch.setattr(materials_api, "get_settings", settings)
    monkeypatch.setattr(submit_api, "get_settings", settings)
    streamed: list[str] = []

    async def fake_stream(url: str) -> AsyncIterator[bytes]:
        streamed.append(url)
        yield PDF

    monkeypatch.setattr(materials_api, "_stream", fake_stream)
    register_limiter.reset()
    materials_api.materials_limiter.reset()
    materials_api._list_cache.clear()
    db.add(Invite(code="ABC123", max_uses=10))
    db.add(Course(id=10, name="構造力学及び演習Ⅱ(3Q)", first_synced_at=NOW))
    db.flush()
    app.state.session_factory = session_factory
    app.state.canvas_client_factory = canvas
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        uid = c.post("/api/register", json={"invite_code": "ABC123", "display_name": "a"}).json()["id"]
        c.uid = uid  # type: ignore[attr-defined]
        c.streamed = streamed  # type: ignore[attr-defined]
        yield c
    app.dependency_overrides.clear()
    app.state.canvas_client_factory = None
    materials_api.materials_limiter.reset()
    materials_api._list_cache.clear()


def _link(db: Session, uid: int) -> None:
    db.add(CanvasLink(user_id=uid, token_enc=encrypt_token("1234~tokentoken", KEY), canvas_user_id=9))
    db.flush()


def test_連携していなければ資料は見られない(client: TestClient, canvas: FakeCanvas) -> None:
    got = client.get("/api/courses/10/materials").json()
    assert got["available"] is False and "連携" in got["reason"]
    assert canvas.tokens == []


def test_資料の一覧を新しい順に出し_ロック中は取り出せない印(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.files = [
        {"id": 1, "display_name": "公式集.pdf", "size": 100, "content-type": "application/pdf",
         "updated_at": "2026-09-01T00:00:00Z", "url": "https://x/1"},
        {"id": 2, "display_name": "第01回.pdf", "size": 200, "content-type": "application/pdf",
         "updated_at": "2026-09-20T00:00:00Z", "url": "https://x/2"},
        {"id": 3, "display_name": "未公開.docx", "size": 10, "updated_at": "2026-09-25T00:00:00Z",
         "locked_for_user": True},
    ]
    got = client.get("/api/courses/10/materials").json()
    assert got["available"] is True
    assert [(g["name"], [(f["name"], f["locked"]) for f in g["files"]]) for g in got["groups"]] == [
        ("ファイル", [("未公開.docx", True), ("第01回.pdf", False), ("公式集.pdf", False)])]
    assert canvas.tokens == ["1234~tokentoken"]


def test_先生が公開していないコースは理由を出す(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.forbidden = True
    got = client.get("/api/courses/10/materials").json()
    assert got["available"] is False and "公開していない" in got["reason"]


def test_資料を取り出すと日本語の名前のまま流れてくる(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.file = {"id": 2, "display_name": "第01回（学生配布）.pdf", "size": len(PDF),
                   "content-type": "application/pdf", "url": "https://files.example/2?verifier=abc"}
    res = client.get("/api/materials/2")
    assert res.status_code == 200
    assert res.content == PDF
    assert res.headers["content-type"] == "application/pdf"
    cd = res.headers["content-disposition"]
    assert unquote(cd.split("filename*=UTF-8''")[1]) == "第01回（学生配布）.pdf"
    # 期限付きの URL から取る（トークンは付けない）
    assert client.streamed == ["https://files.example/2?verifier=abc"]  # type: ignore[attr-defined]


def test_ロック中や大きすぎる資料は取り出せない(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.file = {"id": 3, "display_name": "x.pdf", "locked_for_user": True, "url": None}
    assert client.get("/api/materials/3").status_code == 403
    canvas.file = {"id": 4, "display_name": "big.pdf", "size": 60 * 1024 * 1024, "url": "https://x/4"}
    assert client.get("/api/materials/4").status_code == 413
    assert client.streamed == []  # type: ignore[attr-defined]


def test_見る権限がない資料は403(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.forbidden = True
    assert client.get("/api/materials/9").status_code == 403


def test_運用者はenvのトークンで資料を見られる(
    client: TestClient, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = lambda: Settings(  # noqa: E731
        canvas_base_url="https://nu.instructure.com", canvas_token="9999~envenv", canvas_token_key=KEY)
    monkeypatch.setattr(materials_api, "get_settings", settings)
    monkeypatch.setattr(submit_api, "get_settings", settings)
    canvas.files = [{"id": 1, "display_name": "a.pdf", "url": "https://x/1"}]
    assert client.get("/api/courses/10/materials").json()["available"] is True
    assert canvas.tokens == ["9999~envenv"]


def test_資料は1分に30回まで(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]
    codes = [client.get("/api/courses/10/materials").status_code for _ in range(31)]
    assert codes[:30] == [200] * 30 and codes[30] == 429


def test_モジュールにだけある配布資料も講義ごとに新しい順で出る(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    """授業の配布資料は「ファイル」の一覧に出ず、モジュールにだけ置かれている（構造力学で確認）。"""
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.files = [
        {"id": 1, "display_name": "公式集.pdf", "size": 100, "url": "https://x/1", "updated_at": "2026-09-01T00:00:00Z"},
        {"id": 2, "display_name": "提出の注意.pdf", "size": 50, "url": "https://x/2", "updated_at": "2026-09-02T00:00:00Z"},
    ]
    canvas.modules = [
        {"name": "第０１回講義（09/25）", "items": [
            {"type": "File", "content_id": 101, "title": "第０１回（学生配布）", "content_details": {"locked_for_user": False}},
            {"type": "File", "content_id": 1, "title": "公式集", "content_details": {}},
            {"type": "Quiz", "content_id": 5, "title": "テスト"},
        ]},
        {"name": "第０２回講義（09/29）", "items": [
            {"type": "File", "content_id": 102, "title": "第０２回（学生配布）", "content_details": {}},
            {"type": "File", "content_id": 103, "title": "第２－ｃ回解答", "content_details": {"locked_for_user": True}},
        ]},
    ]
    got = client.get("/api/courses/10/materials").json()
    assert [(g["name"], [(f["name"], f["locked"]) for f in g["files"]]) for g in got["groups"]] == [
        ("第０２回講義（09/29）", [("第０２回（学生配布）", False), ("第２－ｃ回解答", True)]),
        ("第０１回講義（09/25）", [("第０１回（学生配布）", False), ("公式集.pdf", False)]),
        ("その他のファイル", [("提出の注意.pdf", False)]),
    ]


def test_ファイルの一覧が非公開でもモジュールは出す(client: TestClient, db: Session, canvas: FakeCanvas) -> None:
    _link(db, client.uid)  # type: ignore[attr-defined]

    class PartlyForbidden(FakeClient):
        async def fetch_course_files(self, _cid: int) -> list[dict]:
            raise CanvasForbidden("403")

    canvas.modules = [{"name": "第０１回", "items": [{"type": "File", "content_id": 7, "title": "配布", "content_details": {}}]}]
    app.state.canvas_client_factory = lambda _b, _t, priority=False: PartlyForbidden(canvas)
    got = client.get("/api/courses/10/materials").json()
    assert got["available"] is True
    assert [g["name"] for g in got["groups"]] == ["第０１回"]


def _slides_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: object) -> None:
    settings = lambda: Settings(  # noqa: E731
        canvas_base_url="https://nu.instructure.com", canvas_token_key=KEY, materials_dir=str(tmp_path)
    )
    monkeypatch.setattr(materials_api, "get_settings", settings)
    monkeypatch.setattr(submit_api, "get_settings", settings)


def test_スライドをPDFにして返し_同じ版は作り直さない(
    client: TestClient, db: Session, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    _slides_settings(monkeypatch, tmp_path)
    _link(db, client.uid)  # type: ignore[attr-defined]
    made: list[str] = []

    async def fake_convert(src, dest) -> None:  # noqa: ANN001
        made.append(src.name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"%PDF-1.7 slides")

    monkeypatch.setattr(materials_api, "convert_to_pdf", fake_convert)
    canvas.file = {"id": 7, "display_name": "05 L8 Stars and Planet P3 & P4.pptx", "size": 10,
                   "modified_at": "2026-12-14T01:55:00Z", "url": "https://files.example/7?verifier=abc"}
    res = client.get("/api/materials/7/slides")
    assert res.status_code == 200 and res.content == b"%PDF-1.7 slides"
    assert res.headers["content-type"] == "application/pdf"
    assert "inline" in res.headers["content-disposition"]
    assert client.get("/api/materials/7/slides").status_code == 200
    assert made == ["slide-7.pptx"]  # 2回目は変換しない
    # 先生が差し替えたら（更新日時が変わる）作り直し、古い版は消える
    canvas.file["modified_at"] = "2026-12-15T01:55:00Z"
    assert client.get("/api/materials/7/slides").status_code == 200
    assert len(made) == 2
    assert len(list((tmp_path / "slides").glob("7-*.pdf"))) == 1  # type: ignore[operator]


def test_スライドはpptx以外とロック中と未連携は返さない(
    client: TestClient, db: Session, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    _slides_settings(monkeypatch, tmp_path)
    assert client.get("/api/materials/7/slides").status_code == 400  # 未連携
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.file = {"id": 7, "display_name": "第01回.pdf", "size": 10, "url": "https://x/7"}
    assert client.get("/api/materials/7/slides").status_code == 415
    canvas.file = {"id": 7, "display_name": "a.pptx", "size": 10, "locked_for_user": True, "url": "https://x/7"}
    assert client.get("/api/materials/7/slides").status_code == 403
    canvas.forbidden = True
    assert client.get("/api/materials/7/slides").status_code == 403


def test_変換に失敗したら502で_壊れた物は残さない(
    client: TestClient, db: Session, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    from app.slides import SlideConvertError

    _slides_settings(monkeypatch, tmp_path)
    _link(db, client.uid)  # type: ignore[attr-defined]

    async def broken(src, dest) -> None:  # noqa: ANN001
        raise SlideConvertError("スライドを変換できませんでした")

    monkeypatch.setattr(materials_api, "convert_to_pdf", broken)
    canvas.file = {"id": 7, "display_name": "a.pptx", "size": 10, "url": "https://x/7"}
    res = client.get("/api/materials/7/slides")
    assert res.status_code == 502 and "変換" in res.json()["detail"]
    assert not list((tmp_path / "slides").glob("*.pdf")) if (tmp_path / "slides").exists() else True  # type: ignore[operator]


def test_長い変換は202を返し_聞き直すと1回の変換で返る(
    client: TestClient, db: Session, canvas: FakeCanvas, monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    from pathlib import Path

    _slides_settings(monkeypatch, tmp_path)
    _link(db, client.uid)  # type: ignore[attr-defined]
    canvas.file = {"id": 7, "display_name": "a.pptx", "size": 10, "url": "https://x/7"}
    answers = iter([False, True])

    async def fake_ensure(dest: Path, make: object, wait: float | None = None) -> bool:
        ready = next(answers)
        if ready:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"%PDF-1.7 slides")
        return ready

    monkeypatch.setattr(materials_api, "ensure_slides", fake_ensure)
    first = client.get("/api/materials/7/slides")
    assert first.status_code == 202 and first.json() == {"status": "converting"}
    assert client.get("/api/materials/7/slides").content == b"%PDF-1.7 slides"
