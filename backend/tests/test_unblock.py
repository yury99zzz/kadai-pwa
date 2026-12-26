"""解答表示版（先生の目隠しを外した授業資料）。PDF の処理・作成ジョブ・API をまとめて確認する。

PDF はテストの中で作る（ページに文字を書き、その上に「白で塗りつぶす四角 → 赤い枠線」を重ねる）。
手元のツールで実際の資料（構造力学の第01〜06回）を処理して確認した形と同じ描画命令にしてある。
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api import materials as materials_api
from app.api import submit as submit_api
from app.api.materials import _disposition
from app.canvas.client import CanvasAuthError, CanvasError, CanvasForbidden
from app.config import Settings
from app.db import get_db
from app.jobs import state
from app.jobs import unblock as unblock_job
from app.jobs.unblock import collect_candidates, run_unblock_job
from app.main import app
from app.models import Course, Invite, UnblockedMaterial, UserCourse
from app.pdf_unblock import PdfUnblockError, display_name, unblock_pdf
from app.security import register_limiter

NOW = datetime(2026, 10, 16, 9, 0, tzinfo=timezone.utc)
BLOCK = b"q 1 1 1 rg 50 720 300 70 re f 1 0 0 RG 50 720 300 70 re S Q\n"


def make_pdf(blocks: int = 1) -> bytes:
    """「ANSWER」と大きく書いたページに、白い目隠しを blocks 個重ねた PDF。"""
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=800)
    page.insert_text((60, 40), "ANSWER", fontsize=40)  # ページ上部（PDF 座標では y=760 付近）
    xref = page.get_contents()[0]
    stream = doc.xref_stream(xref) + BLOCK * blocks
    doc.update_stream(xref, stream)
    data = doc.tobytes()
    doc.close()
    return data


def ink(data: bytes) -> int:
    """ページ上部（文字のある辺り）の黒っぽい画素の数。目隠しがあると 0 に近い。"""
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        pix = doc[0].get_pixmap(clip=pymupdf.Rect(0, 0, 400, 100))
        samples = pix.samples
        n = pix.n
        return sum(1 for i in range(0, len(samples), n) if samples[i] < 100)
    finally:
        doc.close()


# ---------- PDF の処理 ----------


def test_目隠しを消すと下の文字が見える() -> None:
    src = make_pdf(1)
    assert ink(src) == 0  # 目隠しが文字を隠している
    out, removed = unblock_pdf(src)
    assert removed == 1 and out is not None
    assert ink(out) > 100  # 文字が現れた


CURVED_BLOCK = (
    b"q 1 1 1 rg 40 730 m 300 730 l 310 745 310 775 300 790 c 40 790 l h f* "
    b"0.84 w 0 J 0 j 8 M [] 0 d 1 0 0 RG 40 730 m 300 730 l 310 745 310 775 300 790 c 40 790 l h S Q"
)


def test_曲線を含む自由な形の枠も消す() -> None:
    """第8回の「2行にまたがる枠」。直線だけの形（四角）しか探さないと、これが残った。"""
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=800)
    page.insert_text((60, 60), "ANSWER", fontsize=40)
    xref = page.get_contents()[0]
    doc.update_stream(xref, doc.xref_stream(xref) + CURVED_BLOCK)
    src = doc.tobytes()
    assert ink(src) == 0
    out, removed = unblock_pdf(src)
    assert removed == 1 and out is not None and ink(out) > 100


def test_複数のブロックを数える() -> None:
    out, removed = unblock_pdf(make_pdf(3))
    assert removed == 3 and out is not None


def test_ブロックがなければ何もしない() -> None:
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 50), "no block")
    data = doc.tobytes()
    assert unblock_pdf(data) == (None, 0)


def test_赤以外の枠線は消さない() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=400, height=800)
    page.insert_text((60, 40), "ANSWER", fontsize=40)
    xref = page.get_contents()[0]
    doc.update_stream(xref, doc.xref_stream(xref) + BLOCK.replace(b"1 0 0 RG", b"0 0 1 RG"))
    assert unblock_pdf(doc.tobytes()) == (None, 0)


def test_見つけ方を直したら処理済みの資料も作り直す(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    add_file(env, 1, "第01回.pdf", make_pdf())
    env["run"]()
    assert len(env["downloads"]) == 1
    monkeypatch.setattr(unblock_job, "ALGORITHM_VERSION", 99)
    env["run"](NOW + timedelta(minutes=5))
    assert len(env["downloads"]) == 2


def test_壊れたPDFとパスワード付きは例外() -> None:
    with pytest.raises(PdfUnblockError):
        unblock_pdf(b"%PDF-1.4 not really a pdf")
    doc = pymupdf.open()
    doc.new_page()
    locked = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    with pytest.raises(PdfUnblockError):
        unblock_pdf(locked)


def test_表示名() -> None:
    assert display_name("第01回（学生配布）.pdf") == "第01回（学生配布）_解答表示.pdf"
    assert display_name("memo") == "memo_解答表示.pdf"


def test_ヘッダーを壊すファイル名はそろえる() -> None:
    cd = _disposition('a"b\r\nX-Evil: 1\\.pdf', "inline")
    assert "\r" not in cd and "\n" not in cd and cd.startswith("inline;")
    assert _disposition("第01回.pdf").startswith("attachment;")


# ---------- 作成ジョブ ----------


class FakeCanvas:
    def __init__(self) -> None:
        self.files: list[dict[str, Any]] = []
        self.modules: list[dict[str, Any]] = []
        self.infos: dict[int, dict[str, Any]] = {}
        self.fetched: list[int] = []
        self.forbidden = False
        self.auth_error = False

    def __call__(self, _base: str, _token: str) -> "FakeClient":
        return FakeClient(self)


class FakeClient:
    def __init__(self, c: FakeCanvas) -> None:
        self.c = c

    async def __aenter__(self) -> "FakeClient":
        return self

    async def __aexit__(self, *_a: object) -> None:
        pass

    async def fetch_course_files(self, _cid: int) -> list[dict[str, Any]]:
        if self.c.auth_error:
            raise CanvasAuthError("401")
        if self.c.forbidden:
            raise CanvasForbidden("403")
        return self.c.files

    async def fetch_course_modules(self, _cid: int) -> list[dict[str, Any]]:
        if self.c.forbidden:
            raise CanvasForbidden("403")
        return self.c.modules

    async def fetch_file(self, fid: int) -> dict[str, Any]:
        self.c.fetched.append(fid)
        if fid not in self.c.infos:
            raise CanvasForbidden("403")
        return self.c.infos[fid]


def file_entry(fid: int, name: str, updated: str = "2026-10-10T00:00:00Z", locked: bool = False) -> dict[str, Any]:
    d: dict[str, Any] = {"id": fid, "display_name": name, "size": 1000, "updated_at": updated,
                         "content-type": "application/pdf"}
    if locked:
        d["locked_for_user"] = True
    else:
        d["url"] = f"https://files.example/{fid}"
    return d


@pytest.fixture
def env(db: Session, session_factory: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, Any]]:
    settings = Settings(
        canvas_base_url="https://nu.instructure.com", canvas_token="1~tok",
        unblock_course_ids="10", unblock_name_contains="", materials_dir=str(tmp_path / "materials"),
    )
    monkeypatch.setattr(unblock_job, "get_settings", lambda: settings)
    monkeypatch.setattr(materials_api, "get_settings", lambda: settings)
    unblock_job._failures.clear()
    db.add(Course(id=10, name="構造力学及び演習Ⅱ(3Q)", first_synced_at=NOW))
    db.flush()
    canvas = FakeCanvas()
    pdfs: dict[str, bytes] = {}
    downloads: list[str] = []
    fail_urls: set[str] = set()

    async def downloader(url: str) -> AsyncIterator[bytes]:
        downloads.append(url)
        if url in fail_urls:
            raise CanvasError("ダウンロードに失敗: 500")
        data = pdfs[url]
        yield data[:100]
        yield data[100:]

    def run(now: datetime = NOW) -> unblock_job.UnblockResult | None:
        return asyncio.run(run_unblock_job(session_factory, now, canvas, downloader))

    yield {"settings": settings, "canvas": canvas, "pdfs": pdfs, "downloads": downloads,
           "fail": fail_urls, "run": run, "db": db}
    unblock_job._failures.clear()


def add_file(env: dict[str, Any], fid: int, name: str, data: bytes, **kw: Any) -> None:
    env["canvas"].files.append(file_entry(fid, name, **kw))
    env["canvas"].infos[fid] = {"id": fid, "display_name": name, "size": len(data), "url": f"https://files.example/{fid}",
                                "content-type": "application/pdf"}
    env["pdfs"][f"https://files.example/{fid}"] = data


def row(env: dict[str, Any], fid: int) -> UnblockedMaterial | None:
    env["db"].expire_all()
    return env["db"].get(UnblockedMaterial, fid)


def test_ロックが解除された資料の目隠しを外して保存する(env: dict[str, Any]) -> None:
    add_file(env, 1, "第01回.pdf", make_pdf(2))
    res = env["run"]()
    assert res is not None and res.done == [1]
    r = row(env, 1)
    assert r is not None and r.status == "done" and r.removed_count == 2 and r.stored_name == "1.pdf"
    stored = (Path(env["settings"].materials_dir) / "1.pdf").read_bytes()
    assert ink(stored) > 100
    assert r.size == len(stored)  # 画面には解答表示版の大きさを出す


def test_ロック中の資料は触らない_解除されたら作る(env: dict[str, Any]) -> None:
    env["canvas"].files.append(file_entry(2, "第02回.pdf", locked=True))
    res = env["run"]()
    assert res is not None and res.done == [] and env["canvas"].fetched == []
    assert row(env, 2) is None
    # 先生がロックを解除した
    env["canvas"].files.clear()
    add_file(env, 2, "第02回.pdf", make_pdf())
    res = env["run"](NOW + timedelta(minutes=5))
    assert res is not None and res.done == [2]


def test_モジュールにだけある資料も対象にする(env: dict[str, Any]) -> None:
    env["canvas"].modules = [{"name": "第０３回", "items": [
        {"type": "File", "content_id": 3, "title": "第03回", "content_details": {"locked_for_user": False, "updated_at": "2026-10-12T00:00:00Z", "size": 5}},
        {"type": "File", "content_id": 4, "title": "第04回", "content_details": {"locked_for_user": True}},
    ]}]
    env["canvas"].infos[3] = {"id": 3, "display_name": "第03回.pdf", "url": "https://files.example/3"}
    env["pdfs"]["https://files.example/3"] = make_pdf()
    res = env["run"]()
    assert res is not None and res.done == [3] and env["canvas"].fetched == [3]


def test_同じ版は二度処理しない_更新されたら作り直す(env: dict[str, Any]) -> None:
    add_file(env, 1, "第01回.pdf", make_pdf())
    env["run"]()
    env["run"](NOW + timedelta(minutes=5))
    assert env["canvas"].fetched == [1] and len(env["downloads"]) == 1
    # 先生が差し替えた（更新日時が変わった）
    env["canvas"].files[0]["updated_at"] = "2026-10-15T00:00:00Z"
    env["pdfs"]["https://files.example/1"] = make_pdf(3)
    res = env["run"](NOW + timedelta(minutes=10))
    assert res is not None and res.done == [1]
    r = row(env, 1)
    assert r is not None and r.removed_count == 3


def test_ブロックがない_PDFでない資料は記録して飛ばす(env: dict[str, Any]) -> None:
    plain = pymupdf.open()
    plain.new_page().insert_text((50, 50), "x")
    add_file(env, 5, "ブロックなし.pdf", plain.tobytes())
    add_file(env, 6, "memo.docx", b"PK\x03\x04 not a pdf" * 20)
    env["canvas"].infos[6]["content-type"] = "application/vnd.openxmlformats"
    add_file(env, 7, "偽物.pdf", b"<html>login</html>" * 20)
    res = env["run"]()
    assert res is not None and res.none == [5] and sorted(res.skipped) == [6, 7] and res.done == []
    assert [row(env, i).status for i in (5, 6, 7)] == ["none", "skip", "skip"]  # type: ignore[union-attr]
    assert not (Path(env["settings"].materials_dir) / "5.pdf").exists()
    # 二度目は取りにいかない
    env["run"](NOW + timedelta(minutes=5))
    assert env["canvas"].fetched == [5, 6, 7]


def test_差し替えでブロックがなくなったら古い保存ファイルを消す(env: dict[str, Any]) -> None:
    add_file(env, 1, "第01回.pdf", make_pdf())
    env["run"]()
    path = Path(env["settings"].materials_dir) / "1.pdf"
    assert path.exists()
    plain = pymupdf.open()
    plain.new_page().insert_text((50, 50), "x")
    env["canvas"].files[0]["updated_at"] = "2026-10-15T00:00:00Z"
    env["pdfs"]["https://files.example/1"] = plain.tobytes()
    env["run"](NOW + timedelta(minutes=5))
    r = row(env, 1)
    assert r is not None and r.status == "none" and r.stored_name is None and not path.exists()


def test_失敗した資料は間隔を2倍ずつ延ばして再試行する(env: dict[str, Any]) -> None:
    add_file(env, 1, "第01回.pdf", make_pdf())
    env["fail"].add("https://files.example/1")
    res = env["run"]()
    assert res is not None and res.failed == [1] and row(env, 1) is None
    # 5分後までは試さない、5分たったら試す（2回目の失敗で次は10分後）
    env["run"](NOW + timedelta(minutes=4))
    assert len(env["downloads"]) == 1
    env["run"](NOW + timedelta(minutes=5))
    assert len(env["downloads"]) == 2
    env["run"](NOW + timedelta(minutes=14))
    assert len(env["downloads"]) == 2
    # 直った
    env["fail"].clear()
    res = env["run"](NOW + timedelta(minutes=15))
    assert res is not None and res.done == [1]


def test_設定がない_トークンが無効なら何もしない(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    add_file(env, 1, "第01回.pdf", make_pdf())
    state.mark_token_invalid(env["db"], True)
    env["db"].flush()
    assert env["run"]() is None
    state.mark_token_invalid(env["db"], False)
    env["db"].flush()
    off = Settings(canvas_base_url="https://x", canvas_token="1~t", unblock_course_ids="")
    monkeypatch.setattr(unblock_job, "get_settings", lambda: off)
    assert env["run"]() is None
    assert env["canvas"].fetched == []


def test_トークンが無効なら止めて_公開していないコースは空として扱う(env: dict[str, Any]) -> None:
    env["canvas"].auth_error = True
    res = env["run"]()
    assert res is not None and res.done == []
    env["canvas"].auth_error = False
    env["canvas"].forbidden = True
    res = env["run"]()
    assert res is not None and res.done == [] and env["canvas"].fetched == []


def test_まだ取得していないコースは飛ばす(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    s = Settings(canvas_base_url="https://x", canvas_token="1~t", unblock_course_ids="999",
                 materials_dir=env["settings"].materials_dir)
    monkeypatch.setattr(unblock_job, "get_settings", lambda: s)
    add_file(env, 1, "第01回.pdf", make_pdf())
    res = env["run"]()
    assert res is not None and res.done == [] and env["canvas"].fetched == []


def test_名前に学生配布を含まない資料は触らない(env: dict[str, Any]) -> None:
    """解答の PDF の赤枠（答えを囲む線）を、目隠しと間違えて消さない。"""
    env["settings"].unblock_name_contains = "学生配布"
    add_file(env, 8, "第06回講義後 演習問題解答.pdf", make_pdf())
    add_file(env, 9, "第06回（学生配布）.pdf", make_pdf())
    res = env["run"]()
    assert res is not None and res.done == [9] and res.skipped == [8]
    assert env["downloads"] == ["https://files.example/9"]  # 対象外はダウンロードもしない
    assert not (Path(env["settings"].materials_dir) / "8.pdf").exists()


def test_コース設定のID解析() -> None:
    assert Settings(unblock_course_ids=" 10, 20 ,x,,30").unblock_course_id_list == [10, 20, 30]
    assert Settings(unblock_course_ids="").unblock_course_id_list == []


def test_ファイルとモジュールをまとめる() -> None:
    got = collect_candidates(
        [file_entry(1, "a.pdf"), file_entry(2, "b.pdf")],
        [{"items": [
            {"type": "File", "content_id": 2, "title": "b", "content_details": {"locked_for_user": True}},
            {"type": "File", "content_id": 3, "title": "c", "content_details": {}},
            {"type": "Page", "content_id": 9},
        ]}],
    )
    assert {k: v["locked"] for k, v in got.items()} == {1: False, 2: True, 3: False}


# ---------- API ----------


@pytest.fixture
def client(
    db: Session, session_factory: Any, env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    # 運用者の .env のトークンがない設定にする（Canvas の一覧は連携が必要、に揃える）
    no_token = env["settings"].model_copy(update={"canvas_token": "", "canvas_token_key": ""})
    monkeypatch.setattr(materials_api, "get_settings", lambda: no_token)
    monkeypatch.setattr(submit_api, "get_settings", lambda: no_token)
    register_limiter.reset()
    materials_api.materials_limiter.reset()
    materials_api._list_cache.clear()
    db.add(Invite(code="ABC123", max_uses=10))
    db.flush()
    app.state.session_factory = session_factory
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        c.uid = c.post("/api/register", json={"invite_code": "ABC123", "display_name": "a"}).json()["id"]  # type: ignore[attr-defined]
        # 受講コースは自動で入るので、「コースがない」状態から始める
        db.execute(UserCourse.__table__.delete())
        db.flush()
        yield c
    app.dependency_overrides.clear()
    materials_api.materials_limiter.reset()
    materials_api._list_cache.clear()


def publish(env: dict[str, Any], fid: int = 1, name: str = "第01回（学生配布）.pdf") -> bytes:
    add_file(env, fid, name, make_pdf(2))
    env["run"]()
    return (Path(env["settings"].materials_dir) / f"{fid}.pdf").read_bytes()


def select_course(db: Session, uid: int) -> None:
    if db.get(UserCourse, (uid, 10)) is None:
        db.add(UserCourse(user_id=uid, course_id=10))
        db.flush()


def test_コースを選んでいれば連携していなくても解答表示版が出る(client: TestClient, db: Session, env: dict[str, Any]) -> None:
    publish(env)
    select_course(db, client.uid)  # type: ignore[attr-defined]
    got = client.get("/api/courses/10/materials").json()
    assert got["available"] is False and "連携" in got["reason"]  # Canvas の一覧は連携が必要
    assert [(u["id"], u["name"]) for u in got["unblocked"]] == [(1, "第01回（学生配布）_解答表示.pdf")]


def test_コースを選んでいない人には出さない(client: TestClient, db: Session, env: dict[str, Any]) -> None:
    publish(env)
    assert client.get("/api/courses/10/materials").json()["unblocked"] == []
    assert client.get("/api/unblocked/1").status_code == 404


def test_PDFはその場で表示する形で返る(client: TestClient, db: Session, env: dict[str, Any]) -> None:
    stored = publish(env)
    select_course(db, client.uid)  # type: ignore[attr-defined]
    res = client.get("/api/unblocked/1")
    assert res.status_code == 200 and res.content == stored
    assert res.headers["content-type"] == "application/pdf"
    assert res.headers["content-disposition"].startswith("inline;")
    assert res.headers["x-content-type-options"] == "nosniff"
    assert "content-security-policy" not in res.headers  # sandbox だと Chrome が PDF を表示できない
    assert "private" in res.headers["cache-control"]
    dl = client.get("/api/unblocked/1?download=1")
    assert dl.headers["content-disposition"].startswith("attachment;")
    assert "%E8%A7%A3%E7%AD%94%E8%A1%A8%E7%A4%BA" in dl.headers["content-disposition"]  # 解答表示


def test_一部だけ求めるRangeにも答える(client: TestClient, db: Session, env: dict[str, Any]) -> None:
    """iPhone の PDF ビューアは Range で少しずつ読むことがある。"""
    stored = publish(env)
    select_course(db, client.uid)  # type: ignore[attr-defined]
    res = client.get("/api/unblocked/1", headers={"Range": "bytes=0-99"})
    assert res.status_code == 206 and res.content == stored[:100]


def test_ログインしていない人_作れなかった資料は404(client: TestClient, db: Session, env: dict[str, Any]) -> None:
    publish(env)
    select_course(db, client.uid)  # type: ignore[attr-defined]
    assert client.get("/api/unblocked/999").status_code == 404
    # 保存ファイルが消えていても 500 にならない
    (Path(env["settings"].materials_dir) / "1.pdf").unlink()
    assert client.get("/api/unblocked/1").status_code == 404
    client.cookies.clear()
    assert client.get("/api/unblocked/1").status_code == 401
    assert client.get("/api/courses/10/materials").status_code == 401


def test_ブロックなしやスキップの資料は出さない(client: TestClient, db: Session, env: dict[str, Any]) -> None:
    plain = pymupdf.open()
    plain.new_page().insert_text((50, 50), "x")
    add_file(env, 5, "ブロックなし.pdf", plain.tobytes())
    env["run"]()
    select_course(db, client.uid)  # type: ignore[attr-defined]
    assert client.get("/api/courses/10/materials").json()["unblocked"] == []
    assert client.get("/api/unblocked/5").status_code == 404
    rows = env["db"].execute(select(UnblockedMaterial)).scalars().all()
    assert [r.status for r in rows] == ["none"]
