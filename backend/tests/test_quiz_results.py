import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.api import quiz
from app.api.deps import get_current_user
from app.canvas.client import CanvasClient, CanvasRateLimited, CanvasError
from app.canvas.quiz_results import ResultReader
from app.canvas.token_crypto import encrypt_token
from app.config import Settings
from app.db import get_db
from app.jobs.quiz_results import run_quiz_results_job, notify_quiz_answers, store_result
from app.main import app
from app.models import (Assignment, CanvasLink, Course, User, UserCourse,
                        QuizResultSnapshot, QuizMonitorState, QuizAnswerNotice)
from app.quiz_answers import extract_answers, shared_catalog, identity

NOW = datetime(2026, 12, 1, 4, tzinfo=timezone.utc)
KEY = Fernet.generate_key().decode()
BASE = "https://nu.instructure.com"
LTI = "https://nu.quiz-lti.instructure.com"
HOST = "https://nu.quiz-api.instructure.com"


def item(slug="choice", position=1):
    return {"position": position, "item": {"id": "q1", "item_body": "Question?", "interaction_type": {"slug": slug},
        "interaction_data": {"choices": [{"id": "a", "item_body": "A"}, {"id": "b", "item_body": "B"}]}}}


def result(correct=False, position=1):
    return {"position": position, "scored_data": {"correct": correct, "value": {
        "a": {"result_score": 0, "user_responded": not correct},
        "b": {"result_score": 1, "user_responded": correct}}}}


def test_extract_wrong_answer_returns_published_correct_choice_only():
    answers, all_correct = extract_answers([item()], [result()])
    assert not all_correct
    assert answers[0]["response"] == "b"
    assert answers[0]["lines"] == [{"label": "", "answers": ["B"]}]
    assert "user_responded" not in json.dumps(answers)


def test_partial_credit_and_missing_results_are_not_all_correct():
    assert extract_answers([item(), item(position=2)], [result(True)])[1] is False
    answers, full = extract_answers([item("multi-answer")], [result(False)])
    assert not full and answers[0]["response"] is None
    assert extract_answers([item()], [result(True)])[1] is True
    assert extract_answers([], [result(True)])[1] is False


def test_fill_blank_extracts_wrong_and_right_selections():
    q = item("rich-fill-blank")
    q["item"]["interaction_data"] = {"blanks": [{"id": "blank", "answer_type": "dropdown",
        "choices": [{"id": "c", "item_body": "C"}, {"id": "f", "item_body": "F"}]}]}
    r = {"position": 1, "scored_data": {"correct": False, "value": {"blank": {"correct": False,
        "value": {"c": {"user_responded": True, "result_score": 0}, "f": {"result_score": 1}}}}}}
    answer = extract_answers([q], [r])[0][0]
    assert answer["response"] == [{"id": "blank", "value": "f", "type": "Text"}]


def test_identity_ignores_choice_order_but_not_changed_content():
    q = item()["item"]
    before = identity(q)
    q["interaction_data"]["choices"].reverse()
    assert identity(q) == before
    q["item_body"] = "Different question?"
    assert identity(q) != before


@pytest.fixture
def setup(db):
    users = [User(display_name=f"private-name-{i}", is_admin=(i == 0), quiet_start=0, quiet_end=0) for i in range(3)]
    db.add_all(users)
    db.add(Course(id=1, name="Course"))
    db.flush()
    db.add(Assignment(id="assignment:10", course_id=1, title="Quiz", type="assignment", quiz_kind="new"))
    db.flush()
    for u in users:
        db.add(UserCourse(user_id=u.id, course_id=1))
        db.add(CanvasLink(user_id=u.id, canvas_user_id=u.id+100, token_enc=encrypt_token(f"token-{u.id}", KEY), status="ok"))
    db.commit()
    return users


def settings():
    return Settings(quiz_sharing_enabled=True, canvas_token_key=KEY, canvas_base_url=BASE, canvas_token="")


def save(factory, uid, correct=True, now=NOW):
    answers, full = extract_answers([item()], [result(correct)])
    store_result(factory, uid, "assignment:10", {"status": "available", "answers": answers, "all_correct": full}, now)


def test_catalog_conflicts_stale_and_revoked_results(db, setup, session_factory):
    save(session_factory, setup[0].id)
    save(session_factory, setup[1].id)
    assert len(shared_catalog(db, "assignment:10", NOW)["answers"]) == 1
    row = db.get(QuizResultSnapshot, (setup[1].id, "assignment:10"))
    data = json.loads(row.payload);data[0]["response"] = "a";row.payload = json.dumps(data);db.commit()
    assert shared_catalog(db, "assignment:10", NOW)["conflicts"] == 1
    assert not shared_catalog(db, "assignment:10", NOW)["answers"]
    store_result(session_factory, setup[1].id, "assignment:10", {"status": "restricted"}, NOW)
    db.expire_all()
    assert len(shared_catalog(db, "assignment:10", NOW)["answers"]) == 1
    assert not shared_catalog(db, "assignment:10", NOW + timedelta(minutes=11))["answers"]


