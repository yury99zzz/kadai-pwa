import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.jobs import quiz_auto as auto
from app.models import Assignment, Course, QuizAutoAttempt, QuizResultSnapshot, User, UserCourse


@pytest.mark.parametrize("case", ["ok", "delayed", "stale", "submitted", "started", "changed", "disabled", "saved", "unknown", "timed", "conflict"])
def test_auto(db, session_factory, monkeypatch, caplog, case):
    caplog.set_level("INFO", logger=auto.__name__)
    now = datetime.now(timezone.utc)
    key = (1, "assignment:8")
    settings = SimpleNamespace(quiz_in_app_admin_only=False)
    db.add_all([User(id=1, display_name="me"), User(id=2, display_name="source", is_admin=True),
                Course(id=7, name="course")])
    db.commit()
    user = db.get(User, 1)
    assert not user.quiz_auto_submit
    user.quiz_auto_submit = True
    db.add(UserCourse(user_id=1, course_id=7))
    db.add(Assignment(id=key[1], course_id=7, title="test", type="assignment",
                      quiz_kind="new", due_at=now + timedelta(days=1)))
    db.commit()
    row = {"position": 1, "item": {"id": "3", "interaction_type": {"slug": "true-false"}}}
    ans = {"identity": auto.identity(row["item"], row), "response": False, "lines": []}
    payload = [ans, dict(ans, response=True)] if case == "conflict" else [ans]
    db.add(QuizResultSnapshot(user_id=2, assignment_id=key[1], checked_at=now, all_correct=True,
                              payload=json.dumps(payload), status="available"))
    db.commit()

    async def reread(*_, **__):  # 本物と同じく、読み直した結果の時刻を新しくする
        snapshot = db.get(QuizResultSnapshot, (2, key[1]))
        snapshot.checked_at = datetime.now(timezone.utc)
        db.commit()
        return {"answers": [ans], "all_correct_detected": case != "stale", "conflicts": 0}

    monkeypatch.setattr(auto, "run_quiz_results_job", reread)
    monkeypatch.setattr(auto, "_own_token", lambda *_: ("token", None))
    notices = []
    monkeypatch.setattr(auto, "send_to_user", lambda *a, **kw: notices.append(kw["title"]))
    monkeypatch.setattr(auto.nq, "launch_new_quizzes", AsyncMock(return_value=dict(
        lti_origin="https://lti.instructure.com", participant_session_id="1", access_token="x", account_uuid="xx")))
    pending = {"workflow_state": "unsubmitted"}
    graded = {"workflow_state": "graded", "submitted_at": now.isoformat()}
    client = SimpleNamespace(fetch_my_submission=AsyncMock(side_effect=[
        graded if case == "submitted" else pending,
        graded if case in ("ok", "submitted") else pending,
        TimeoutError(), graded if case == "delayed" else pending]))
    calls = []

    def handle(req):
        path = req.url.path
        calls.append((req.method, path))
        data = {}
        if "/participant_sessions/" in path:
            data = dict(host="https://api.instructure.com", quiz_api_quiz_session_id=8, token="x",
                        participant_session={"status": "in_progress" if case == "started" else "pending"},
                        completed_attempt_count=0, max_attempts=1)
        elif path.endswith("/session_items"):
            data = [row] if case != "changed" else [dict(row, item=dict(row["item"], item_body="changed"))]
        elif path.endswith("/resume_data"):
            if case == "disabled":
                user.quiz_auto_submit = False
                db.commit()
            data = [{"user_response": {"value": False}}] if case == "saved" else []
        elif path.endswith("/submit"):
            assert json.loads(req.content)["session_item_responses"][0]["userResponse"]["value"] is False
            if case == "unknown":
                return httpx.Response(500)
        else:
            data = dict(status="in_progress" if any(m == "PATCH" for m, _ in calls) else "pending",
                        quiz=dict(has_time_limit=case == "timed", filter_ip_address=False,
                                  detect_multiple_sessions=False, require_student_access_code=False, quiz_entries_count=1))
        return httpx.Response(200, json=data)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            for _ in range(2):
                initial = auto.context(session_factory, settings, key)
                if initial:
                    await auto.execute(session_factory, settings, key, http, client, initial)

        if case in ("delayed", "unknown"):
            assert not notices
            assert db.get(QuizAutoAttempt, key).status == "verifying"
            assert not auto.context(session_factory, settings, key)
            await auto.confirm(session_factory, key, client, 7, now=now + timedelta(minutes=1))
            assert not notices
            await auto.confirm(session_factory, key, client, 7, now=now + timedelta(minutes=5))
            auto.record(session_factory, key, "unknown")
            db.expire_all()
            assert len(notices) == 1
            assert ("自動提出しました" in notices[0]) == (case == "delayed")

    asyncio.run(run())
    attempt = db.get(QuizAutoAttempt, key)
    if case in ("stale", "submitted", "started", "timed", "conflict"):
        assert not attempt and all(method == "GET" for method, _ in calls)
    else:
        assert attempt.status == {"ok": "submitted", "delayed": "submitted", "unknown": "unknown"}.get(case, "stopped")
    sent = case in ("ok", "delayed", "unknown")
    assert sum(path.endswith("/submit") for _, path in calls) == int(sent)
    assert caplog.text.count("sources=[source(id=2) 1/1問") == int(sent)
    assert ("status=submitted" in caplog.text) == (case in ("ok", "delayed"))


