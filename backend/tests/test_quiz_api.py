"""小テストの導線（spec「将来の拡張 7」）：ログイン済みの直リンクと、受験前の条件。

Canvas は httpx の偽の通信（MockTransport）に差し替える。直リンク・トークン・署名が、
応答・ログのどこにも出ないこと、呼び先のホストが許可されたものだけであることを確かめる。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import quiz, submit
from app.canvas import new_quizzes
from app.canvas.client import CanvasClient, CanvasError
from app.canvas.token_crypto import encrypt_token
from app.config import Settings
from app.db import get_db
from app.main import app
from conftest import existing_login
from app.models import Assignment, CanvasLink, Course, Invite, UserCourse
from app.security import register_limiter

KEY = Fernet.generate_key().decode()
TOKEN = "1234~AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdefghijklmnopqrstuvwx"
BASE = "https://nu.instructure.com"
LTI = "https://nu.quiz-lti-sin-prod.instructure.com"
QAPI = "https://nu.quiz-api-sin-prod.instructure.com"
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)

SESSION_LINK = f"{BASE}/courses/1/assignments/10?session_token=SECRET-SESSION-LINK"
SECRETS = ["SECRET-SESSION-LINK", "JWT-SECRET", "LTI-ACCESS-SECRET", "SIG-SECRET", "QUIZ-JWT-SECRET", TOKEN]


def settings(**over: Any) -> Settings:
    base = {"canvas_base_url": BASE, "canvas_token": "admin-token", "canvas_token_key": KEY}
    base.update(over)
    return Settings(**base)


def launch_html() -> str:
    env = {
        "ACCOUNT_ID": "165",
        "NEW_QUIZZES": {
            "params": {
                "backend_url": LTI,
                "tool_consumer_instance_guid": "abc123:canvas-lms",
                "note": "波括弧 { を含む文字列",
            },
            "signature": "SIG-SECRET",
            "basename": "/courses/1/assignments/10",
            "launchType": "regular",
        },
        "COURSE_ID": "1",
    }
    return f"<html><script>window.ENV = {json.dumps(env)};</script></html>"


def ps_payload(**over: Any) -> dict:
    base = {
        "quiz_api_quiz_session_id": 777,
        "max_attempts": 1,
        "completed_attempt_count": 1,
        "host": QAPI,
        "token": "QUIZ-JWT-SECRET",
        "participant_session": {"status": "graded", "multiple_attempts": {}},
    }
    base.update(over)
    return base


def quiz_session(**over: Any) -> dict:
    quiz_ = {
        "quiz_type": "graded_quiz",
        "has_time_limit": False,
        "session_time_limit_in_seconds": 0,
        "allow_backtracking": True,
        "one_at_a_time_type": "none",
        "require_student_access_code": False,
        "filter_ip_address": False,
        "detect_multiple_sessions": False,
        "quiz_entries_count": 3,
    }
    quiz_.update(over)
    return {"id": "777", "due_at": "2026-11-27T01:50:00.000Z", "quiz": quiz_, "ip_is_allowed": True}


class World:
    """偽の Canvas・LTI・クイズAPI。呼ばれた URL を calls に残し、応答は属性で差し替える。"""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.session_status = 200
        self.launch_status = 200
        self.native_status = 200
        self.ps = ps_payload()
        self.qs = quiz_session()
        self.participant_params = {"due_at": "2026-11-27T01:50:00Z", "lock_at": "2027-01-25T00:00:00Z", "unlock_at": "2026-11-27T00:00:00Z"}
        self.classic: dict[str, Any] = {"allowed_attempts": -1, "time_limit": 30, "one_question_at_a_time": True, "cant_go_back": True,
                                        "has_access_code": True, "ip_filter": "10.0.0.0/8", "quiz_type": "assignment",
                                        "points_possible": 10.0, "question_count": 5, "assignment_id": 99, "locked_for_user": False}
        self.classic_submission: dict | None = {"attempt": 2, "attempts_left": 1, "workflow_state": "complete"}
        self.return_to: list[str] = []

    def canvas(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append(f"{request.method} {url.split('?')[0]}")
        p = request.url.path
        if p == "/login/session_token":
            self.return_to.append(request.url.params.get("return_to", ""))
            return httpx.Response(self.session_status, json={"session_url": SESSION_LINK} if self.session_status == 200 else {})
        if p.endswith("/external_tools/sessionless_launch") and "session_token" not in url:
            if self.launch_status != 200:
                return httpx.Response(self.launch_status, json={"status": "unauthorized"})
            return httpx.Response(200, json={"id": 1, "name": "t", "url": f"{BASE}/courses/1/external_tools/sessionless_launch?session_token=S&verifier=V"})
        if "session_token" in url and "sessionless_launch" in p:
            return httpx.Response(200, text=launch_html())
        if p == "/api/v1/jwts":
            return httpx.Response(200, json={"token": "JWT-SECRET"})
        if p == "/api/v1/courses/1/quizzes/5":
            return httpx.Response(200, json=self.classic)
        if p == "/api/v1/courses/1/quizzes/5/submission":
            return httpx.Response(200, json={"quiz_submissions": [self.classic_submission] if self.classic_submission else []})
        if p == "/api/v1/courses/1/assignments/99/submissions/self":
            return httpx.Response(200, json={"submitted_at": "2026-11-20T01:00:00Z", "attempt": 1, "grade": "8", "score": 8.0, "posted_at": "2026-11-20T02:00:00Z",
                                             "attachments": [], "submission_comments": []})
        return httpx.Response(404, json={})

    def quiz_hosts(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.calls.append(f"{request.method} {url.split('?')[0]}")
        if url == f"{LTI}/api/native/launch":
            if self.native_status != 200:
                return httpx.Response(self.native_status, json={})
            return httpx.Response(200, json={"access_token": "LTI-ACCESS-SECRET", "entry_path": {"workflow": "taking", "resourceId": 555},
                                             "current_user": {"account_uuid": "u-1"}, "participant_params": self.participant_params})
        if url == f"{LTI}/api/participant_sessions/555":
            return httpx.Response(200, json=self.ps)
        if url.endswith("/api/quiz_sessions/777"):
            return httpx.Response(200, json=self.qs)
        return httpx.Response(404, json={})


@pytest.fixture
def world() -> World:
    return World()


@pytest.fixture
def client(db: Session, session_factory: object, world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    for mod in (quiz, submit):
        monkeypatch.setattr(mod, "get_settings", settings)
    register_limiter.reset()
    quiz.canvas_open_limiter.reset()
    quiz.quiz_info_limiter.reset()
    quiz.quiz_launch_limiter.reset()
    submit.my_submission_limiter.reset()
    quiz._info_cache.clear()
    db.add(Invite(code="ABC123", max_uses=10))
    db.flush()

    def factory(base: str, token: str, **_kw: Any) -> CanvasClient:
        return CanvasClient(base, token, client=httpx.AsyncClient(transport=httpx.MockTransport(world.canvas)))

    app.state.session_factory = session_factory
    app.state.canvas_client_factory = factory
    app.state.quiz_http = httpx.AsyncClient(transport=httpx.MockTransport(world.quiz_hosts))
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    app.state.canvas_client_factory = None
    app.state.quiz_http = None
    register_limiter.reset()


def register(client: TestClient, name: str = "友人") -> int:
    client.cookies.clear()
    res = existing_login(client, name)
    assert res.status_code == 200, res.text
    return res.json()["id"]


def register_friend(client: TestClient) -> int:
    """運用者（最初に登録した人。.env のトークンが使える）ではない、ふつうのメンバーを登録して返す。"""
    register(client, "運用者")
    return register(client, "友人")


def setup(db: Session, uid: int, *, aid: str = "assignment:10", kind: str | None = "new", html_url: str | None = f"{BASE}/courses/1/assignments/10",
          linked: bool = True, selected: bool = True) -> None:
    if db.get(Course, 1) is None:
        db.add(Course(id=1, name="科目", first_synced_at=NOW))
        db.flush()
    if db.get(Assignment, aid) is None:
        db.add(Assignment(id=aid, course_id=1, type=aid.split(":")[0], title="小テスト", first_seen_at=NOW, html_url=html_url, quiz_kind=kind))
    if selected and db.get(UserCourse, {"user_id": uid, "course_id": 1}) is None:
        db.add(UserCourse(user_id=uid, course_id=1))
    if linked and db.get(CanvasLink, uid) is None:
        db.add(CanvasLink(user_id=uid, token_enc=encrypt_token(TOKEN, KEY), canvas_user_id=111))
    db.flush()


def no_secrets(text: str) -> None:
    for s in SECRETS:
        assert s not in text, f"{s} が出ている"


# --- 純粋な処理 ---


def test_起動ページからENVを取り出す_文字列の中の波括弧があっても壊れない() -> None:
    nq, account = new_quizzes.parse_launch_env(launch_html())
    assert account == "165"
    assert nq["params"]["backend_url"] == LTI and nq["signature"] == "SIG-SECRET"
    with pytest.raises(CanvasError):
        new_quizzes.parse_launch_env("<html>NEW_QUIZZES なし</html>")
    with pytest.raises(CanvasError):
        new_quizzes.parse_launch_env('"NEW_QUIZZES": "壊れた", "ACCOUNT_ID": "1"')


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        (LTI, True),
        (QAPI + "/", True),
        ("http://nu.quiz-lti-sin-prod.instructure.com", False),
        ("https://evil.example.com", False),
        ("https://instructure.com.evil.net", False),
        ("https://notinstructure.com", False),
        ("", False),
    ],
)
def test_呼び先は_https_の_instructure_com_だけ(url: str, ok: bool) -> None:
    if ok:
        assert new_quizzes.allowed_origin(url).startswith("https://")
    else:
        with pytest.raises(CanvasError):
            new_quizzes.allowed_origin(url)


def test_New_Quizzesの条件を作る_回数と設定() -> None:
    one = new_quizzes.normalize_new(ps_payload(), quiz_session(), None)
    assert one["attempts"] == {"unlimited": False, "max": 1, "completed": 1, "remaining": 0, "cooling_seconds": None}
    assert one["time_limit_seconds"] is None and one["one_at_a_time"] is False and one["ip_restricted"] is False

    multi = new_quizzes.normalize_new(
        ps_payload(max_attempts=3, completed_attempt_count=1, multiple_attempts={"enabled": True, "is_attempt_limited": True, "cooling_period": True, "cooling_period_seconds": 600}),
        quiz_session(has_time_limit=True, session_time_limit_in_seconds=1800, one_at_a_time_type="question", allow_backtracking=False,
                     require_student_access_code=True, filter_ip_address=True, detect_multiple_sessions=True),
        None,
    )
    assert multi["attempts"] == {"unlimited": False, "max": 3, "completed": 1, "remaining": 2, "cooling_seconds": 600}
    assert multi["time_limit_seconds"] == 1800 and multi["one_at_a_time"] is True and multi["allow_backtracking"] is False
    assert multi["access_code_required"] is True and multi["ip_restricted"] is True and multi["multiple_session_detection"] is True

    unlimited = new_quizzes.normalize_new(ps_payload(multiple_attempts={"enabled": True, "is_attempt_limited": False}), quiz_session(), None)
    assert unlimited["attempts"]["unlimited"] is True and unlimited["attempts"]["max"] is None and unlimited["attempts"]["remaining"] is None


def test_クラシッククイズの条件を作る() -> None:
    info = new_quizzes.normalize_classic(World().classic, {"attempt": 2, "attempts_left": 1})
    assert info["attempts"]["unlimited"] is True and info["attempts"]["remaining"] is None
    assert info["time_limit_seconds"] == 1800 and info["one_at_a_time"] is True and info["allow_backtracking"] is False
    assert info["access_code_required"] is True and info["ip_restricted"] is True and info["points_possible"] == 10.0

    limited = new_quizzes.normalize_classic({"allowed_attempts": 3, "time_limit": None, "ip_filter": None, "locked_for_user": True}, {"attempt": 1})
    assert limited["attempts"] == {"unlimited": False, "max": 3, "completed": 1, "remaining": 2, "cooling_seconds": None}
    assert limited["time_limit_seconds"] is None and limited["reason"] == "locked" and limited["allow_backtracking"] is True


# --- 直リンク ---


def test_直リンクを発行する_行き先はDBのURLだけで_応答はno_store(client: TestClient, db: Session, world: World, caplog: pytest.LogCaptureFixture) -> None:
    uid = register(client)
    setup(db, uid)
    with caplog.at_level(logging.DEBUG):
        res = client.post("/api/assignments/assignment:10/canvas-open")
    assert res.status_code == 200
    assert res.json() == {"url": SESSION_LINK}
    assert res.headers["cache-control"] == "no-store"
    assert world.return_to == [f"{BASE}/courses/1/assignments/10"]
    # 直リンクとトークンは、ログに出さない
    no_secrets("\n".join(r.getMessage() for r in caplog.records))


def test_直リンクは連携がなければ400(client: TestClient, db: Session) -> None:
    uid = register_friend(client)
    setup(db, uid, linked=False)
    res = client.post("/api/assignments/assignment:10/canvas-open")
    assert res.status_code == 400 and "連携" in res.json()["detail"]


def test_Canvas外のURLの課題には直リンクを作らない(client: TestClient, db: Session, world: World) -> None:
    uid = register(client)
    setup(db, uid, html_url="https://evil.example.com/courses/1/assignments/10")
    res = client.post("/api/assignments/assignment:10/canvas-open")
    assert res.status_code == 400
    assert world.calls == []  # Canvas に何も送らない


def test_選んでいないコースの課題は404(client: TestClient, db: Session) -> None:
    uid = register(client)
    setup(db, uid, selected=False)
    assert client.post("/api/assignments/assignment:10/canvas-open").status_code == 404
    assert client.get("/api/assignments/assignment:10/quiz-info").status_code == 404


def test_直リンクの発行に失敗したら502で_Canvasのホスト以外のURLは使わない(client: TestClient, db: Session, world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    uid = register(client)
    setup(db, uid)
    world.session_status = 500
    assert client.post("/api/assignments/assignment:10/canvas-open").status_code == 502

    world.session_status = 200
    monkeypatch.setattr(world, "canvas", lambda r: httpx.Response(200, json={"session_url": "https://evil.example.com/x?session_token=a"}))
    quiz.canvas_open_limiter.reset()
    # 返ってきた URL が Canvas のホストでなければ使わない
    res = client.post("/api/assignments/assignment:10/canvas-open")
    assert res.status_code == 502 and "evil" not in res.text


def test_直リンクで401ならその連携を切れた扱いにする(client: TestClient, db: Session, world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    uid = register(client)
    setup(db, uid)
    monkeypatch.setattr(world, "canvas", lambda r: httpx.Response(401, json={"errors": [{"message": "Invalid access token."}]}))
    res = client.post("/api/assignments/assignment:10/canvas-open")
    assert res.status_code == 400 and "連携が切れて" in res.json()["detail"]
    db.expire_all()
    assert db.get(CanvasLink, uid).status == "invalid"


# --- 受験前の条件 ---


def test_New_Quizzesの条件を読む_秘密は応答にもログにも出ない(client: TestClient, db: Session, world: World, caplog: pytest.LogCaptureFixture) -> None:
    uid = register(client)
    setup(db, uid)
    world.ps = ps_payload(max_attempts=3, completed_attempt_count=1, multiple_attempts={"enabled": True, "is_attempt_limited": True})
    with caplog.at_level(logging.DEBUG):
        res = client.get("/api/assignments/assignment:10/quiz-info")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["kind"] == "new" and body["available"] is True
    assert body["attempts"]["remaining"] == 2 and body["attempts"]["max"] == 3
    assert body["unlock_at"].startswith("2026-11-27T00:00") and body["question_count"] == 3
    assert res.headers["cache-control"] == "no-store"
    no_secrets(res.text)
    no_secrets("\n".join(r.getMessage() for r in caplog.records))
    # 呼んだのは Canvas・LTI・クイズAPI の許可されたホストだけで、受験の開始・提出には触れていない
    assert not any("/take" in c or "/submit" in c or "single_response" in c for c in world.calls)
    assert any(c.startswith(f"POST {LTI}/api/native/launch") for c in world.calls)


def test_ロック中は起動できず_解放後に表示と出す(client: TestClient, db: Session, world: World) -> None:
    uid = register(client)
    setup(db, uid)
    world.launch_status = 403
    body = client.get("/api/assignments/assignment:10/quiz-info").json()
    assert body["available"] is False and body["reason"] == "locked"
    assert not any("quiz-lti" in c or "jwts" in c for c in world.calls)  # これ以上は呼ばない


def test_条件の取得に失敗してもエラーにせず_読めなかったと返す(client: TestClient, db: Session, world: World) -> None:
    uid = register(client)
    setup(db, uid)
    world.native_status = 500
    res = client.get("/api/assignments/assignment:10/quiz-info")
    assert res.status_code == 200 and res.json() == {**res.json(), "available": False, "reason": "unavailable"}


def test_クイズAPIのホストが許可外なら呼ばない(client: TestClient, db: Session, world: World) -> None:
    uid = register(client)
    setup(db, uid)
    world.ps = ps_payload(host="https://evil.example.com")
    body = client.get("/api/assignments/assignment:10/quiz-info").json()
    assert body["available"] is False
    assert not any("evil.example.com" in c for c in world.calls)  # トークンを送らない


def test_クラシッククイズの条件を読む(client: TestClient, db: Session, world: World) -> None:
    uid = register(client)
    setup(db, uid, aid="quiz:5", kind="classic", html_url=f"{BASE}/courses/1/quizzes/5")
    body = client.get("/api/assignments/quiz:5/quiz-info").json()
    assert body["kind"] == "classic" and body["available"] is True
    assert body["attempts"]["unlimited"] is True
    assert body["time_limit_seconds"] == 1800 and body["access_code_required"] is True and body["ip_restricted"] is True


def test_小テストでない課題は404_連携がなければ読めないと返す(client: TestClient, db: Session) -> None:
    uid = register_friend(client)
    setup(db, uid, aid="assignment:20", kind="none", linked=False)
    assert client.get("/api/assignments/assignment:20/quiz-info").status_code == 404
    setup(db, uid, linked=False)
    body = client.get("/api/assignments/assignment:10/quiz-info").json()
    assert body["available"] is False and body["reason"] == "no_token"


def test_条件は1分覚えていて_2回目はCanvasに問い合わせない(client: TestClient, db: Session, world: World) -> None:
    uid = register(client)
    setup(db, uid)
    client.get("/api/assignments/assignment:10/quiz-info")
    n = len(world.calls)
    assert n > 0
    client.get("/api/assignments/assignment:10/quiz-info")
    assert len(world.calls) == n
    assert client.get("/api/assignments/assignment:10/quiz-info?refresh=true").status_code == 200
    assert len(world.calls) > n


def test_クラシッククイズの点数も自分の提出として読める(client: TestClient, db: Session, world: World) -> None:
    uid = register(client)
    setup(db, uid, aid="quiz:5", kind="classic", html_url=f"{BASE}/courses/1/quizzes/5")
    body = client.get("/api/assignments/quiz:5/my-submission").json()
    assert body["available"] is True and body["grade"] == "8" and body["score"] == 8.0
    # 課題として返ってくる（New Quizzes を含む）ものは、これまでどおり
    setup(db, uid, aid="assignment:99", kind="none", html_url=f"{BASE}/courses/1/assignments/99")
    assert client.get("/api/assignments/assignment:99/my-submission").json()["available"] is True


# --- アプリ内で受ける：起動情報（受験は始めない） ---


def test_起動情報は既定では無効(client: TestClient, db: Session) -> None:
    uid = register_friend(client)
    setup(db, uid)
    assert client.post("/api/assignments/assignment:10/quiz-launch").status_code == 404


def test_起動情報を返す_受験は始めず_ログに秘密を出さない(
    client: TestClient, db: Session, world: World, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(quiz, "get_settings", lambda: settings(quiz_in_app_enabled=True, quiz_in_app_admin_only=False))
    uid = register_friend(client)
    setup(db, uid)
    with caplog.at_level(logging.DEBUG):
        res = client.post("/api/assignments/assignment:10/quiz-launch")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body == {
        "lti_origin": LTI,
        "access_token": "LTI-ACCESS-SECRET",
        "account_uuid": "u-1",
        "participant_session_id": "555",
    }
    assert res.headers["cache-control"] == "no-store"
    assert "LTI-ACCESS-SECRET" not in " ".join(r.getMessage() for r in caplog.records)
    assert not any("/take" in c or "/submit" in c or "participant_sessions" in c for c in world.calls)  # 受験の開始・提出には触れない


@pytest.mark.parametrize("kind,aid", [("classic", "assignment:10"), (None, "assignment:10"), ("new", "quiz:5")])
def test_起動情報はNew_Quizzesの課題だけ(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch, kind: str | None, aid: str
) -> None:
    monkeypatch.setattr(quiz, "get_settings", lambda: settings(quiz_in_app_enabled=True, quiz_in_app_admin_only=False))
    uid = register_friend(client)
    setup(db, uid, aid=aid, kind=kind)
    assert client.post(f"/api/assignments/{aid}/quiz-launch").status_code == 404


def test_起動情報_ロック中は409_起動の失敗は502(
    client: TestClient, db: Session, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(quiz, "get_settings", lambda: settings(quiz_in_app_enabled=True, quiz_in_app_admin_only=False))
    uid = register_friend(client)
    setup(db, uid)
    world.launch_status = 403
    assert client.post("/api/assignments/assignment:10/quiz-launch").status_code == 409
    world.launch_status = 200
    world.native_status = 500
    assert client.post("/api/assignments/assignment:10/quiz-launch").status_code == 502


def test_起動情報_連携がなければ400(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quiz, "get_settings", lambda: settings(quiz_in_app_enabled=True, quiz_in_app_admin_only=False))
    uid = register_friend(client)
    setup(db, uid, linked=False)
    assert client.post("/api/assignments/assignment:10/quiz-launch").status_code == 400


def test_起動情報_選んでいないコースは404(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quiz, "get_settings", lambda: settings(quiz_in_app_enabled=True, quiz_in_app_admin_only=False))
    uid = register_friend(client)
    setup(db, uid, selected=False)
    assert client.post("/api/assignments/assignment:10/quiz-launch").status_code == 404


# --- アプリ内で受けられる範囲（v1） ---


def _info(**over: Any) -> dict:
    base = {"kind": "new", "available": True, "time_limit_seconds": None, "access_code_required": False, "ip_restricted": False,
            "multiple_session_detection": False, "one_at_a_time": False, "allow_backtracking": True}
    base.update(over)
    return base


def test_アプリ内で受けられるのは_実測した設定だけ() -> None:
    assert new_quizzes.in_app_support(_info()) == (True, None)
    assert new_quizzes.in_app_support(_info(one_at_a_time=True, allow_backtracking=True)) == (True, None)
    for over in [
        {"time_limit_seconds": 1800},
        {"access_code_required": True},
        {"access_code_required": None},
        {"ip_restricted": True},
        {"ip_restricted": None},
        {"multiple_session_detection": True},
        {"multiple_session_detection": None},
        {"one_at_a_time": True, "allow_backtracking": False},
        {"one_at_a_time": True, "allow_backtracking": None},
        {"kind": "classic"},
    ]:
        ok, reason = new_quizzes.in_app_support(_info(**over))
        assert ok is False and reason, over
    assert new_quizzes.in_app_support(_info(available=False)) == (False, None)


def test_条件にin_appが付く_機能が無効なら付かない(client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    uid = register_friend(client)
    setup(db, uid)
    off = client.get("/api/assignments/assignment:10/quiz-info").json()
    assert off["in_app"] is False and off["in_app_reason"] is None
    quiz._info_cache.clear()
    monkeypatch.setattr(quiz, "get_settings", lambda: settings(quiz_in_app_enabled=True, quiz_in_app_admin_only=False))
    on = client.get("/api/assignments/assignment:10/quiz-info").json()
    assert on["in_app"] is True and on["in_app_reason"] is None


# --- 運用者だけに開く（試験が済むまで） ---


def test_運用者限定の間は_運用者だけが起動できる_ふつうのメンバーは404(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(quiz, "get_settings", lambda: settings(quiz_in_app_enabled=True))  # admin_only は既定の true
    admin_id = register(client, "運用者")  # 最初に登録した人が運用者
    setup(db, admin_id)
    assert client.post("/api/assignments/assignment:10/quiz-launch").status_code == 200
    assert client.get("/api/assignments/assignment:10/quiz-info").json()["in_app"] is True

    client.cookies.clear()
    friend_id = register(client, "友人")
    setup(db, friend_id, linked=False)  # 許可されていれば「連携がない」の400になるので、404なら運用者限定で止まっている
    assert client.post("/api/assignments/assignment:10/quiz-launch").status_code == 404
    quiz._info_cache.clear()
    res = client.get("/api/assignments/assignment:10/quiz-info")
    assert res.status_code == 200 and res.json()["in_app"] is False


def test_別の利用者の提出物URLは課題共通URLで開く(client,db,world):
    uid=register(client)
    setup(db,uid,html_url=BASE+'/courses/1/assignments/10/submissions/999?preview=1')
    response=client.post('/api/assignments/assignment:10/canvas-open')
    assert response.status_code==200
    assert world.return_to==[BASE+'/courses/1/assignments/10']
    detail=client.get('/api/assignments/assignment:10')
    assert detail.status_code==200 and detail.json()['html_url']==BASE+'/courses/1/assignments/10'


def test_公開前の条件は短く覚え_公開後はすぐ受けられるようになる(client: TestClient, db: Session, world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    uid = register(client)
    setup(db, uid, aid="quiz:5", kind="classic")
    clock = [1000.0]
    monkeypatch.setattr(quiz.time, "monotonic", lambda: clock[0])
    world.classic["locked_for_user"] = True
    url = "/api/assignments/quiz:5/quiz-info"
    assert client.get(url).json()["reason"] == "locked"
    world.classic["locked_for_user"] = False
    clock[0] += quiz.INFO_FAIL_TTL_SEC + 1
    assert client.get(url).json()["reason"] is None
    # 公開後の条件は1分覚える
    n = len(world.calls)
    clock[0] += 59
    assert client.get(url).status_code == 200 and len(world.calls) == n
    clock[0] += 1
    assert client.get(url).status_code == 200 and len(world.calls) > n


# 状態、上限、完了数、採点済み、端末で保存する種類
STATES = [
    ("future", 2, 0, False, "beforeUnlock"),
    ("locked", 2, 0, False, "locked"),
    ("open", 2, 0, False, "none"),
    ("taking", 2, 0, False, "none"),
    ("retry", 2, 1, True, "none"),
    ("unlimited", -1, 1, True, "none"),
    ("final", 1, 1, True, "finalScore"),
    ("pending", 1, 1, False, "none"),
    ("late", 2, 1, True, "none"),
    ("closed", 2, 1, True, "finalScore"),
    ("undated", 2, 0, False, "none"),
    ("disconnected", 2, 0, False, "none"),
    ("error", 2, 0, False, "none"),
]


@pytest.mark.parametrize("kind", ["new", "classic"])
@pytest.mark.parametrize("state,limit,done,graded,cache", STATES)
def test_quiz_matrix(client, db, world, monkeypatch, kind, state, limit, done, graded, cache):
    from pathlib import Path

    uid = register_friend(client)
    aid = "quiz:5" if kind == "classic" else "assignment:10"
    setup(db, uid, aid=aid, kind=kind)
    past, future = "2026-01-01T00:00:00Z", "2099-01-01T00:00:00Z"
    due = None if state == "undated" else past if state in ("late", "closed") else future
    unlock = future if state == "future" else None
    dates = dict(due_at=due, unlock_at=unlock, lock_at=past if state == "closed" else None)
    row = db.get(Assignment, aid)
    row.unlock_at = datetime.fromisoformat(unlock) if unlock else None
    row.due_at = datetime.fromisoformat(due) if due else None
    db.flush()
    locked = state in ("future", "locked")
    taking = state == "taking"
    remaining = None if limit == -1 else limit - done
    world.participant_params = dates
    world.qs["due_at"] = due
    world.ps = ps_payload(max_attempts=limit, completed_attempt_count=done,
                          multiple_attempts={"enabled": True, "is_attempt_limited": limit != -1},
                          participant_session={"status": "started" if taking else "graded" if graded else "submitted" if done else "untaken"})
    if locked:
        world.launch_status = 403
    world.classic.update(**dates, allowed_attempts=limit, locked_for_user=locked)
    world.classic_submission = (dict(attempt=1, attempts_left=remaining,
                                     workflow_state="untaken" if taking else "complete") if taking or done else None)
    canvas = world.canvas

    def respond(request):
        if state == "disconnected":
            return httpx.Response(401, json={})
        if state == "error":
            return httpx.Response(422, json={})
        if request.url.path.endswith("/submissions/self"):
            return httpx.Response(200, json=dict(workflow_state="graded" if graded else "submitted" if done else "unsubmitted",
                                                 submitted_at=past if done else None, attempt=done or None,
                                                 posted_at=past if graded else None, score=0 if graded else None))
        return canvas(request)

    monkeypatch.setattr(world, "canvas", respond)
    url = f"/api/assignments/{aid}"
    if state == "disconnected":
        assert client.get(url + "/quiz-info").status_code == 400
        assert db.get(CanvasLink, uid).status == "invalid"
    info = client.get(url + "/quiz-info").json()
    response = client.get(url + "/my-submission")
    synced = client.get("/api/ios/sync").json()["assignments"]
    assert [(a["id"], a["quiz_version"]) for a in synced] == [(aid, 0)]
    assert info["kind"] == kind
    assert response.status_code == (502 if state == "error" else 200)
    sub = None if state == "error" else response.json()
    if sub:
        assert sub["graded"] is graded
        assert sub["available"] == (state != "disconnected")
    if state in ("disconnected", "error"):
        assert not info["available"]
        assert info["reason"] == ("no_token" if state == "disconnected" else "unavailable")
    elif locked:
        assert info["reason"] == "locked"
    else:
        assert info["available"] and info["attempts"]["remaining"] == remaining
        assert info["attempts"]["unlimited"] == (limit == -1)
        assert bool(info["due_at"]) == bool(due)
    fixture = Path(__file__).resolve().parents[2] / "ios/Packages/KadaiCore/Tests/KadaiCoreTests/Fixtures/quiz-states.json"
    data = dict(state=state, cache=cache, unlock_at=synced[0]["unlock_at"], info=info, submission=sub)
    cases = json.loads(fixture.read_text(encoding="utf8"))
    assert [r for r in cases if r["state"] == state and r["info"]["kind"] == kind] == [data]


@pytest.mark.parametrize("kind", ["new", "classic"])
def test_quiz_matrix_revision(client, db, world, kind):
    from app.jobs.member_sync import _quiz_changes

    classic = kind == "classic"
    aid = "quiz:5" if classic else "assignment:10"
    setup(db, register_friend(client), aid=aid, kind=kind)
    row = db.get(Assignment, aid)
    item = {"id": 10, "quiz_id": 5 if classic else None, "allowed_attempts": 1}
    world.classic.update(id=5, allowed_attempts=1, time_limit=None)
    world.classic_submission = None
    world.participant_params = {}
    world.qs["due_at"] = None
    world.ps["completed_attempt_count"] = 0
    url = f"/api/assignments/{aid}/quiz-info"

    def watch():
        changed = _quiz_changes([row], [item], [world.classic] if classic else [])
        db.flush()
        return changed

    assert watch() == []
    previous = client.get(url).json()
    for version, (key, value) in enumerate([
        ("time_limit", 12), ("allowed_attempts", 3),
        ("due_at", "2099-02-01T00:00:00Z"), ("unlock_at", "2099-01-01T00:00:00Z"),
    ], 1):
        if not classic or key != "time_limit":
            item[key] = value
        world.classic[key] = value
        if key == "time_limit":
            world.qs = quiz_session(has_time_limit=True, session_time_limit_in_seconds=720)
            world.qs["due_at"] = None
        elif key == "allowed_attempts":
            world.ps["max_attempts"] = value
        else:
            world.participant_params[key] = value
        assert watch() == [aid]
        assert watch() == []
        assert client.get("/api/ios/sync").json()["assignments"][0]["quiz_version"] == version
        calls = len(world.calls)
        current = client.get(url).json()
        assert len(world.calls) > calls and current != previous
        assert current["time_limit_seconds"] == 720
        if version >= 2:
            assert current["attempts"]["max"] == 3
        if key.endswith("_at"):
            assert current[key] == value
        calls = len(world.calls)
        assert client.get(url).json() == current and len(world.calls) == calls
        previous = current

    if not classic:
        # 制限時間を返さない一覧でも更新日時の変化を検知する。
        item.pop("time_limit")
        watch()
        before = row.quiz_version
        item["updated_at"] = "2026-02-01T00:00:00Z"
        assert watch() == [aid]
        assert row.quiz_version == before + 1


def test_共通授業の選択だけでは回答に触れない(client, db, world, monkeypatch):
    from app.api import quiz
    from types import SimpleNamespace
    uid = register_friend(client)
    setup(db, uid)
    monkeypatch.setattr(quiz, "get_settings", lambda: SimpleNamespace(
        quiz_sharing_enabled=True, quiz_answer_sharing_enabled=True))
    path = "/api/assignments/assignment:10/"
    for suffix in ("quiz-answers", "quiz-responses", "quiz-responses/detail"):
        assert client.get(path + suffix).status_code == 403
    assert client.post(path + "quiz-answers/refresh").status_code == 403