def test_monitor_checks_every_member_and_never_reads_unsubmitted_result(db, setup, session_factory):
    called, read = [], []
    class Client:
        def __init__(self, base, token): self.token = token
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def fetch_my_submission(self, cid, aid):
            called.append(self.token)
            if self.token == f"token-{setup[2].id}": return {"workflow_state": "unsubmitted"}
            return {"workflow_state": "graded", "submitted_at": "2026-12-01T01:00:00Z"}
    class Reader:
        async def read(self, client, cid, aid, token, *, attempt=None):
            read.append(token)
            return {"status": "available", "answers": extract_answers([item()], [result(True)])[0], "all_correct": True}
    asyncio.run(run_quiz_results_job(session_factory, now=NOW, settings=settings(), client_factory=Client, result_reader=Reader()))
    assert len(called) == 3 and len(read) == 2
    assert db.get(QuizResultSnapshot, (setup[2].id, "assignment:10")).status == "unsubmitted"
    assert db.get(QuizResultSnapshot, (setup[0].id, "assignment:10")).all_correct


def test_rate_limit_backs_off_member_but_continues_others(db, setup, session_factory):
    calls = []
    class Client:
        def __init__(self, base, token): self.token = token
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def fetch_my_submission(self, cid, aid):
            calls.append(self.token)
            if self.token == f"token-{setup[0].id}": raise CanvasRateLimited("limited")
            return {"workflow_state": "unsubmitted"}
    for time in [NOW, NOW + timedelta(seconds=30)]:
        asyncio.run(run_quiz_results_job(session_factory, now=time, settings=settings(), client_factory=Client))
    assert calls.count(f"token-{setup[0].id}") == 1
    assert calls.count(f"token-{setup[1].id}") == 2
    assert db.get(QuizMonitorState, setup[0].id).retry_after == NOW + timedelta(seconds=60)


def test_notice_once_per_recipient_and_failed_delivery_retries(db, setup, session_factory):
    save(session_factory, setup[0].id)
    calls = []
    fail = {setup[1].id}
    def sender(db, uid, **kwargs):
        calls.append((uid, kwargs))
        return (0 if uid in fail else 1), 0
    notify_quiz_answers(session_factory, now=NOW, settings=settings(), sender=sender)
    assert len(calls) == 3
    assert not db.get(QuizAnswerNotice, (setup[1].id, "assignment:10"))
    fail.clear()
    notify_quiz_answers(session_factory, now=NOW, settings=settings(), sender=sender)
    assert len(calls) == 4
    assert all("private-name" not in json.dumps(k) for _, k in calls)
    assert calls[0][1]["url"] == "/a/assignment%3A10/take?shared=1"


def test_shared_api_requires_selected_course_and_hides_source_user(db, setup, session_factory, monkeypatch):
    save(session_factory, setup[0].id, now=datetime.now(timezone.utc))
    monkeypatch.setattr(quiz, "get_settings", settings)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: setup[1]
    try:
        client = TestClient(app)
        res = client.get("/api/assignments/assignment:10/quiz-answers")
        assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
        assert "private-name" not in res.text and "user_id" not in res.text and "token" not in res.text
        db.delete(db.get(UserCourse, (setup[1].id, 1)));db.commit()
        assert client.get("/api/assignments/assignment:10/quiz-answers").status_code == 404
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("restricted", [False, True])
def test_result_reader_only_authentication_posts_and_result_gets(restricted):
    calls = []
    def handle(req):
        calls.append((req.method, req.url.path))
        p = req.url.path
        if p.endswith('/sessionless_launch'):
            if req.url.params.get('launch_type'): return httpx.Response(200, json={"url": BASE+'/launch'})
        if p == '/launch':
            return httpx.Response(200, text=json.dumps({"ACCOUNT_ID":"1","NEW_QUIZZES":{"params":{
                "backend_url":LTI,"tool_consumer_instance_guid":"g:x"},"signature":"secret"}}))
        if p == '/api/v1/jwts': return httpx.Response(200,json={"token":"secret"})
        if p == '/api/native/launch': return httpx.Response(200,json={"entry_path":{"resourceId":"p1"},"access_token":"secret","current_user":{"account_uuid":"a"}})
        if p.endswith('/p1/results'):
            return httpx.Response(200,json={"participant_session":{"view_permissions":{"result_view_restricted":restricted}},
                "host":HOST,"token":"secret","quiz_api_quiz_session_id":"q1"})
        if p.endswith('/quiz_sessions/q1'): return httpx.Response(200,json={"status":"graded","authoritative_result":{"id":"r1"}})
        if p.endswith('/session_items'): return httpx.Response(200,json=[item()])
        if p.endswith('/session_item_results'): return httpx.Response(200,json=[result()])
        raise AssertionError((req.method,p))
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as h:
            async with CanvasClient(BASE,'secret',client=h) as c:
                reader = ResultReader()
                output = await reader.read(c,1,10,'secret',attempt=(1, 'first'),http=h)
                await reader.read(c,1,10,'secret',attempt=(1, 'first'),http=h)
                await reader.read(c,1,10,'secret',attempt=(2, 'second'),http=h)
                return output
    output = asyncio.run(run())
    assert output['status'] == ('restricted' if restricted else 'available')
    assert all(method == 'GET' or (method == 'POST' and path in ('/api/v1/jwts','/api/native/launch')) for method,path in calls)
    assert not any('/take' in path or '/submit' in path for _,path in calls)
    assert calls.count(('POST', '/api/native/launch')) == 2  # 同じ受験は再利用、再受験なら更新