def test_sources_are_matched_by_the_answers_used(db, session_factory, caplog):
    caplog.set_level("INFO", logger=auto.__name__)
    now = datetime(2026, 12, 25, 2, 0, tzinfo=timezone.utc)
    aid = "assignment:8"
    rows = [{"position": n, "item": {"id": str(n), "interaction_type": {"slug": "true-false"}}} for n in (1, 2)]

    def ans(row, response):
        return {"identity": auto.identity(row["item"], row), "response": response, "lines": []}

    db.add(Course(id=7, name="course"))
    db.add_all([User(id=n, display_name=name, is_admin=True) for n, name in
                [(2, "あと"), (3, "さき\nの人"), (4, "ちがう答え"), (5, "読み直せず")]])
    db.commit()
    db.add(Assignment(id=aid, course_id=7, title="test", type="assignment", quiz_kind="new"))
    db.commit()
    both = [ans(rows[0], True), ans(rows[1], False)]
    for uid, minutes, checked, payload in [
            (2, 5, now, both), (3, 1, now, both[:1] + [ans(rows[1], None)]),
            (4, 0, now, [ans(rows[0], False)]), (5, 0, now - timedelta(minutes=1), both)]:
        db.add(QuizResultSnapshot(user_id=uid, assignment_id=aid, status="available", checked_at=checked,
                                  submitted_at=now + timedelta(minutes=minutes), payload=json.dumps(payload)))
    db.commit()
    sources = auto.answer_sources(session_factory, aid, now)
    entries = [{"position": 1, "userResponse": {"value": True}}, {"position": 2, "userResponse": {"value": False}}]
    auto.log_sources((1, aid), sources, rows, entries)
    assert "sources=[さき の人(id=3) 1/2問 12/25 11:01:00提出、あと(id=2) 2/2問 12/25 11:05:00提出]" in caplog.text


def test_source_log_failure_does_not_stop_submission(caplog):
    def broken():
        raise RuntimeError("secret")

    assert auto.answer_sources(broken, "assignment:8", datetime.now(timezone.utc)) == []
    auto.log_sources((1, "assignment:8"), [], [{}], [{}])
    assert "正答の元の確認に失敗" in caplog.text and "正答の元の記録に失敗" in caplog.text
    assert "secret" not in caplog.text


def test_signed_images():
    src = 'https://inst-fs-sin-prod.inscloudgate.net/files/abc/image-7.png?token='
    def item(url):
        return {"position": 1, "item": {"id": "3", "interaction_type": {"slug": "true-false"},
                                       "item_body": f'<p><img src="{url}"></p>'}}

    def answer(url, response=False):
        row = item(url)
        return {"identity": auto.identity(row["item"], row), "response": response}

    data = {"all_correct_detected": True, "conflicts": 0, "answers": [answer(src+"a"), answer(src+"b")]}
    answers = auto.verified(data)
    assert len(answers) == 1
    assert auto.match(auto.stable_items([item(src+"c")]), 1, answers)[0]["userResponse"]["value"] is False
    assert auto.stable_items([item(src+"d")]) == auto.stable_items([item(src+"e")])
    for other in [src.replace("abc", "def"), src.replace("image-7", "image-8"),
                  src.replace("inscloudgate", "another"), src+"b&version=1"]:
        with pytest.raises(ValueError):
            auto.match(auto.stable_items([item(other+"x")]), 1, answers)
    data["answers"].append(answer(src+"c", True))
    assert auto.verified(data) == []


