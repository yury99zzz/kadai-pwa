import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.jobs import quiz_auto as auto
from app.models import Assignment, Course, QuizAutoAttempt, QuizResultSnapshot, User, UserCourse


@pytest.mark.parametrize("case", ["ok", "stale", "submitted", "started", "changed", "disabled", "saved", "unknown", "timed", "conflict"])
def test_auto(db, session_factory, monkeypatch, case):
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
    monkeypatch.setattr(auto, "run_quiz_results_job", AsyncMock(return_value={
        "answers": [ans], "all_correct_detected": case != "stale", "conflicts": 0}))
    monkeypatch.setattr(auto, "_own_token", lambda *_: ("token", None))
    monkeypatch.setattr(auto, "send_to_user", lambda *a, **kw: None)
    monkeypatch.setattr(auto.nq, "launch_new_quizzes", AsyncMock(return_value=dict(
        lti_origin="https://lti.instructure.com", participant_session_id="1", access_token="x", account_uuid="xx")))
    client = SimpleNamespace(fetch_my_submission=AsyncMock(return_value={
        "workflow_state": "submitted" if case == "submitted" else "unsubmitted"}))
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

    asyncio.run(run())
    attempt = db.get(QuizAutoAttempt, key)
    if case in ("stale", "submitted", "started", "timed", "conflict"):
        assert not attempt and all(method == "GET" for method, _ in calls)
    else:
        assert attempt.status == {"ok": "submitted", "unknown": "unknown"}.get(case, "stopped")
    assert sum(path.endswith("/submit") for _, path in calls) == int(case in ("ok", "unknown"))
