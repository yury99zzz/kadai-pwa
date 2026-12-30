"""授業資料のバックアップ（先生がロックしても後から見られるよう、ロック前にコピーする）。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import materials as materials_api
from app.api import submit as submit_api
from app.canvas.client import CanvasError, CanvasForbidden
from app.config import Settings
from app.db import get_db
from app.jobs import material_backup as job
from app.jobs.material_backup import run_material_backup_job
from app.main import app
from conftest import existing_login
from app.models import (
    CanvasLink,
    CanvasLinkCourse,
    Course,
    Invite,
    MaterialBackup,
    User,
    UserCourse,
)
from app.security import register_limiter

NOW = datetime(2026, 11, 24, 9, 0, tzinfo=timezone.utc)
KEY = "x" * 10  # 下で本物の Fernet 鍵に差し替える


class FakeCanvas:
    """トークンごとに、見られるコースとファイルを変えられる Canvas。"""

    def __init__(self) -> None:
        self.files: dict[int, list[dict[str, Any]]] = {}
        self.infos: dict[int, dict[str, Any]] = {}
        self.allowed: dict[str, set[int]] = {}  # トークン→見られるコース（なければ全部）
        self.tokens_used: list[str] = []

    def __call__(self, _base: str, token: str) -> "FakeClient":
        return FakeClient(self, token)


class FakeClient:
    def __init__(self, c: FakeCanvas, token: str) -> None:
        self.c, self.token = c, token

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_a: object) -> None:
        pass

    def _check(self, cid: int) -> None:
        self.c.tokens_used.append(self.token)
        allowed = self.c.allowed.get(self.token)
        if allowed is not None and cid not in allowed:
            raise CanvasForbidden("403")

    async def fetch_course_files(self, cid: int) -> list[dict[str, Any]]:
        self._check(cid)
        return self.c.files.get(cid, [])

    async def fetch_course_modules(self, cid: int) -> list[dict[str, Any]]:
        self._check(cid)
        return []

    async def fetch_file(self, fid: int) -> dict[str, Any]:
        if fid not in self.c.infos:
            raise CanvasForbidden("403")
        return self.c.infos[fid]


@pytest.fixture
def env(
    db: Session, session_factory: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[dict[str, Any]]:
    from cryptography.fernet import Fernet

    key = Fernet.generate_key().decode()
    settings = Settings(
        canvas_base_url="https://nu.instructure.com",
        canvas_token="1~admin",
        canvas_token_key=key,
        materials_dir=str(tmp_path / "materials"),
    )
    monkeypatch.setattr(job, "get_settings", lambda: settings)
    monkeypatch.setattr(materials_api, "get_settings", lambda: settings)
    job._failures.clear()
    db.add(Course(id=10, name="構造力学", first_synced_at=NOW))
    db.add(Course(id=20, name="非公開", first_synced_at=NOW, is_hidden=True))
    db.flush()
    canvas = FakeCanvas()
    blobs: dict[str, bytes] = {}
    fail: set[str] = set()
    downloads: list[str] = []

    async def downloader(url: str) -> AsyncIterator[bytes]:
        downloads.append(url)
        if url in fail:
            raise CanvasError("ダウンロードに失敗: 500")
        yield blobs[url]

    def run(now: datetime = NOW) -> job.BackupResult | None:
        return asyncio.run(run_material_backup_job(session_factory, now, canvas, downloader))

    def add_file(
        cid: int, fid: int, name: str, data: bytes, updated: str = "2026-11-01T00:00:00Z",
        locked: bool = False, ctype: str = "application/pdf",
    ) -> None:
        entry: dict[str, Any] = {"id": fid, "display_name": name, "size": len(data), "updated_at": updated}
        if locked:
            entry["locked_for_user"] = True
        else:
            entry["url"] = f"https://files.example/{fid}"
        canvas.files.setdefault(cid, [])
        canvas.files[cid] = [f for f in canvas.files[cid] if f["id"] != fid] + [entry]
        if not locked:
            canvas.infos[fid] = {
                "id": fid, "display_name": name, "size": len(data), "url": f"https://files.example/{fid}",
                "content-type": ctype,
            }
            blobs[f"https://files.example/{fid}"] = data

    yield {"settings": settings, "canvas": canvas, "run": run, "add": add_file, "db": db,
           "downloads": downloads, "fail": fail, "key": key}
    job._failures.clear()


def rows(env: dict[str, Any]) -> list[MaterialBackup]:
    env["db"].expire_all()
    return list(env["db"].execute(select(MaterialBackup).order_by(MaterialBackup.id)).scalars())


def stored(env: dict[str, Any], r: MaterialBackup) -> Path:
    return Path(env["settings"].materials_dir) / "backup" / str(r.course_id) / r.stored_name


def test_ロックされていない資料はPDF以外も保存する(env: dict[str, Any]) -> None:
    env["add"](10, 1, "第01回.pdf", b"%PDF-1.4 a")
    env["add"](10, 2, "データ.xlsx", b"PK\x03\x04 xlsx", ctype="application/vnd.ms-excel")
    res = env["run"]()
    assert res is not None and sorted(res.saved) == [1, 2]
    got = {r.canvas_file_id: r for r in rows(env)}
    assert stored(env, got[1]).read_bytes() == b"%PDF-1.4 a"
    assert stored(env, got[2]).read_bytes() == b"PK\x03\x04 xlsx"
    assert got[2].name == "データ.xlsx" and got[1].course_id == 10


def test_ロック中は取らず_解除されたら取る(env: dict[str, Any]) -> None:
    env["add"](10, 1, "第02回.pdf", b"%PDF x", locked=True)
    res = env["run"]()
    assert res is not None and res.saved == [] and rows(env) == []
    env["add"](10, 1, "第02回.pdf", b"%PDF x")
    res = env["run"](NOW + timedelta(minutes=30))
    assert res is not None and res.saved == [1]


def test_同じ版は二度取らず_更新されたら足して古い版も残す(env: dict[str, Any]) -> None:
    env["add"](10, 1, "第01回.pdf", b"%PDF v1")
    env["run"]()
    env["run"](NOW + timedelta(minutes=30))
    assert len(env["downloads"]) == 1
    env["add"](10, 1, "第01回.pdf", b"%PDF version2", updated="2026-11-20T00:00:00Z")
    env["run"](NOW + timedelta(minutes=60))
    rs = rows(env)
    assert len(rs) == 2 and all(stored(env, r).exists() for r in rs)
    assert {stored(env, r).read_bytes() for r in rs} == {b"%PDF v1", b"%PDF version2"}


def test_非表示のコースは取らない(env: dict[str, Any]) -> None:
    env["add"](20, 5, "x.pdf", b"%PDF")
    res = env["run"]()
    assert res is not None and res.saved == [] and rows(env) == []


def test_運用者が見られないコースは連携メンバーのトークンで取る(env: dict[str, Any]) -> None:
    from app.canvas.token_crypto import encrypt_token as enc

    user = User(display_name="m", is_admin=False)
    env["db"].add(user)
    env["db"].flush()
    env["db"].add(
        CanvasLink(user_id=user.id, token_enc=enc("1~member", env["settings"].canvas_token_key),
                   canvas_user_id=777, status="ok")
    )
    env["db"].flush()
    env["db"].add(CanvasLinkCourse(user_id=user.id, course_id=10))
    env["db"].flush()
    env["canvas"].allowed = {"1~admin": set(), "1~member": {10}}
    env["add"](10, 1, "第01回.pdf", b"%PDF m")
    res = env["run"]()
    assert res is not None and res.saved == [1]
    assert env["canvas"].tokens_used[0] == "1~admin" and env["canvas"].tokens_used[-1] == "1~member"


def test_失敗は間隔を延ばして再試行する(env: dict[str, Any]) -> None:
    env["add"](10, 1, "第01回.pdf", b"%PDF")
    env["fail"].add("https://files.example/1")
    res = env["run"]()
    assert res is not None and res.failed == [1] and rows(env) == []
    env["run"](NOW + timedelta(minutes=4))
    assert len(env["downloads"]) == 1  # 5分たつまで試さない
    env["fail"].clear()
    res = env["run"](NOW + timedelta(minutes=6))
    assert res is not None and res.saved == [1]


def test_合計の上限に達したら止める(env: dict[str, Any]) -> None:
    env["settings"].material_backup_max_mb = 0
    env["add"](10, 1, "a.pdf", b"%PDF")
    res = env["run"]()
    assert res is not None and res.stopped_full and rows(env) == []


def test_止め弁が切られていたら何もしない(env: dict[str, Any]) -> None:
    env["settings"].material_backup_enabled = False
    env["add"](10, 1, "a.pdf", b"%PDF")
    assert env["run"]() is None and rows(env) == []


# ---------- API ----------


@pytest.fixture
def client(
    db: Session, session_factory: Any, env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    no_token = env["settings"].model_copy(update={"canvas_token": "", "canvas_token_key": ""})
    monkeypatch.setattr(materials_api, "get_settings", lambda: no_token)
    monkeypatch.setattr(submit_api, "get_settings", lambda: no_token)
    # バックアップの保存先は元の設定のまま
    register_limiter.reset()
    materials_api.materials_limiter.reset()
    materials_api._list_cache.clear()
    db.add(Invite(code="ABC123", max_uses=10))
    db.flush()
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        c.uid = existing_login(c, "a").json()["id"]  # type: ignore[attr-defined]
        # 受講コースは自動で入るので、「コースがない」状態から始める
        db.execute(UserCourse.__table__.delete())
        db.flush()
        yield c
    app.dependency_overrides.clear()
    materials_api.materials_limiter.reset()
    materials_api._list_cache.clear()


def test_コースを選んでいる人だけ一覧と取り出しができる(
    client: TestClient, db: Session, env: dict[str, Any]
) -> None:
    env["add"](10, 1, "第01回.pdf", b"%PDF-1.4 hello")
    env["run"]()
    bid = rows(env)[0].id
    assert client.get("/api/courses/10/materials").json()["backups"] == []
    assert client.get(f"/api/backups/{bid}").status_code == 404
    db.merge(UserCourse(user_id=client.uid, course_id=10))  # type: ignore[attr-defined]
    db.flush()
    got = client.get("/api/courses/10/materials").json()["backups"]
    assert [(b["id"], b["name"], b["size"]) for b in got] == [(bid, "第01回.pdf", 14)]
    res = client.get(f"/api/backups/{bid}")
    assert res.status_code == 200 and res.content == b"%PDF-1.4 hello"
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"].startswith("inline;")
    assert res.headers["x-content-type-options"] == "nosniff"


def test_コースごとに一番新しいPDFだけを返し_選んでいないコースは出さない(
    client: TestClient, db: Session, env: dict[str, Any]
) -> None:
    env["add"](10, 1, "第01回.pdf", b"%PDF-1")
    env["run"](NOW)
    env["add"](10, 2, "第02回.pdf", b"%PDF-2")
    env["add"](10, 3, "予定表.xlsx", b"xlsx", ctype="application/vnd.ms-excel")
    env["run"](NOW + timedelta(days=1))
    assert client.get("/api/materials/latest").json() == []
    db.merge(UserCourse(user_id=client.uid, course_id=10))  # type: ignore[attr-defined]
    db.flush()
    got = client.get("/api/materials/latest").json()
    assert [(x["course_id"], x["name"]) for x in got] == [(10, "第02回.pdf")]
    env["add"](10, 4, "第03回.pptx", b"pptx", ctype="application/vnd.ms-powerpoint")
    env["run"](NOW + timedelta(days=2))
    # 付けない時は今まで通り PDF だけ（配布中の iOS 版のため）
    assert [x["name"] for x in client.get("/api/materials/latest").json()] == ["第02回.pdf"]
    assert [x["name"] for x in client.get("/api/materials/latest?slides=1").json()] == ["第03回.pptx"]


def test_PDF以外は保存だけで_表示させない(client: TestClient, db: Session, env: dict[str, Any]) -> None:
    env["add"](10, 2, "page.html", b"<script>alert(1)</script>", ctype="text/html")
    env["run"]()
    db.merge(UserCourse(user_id=client.uid, course_id=10))  # type: ignore[attr-defined]
    db.flush()
    res = client.get(f"/api/backups/{rows(env)[0].id}")
    assert res.headers["content-type"] == "application/octet-stream"
    assert res.headers["content-disposition"].startswith("attachment;")


def test_保存名が想定外ならファイルを返さない(client: TestClient, db: Session, env: dict[str, Any]) -> None:
    env["add"](10, 1, "a.pdf", b"%PDF")
    env["run"]()
    r = rows(env)[0]
    r.stored_name = "../../etc/passwd"
    db.merge(UserCourse(user_id=client.uid, course_id=10))  # type: ignore[attr-defined]
    db.flush()
    assert client.get(f"/api/backups/{r.id}").status_code == 404


def test_資料の一覧は2分ためて_バックアップ済みなら_backup_idが付く(
    client: TestClient, db: Session, env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    env["add"](10, 1, "第01回.pdf", b"%PDF-1.4 x")
    env["run"]()
    bid = rows(env)[0].id
    db.merge(UserCourse(user_id=client.uid, course_id=10))  # type: ignore[attr-defined]
    db.flush()
    calls: list[int] = []

    class Fake:
        async def __aenter__(self) -> "Fake":
            return self

        async def __aexit__(self, *_a: object) -> None:
            pass

        async def fetch_course_files(self, cid: int) -> list[dict[str, Any]]:
            calls.append(cid)
            return [{"id": 1, "display_name": "第01回.pdf", "size": 10, "locked_for_user": True}]

        async def fetch_course_modules(self, _cid: int) -> list[dict[str, Any]]:
            return []

    monkeypatch.setattr(materials_api, "_own_token", lambda *_a, **_k: ("1~t", True))
    monkeypatch.setattr(materials_api, "_client_factory", lambda _r: (lambda *_a, **_k: Fake()))
    first = client.get("/api/courses/10/materials").json()
    client.get("/api/courses/10/materials")
    assert calls == [10]  # 2回目は Canvas を叩かない
    f = first["groups"][0]["files"][0]
    assert f["locked"] is True and f["backup_id"] == bid  # ロックされていてもバックアップから開ける


def test_ロックされていない資料は今の版と一致するバックアップだけ使う(
    client: TestClient, db: Session, env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    env["add"](10, 1, "第01回.pdf", b"%PDF-1.4 old", updated="2026-11-01T00:00:00Z")
    env["run"]()
    old_id = rows(env)[0].id
    db.merge(UserCourse(user_id=client.uid, course_id=10))  # type: ignore[attr-defined]
    db.flush()
    state: dict[str, Any] = {"updated": "2026-11-01T00:00:00Z", "locked": False}

    class Fake:
        async def __aenter__(self) -> "Fake":
            return self

        async def __aexit__(self, *_a: object) -> None:
            pass

        async def fetch_course_files(self, _cid: int) -> list[dict[str, Any]]:
            entry: dict[str, Any] = {"id": 1, "display_name": "第01回.pdf", "size": len(b"%PDF-1.4 old"),
                                     "updated_at": state["updated"]}
            if state["locked"]:
                entry["locked_for_user"] = True
            else:
                entry["url"] = "https://x"
            return [entry]

        async def fetch_course_modules(self, _cid: int) -> list[dict[str, Any]]:
            return []

    monkeypatch.setattr(materials_api, "_own_token", lambda *_a, **_k: ("1~t", True))
    monkeypatch.setattr(materials_api, "_client_factory", lambda _r: (lambda *_a, **_k: Fake()))

    def backup_id() -> Any:
        materials_api._list_cache.clear()
        return client.get("/api/courses/10/materials").json()["groups"][0]["files"][0]["backup_id"]

    assert backup_id() == old_id  # 版が一致する
    state["updated"] = "2026-11-20T00:00:00Z"  # 先生が差し替えた。新しい版はまだバックアップにない
    assert backup_id() is None  # 古い版は使わず、Canvas から取る
    state["locked"] = True  # その後ロックされた：今の版は確かめられないので、保存済みの最新版を使う
    assert backup_id() == old_id


def test_共通授業の選択だけでは保存資料を読めない(client, db, env):
    env["add"](10, 1, "第01回.pdf", b"%PDF-1.4 hello")
    env["run"]()
    bid = rows(env)[0].id
    uid = existing_login(client, "学生").json()["id"]
    db.merge(UserCourse(user_id=uid, course_id=10))
    db.flush()
    assert client.get(f"/api/backups/{bid}").status_code == 404
    assert client.get("/api/materials/latest").json() == []