SETTINGS = SimpleNamespace(quiz_in_app_admin_only=False, quiz_sharing_enabled=True, quiz_in_app_enabled=True,
                           canvas_base_url_clean="https://nu.instructure.com")


def seed(db, now):
    db.add_all([User(id=1, display_name="me", quiz_auto_submit=True), User(id=2, display_name="source", is_admin=True),
                Course(id=7, name="course")])
    db.commit()
    db.add(UserCourse(user_id=1, course_id=7))
    db.add(Assignment(id="assignment:8", course_id=7, title="test", type="assignment", quiz_kind="new",
                      due_at=now + timedelta(days=5)))
    db.commit()
    row = {"position": 1, "item": {"id": "3", "interaction_type": {"slug": "true-false"}}}
    db.add(QuizResultSnapshot(user_id=2, assignment_id="assignment:8", checked_at=now, all_correct=True, status="available",
                              payload=json.dumps([{"identity": auto.identity(row["item"], row), "response": False, "lines": []}])))
    db.commit()


def test_restart_during_start_is_stopped_and_told_once(db, session_factory, monkeypatch):
    now = datetime.now(timezone.utc)
    seed(db, now)
    key = (1, "assignment:8")
    db.add(QuizAutoAttempt(user_id=1, assignment_id=key[1], status="starting", created_at=now))
    db.commit()
    notices = []
    monkeypatch.setattr(auto, "send_to_user", lambda *a, **kw: notices.append(kw["title"]))
    auto.stop_abandoned(session_factory, now=now + timedelta(minutes=2))  # まだ動いているかもしれない
    db.expire_all()
    assert db.get(QuizAutoAttempt, key).status == "starting" and not notices
    for _ in range(2):
        auto.stop_abandoned(session_factory, now=now + timedelta(minutes=4))
    db.expire_all()
    assert db.get(QuizAutoAttempt, key).status == "stopped"
    assert notices == ["自動提出を停止しました。受験状況を確認してください"]


def test_abandoned_check_leaves_submissions_being_confirmed(db, session_factory, monkeypatch):
    now = datetime.now(timezone.utc)
    seed(db, now)
    db.add(QuizAutoAttempt(user_id=1, assignment_id="assignment:8", status="verifying", created_at=now - timedelta(hours=1)))
    db.commit()
    monkeypatch.setattr(auto, "send_to_user", lambda *a, **kw: pytest.fail("通知しない"))
    auto.stop_abandoned(session_factory, now=now)
    db.expire_all()
    assert db.get(QuizAutoAttempt, (1, "assignment:8")).status == "verifying"


@pytest.mark.parametrize("result,calls", [(False, 1), (None, 3), (RuntimeError(), 1)])
def test_out_of_scope_and_errors_wait_longer_but_others_do_not(db, session_factory, monkeypatch, result, calls):
    seed(db, datetime.now(timezone.utc))
    monkeypatch.setattr(auto, "_retry", {})
    monkeypatch.setattr(auto, "_own_token", lambda *_: ("token", None))
    execute = AsyncMock(side_effect=result) if isinstance(result, Exception) else AsyncMock(return_value=result)
    monkeypatch.setattr(auto, "execute", execute)
    for _ in range(3):
        asyncio.run(auto.run_auto(session_factory, SETTINGS))
    assert execute.await_count == calls
    if result is not None:  # 待ち時間が過ぎれば、もう一度確かめて、次はもっと空ける
        key = (1, "assignment:8")
        auto._retry[key] = (datetime.now(timezone.utc), 1)
        asyncio.run(auto.run_auto(session_factory, SETTINGS))
        assert execute.await_count == calls + 1 and auto._retry[key][1] == 2


def test_retry_delay_doubles_and_shrinks_near_the_deadline():
    now = datetime.now(timezone.utc)
    far = now + timedelta(days=5)
    assert [auto.retry_delay(n, now, far) // timedelta(minutes=1) for n in (0, 1, 2, 4, 5, 99)] == [1, 2, 4, 16, 30, 30]
    assert auto.retry_delay(99, now, now + timedelta(minutes=10)) == timedelta(minutes=5)
    assert auto.retry_delay(99, now, now - timedelta(minutes=1)) == timedelta(0)
