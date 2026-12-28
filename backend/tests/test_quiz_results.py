import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.api import quiz
from app.api.deps import get_current_user
from app.canvas.client import CanvasClient, CanvasRateLimited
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
    assert answers[0]["response"] is None  # 公開された候補だけでは自動提出しない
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
    assert answer["response"] is None
    r["scored_data"]["correct"] = True
    r["scored_data"]["value"]["blank"]["correct"] = True
    r["scored_data"]["value"]["blank"]["value"]["c"]["user_responded"] = False
    r["scored_data"]["value"]["blank"]["value"]["f"]["user_responded"] = True
    assert extract_answers([q], [r])[0][0]["response"] == [{"id": "blank", "value": "f", "type": "Text"}]


def test_single_choice_partial_credit_never_becomes_automatic_answer():
    r = {"position": 1, "scored_data": {"correct": False, "value": {"a": {"result_score": 0.5, "user_responded": True}}}}
    answers, full = extract_answers([item()], [r])
    assert not full and answers[0]["response"] is None


def test_numeric_uses_actual_correct_response_preserving_precision():
    r = {"position": 1, "scored_data": {"correct": True, "value": {"user_response": "1.200", "correct_answer": 1.2}}}
    assert extract_answers([item('numeric')], [r])[0][0]['response'] == '1.200'
    r['scored_data']['correct'] = False
    assert extract_answers([item('numeric')], [r])[0][0]['response'] is None


def test_stimulus_and_response_settings_are_part_of_identity():
    q = item()
    a = identity(q['item'], {**q, 'stimulus': {'body': '10,20'}})
    b = identity(q['item'], {**q, 'stimulus': {'body': '5,10'}})
    assert a != b
    assert a['version'] == 2


def test_wrong_result_item_id_and_duplicate_positions_are_rejected():
    r = {**result(True), 'item_id': 'different-question'}
    assert extract_answers([item()], [r]) == ([], False)
    assert extract_answers([item(), item()], [result(True)]) == ([], False)


def test_identity_ignores_choice_order_but_not_changed_content():
    q = item()["item"]
    before = identity(q)
    q["interaction_data"]["choices"].reverse()
    assert identity(q) == before
    q["item_body"] = "Different question?"
    assert identity(q) != before


@pytest.fixture
def setup(db):
    users = [User(quiz_share_answers=True, quiz_data_consent=True, quiz_consent_version=1, quiz_consent_at=NOW, display_name=f"private-name-{i}", is_admin=(i == 0), quiet_start=0, quiet_end=0) for i in range(3)]
    db.add_all(users)
    db.add(Course(id=1, name="Course"))
    db.flush()
    db.add(Assignment(id="assignment:10", course_id=1, title="Quiz", type="assignment", quiz_kind="new"))
    db.flush()
    from app.models import CanvasLinkCourse
    for u in users:
        db.add(UserCourse(user_id=u.id, course_id=1))
        db.add(CanvasLink(user_id=u.id, canvas_user_id=u.id+100, token_enc=encrypt_token(f"token-{u.id}", KEY), status="ok"))
    db.flush()
    for u in users:
        db.add(CanvasLinkCourse(user_id=u.id, course_id=1))
    db.commit()
    return users


def settings():
    return Settings(quiz_sharing_enabled=True, canvas_token_key=KEY, canvas_base_url=BASE, canvas_token="")


def save(factory, uid, correct=True, now=NOW):
    answers, full = extract_answers([item()], [result(correct)])
    store_result(factory, uid, "assignment:10", {"status": "available", "answers": answers, "all_correct": full, "submitted_at": now.isoformat()}, now)


def test_answer_consent_blocks_collection_and_reuse(db, setup, session_factory):
    from app.jobs.quiz_results import plan
    user = setup[0]
    uid = user.id
    for choice in (None, False):
        user.quiz_data_consent = choice
        user.quiz_share_answers = choice is None  # 旧DBの既定オンも同意ではない
        db.commit()
        assert all(task[0] != uid for task in plan(session_factory, settings(), NOW))
        save(session_factory, uid)
        assert db.get(QuizResultSnapshot, (uid, "assignment:10")) is None
    user.quiz_data_consent = True
    db.commit()
    save(session_factory, uid)
    assert shared_catalog(db, "assignment:10", NOW)["answers"]
    user.quiz_consent_version = 0
    db.commit()
    assert not shared_catalog(db, "assignment:10", NOW)["answers"]
    assert all(task[0] != uid for task in plan(session_factory, settings(), NOW))
    user.quiz_consent_version = 1
    user.quiz_data_consent = False
    db.commit()
    assert not shared_catalog(db, "assignment:10", NOW)["answers"]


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
    # 全問正解の確定結果は監視を止めても期限切れにしない。
    assert shared_catalog(db, "assignment:10", NOW + timedelta(days=30))["all_correct_detected"]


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
    assert db.get(QuizResultSnapshot, (setup[0].id, "assignment:10")).submitted_at == datetime(2026,12,1,1,tzinfo=timezone.utc)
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


def test_confirmed_answer_beats_unverified_candidate_but_old_schema_is_ignored(db, setup, session_factory):
    save(session_factory, setup[0].id)
    save(session_factory, setup[1].id, correct=False)
    catalog = shared_catalog(db, 'assignment:10', NOW)
    assert catalog['conflicts'] == 0 and catalog['answers'][0]['response'] == 'b'
    row = db.get(QuizResultSnapshot, (setup[0].id, 'assignment:10'))
    payload = json.loads(row.payload); payload[0]['identity'].pop('version')
    row.payload = json.dumps(payload); db.commit()
    catalog = shared_catalog(db, 'assignment:10', NOW)
    assert not catalog['all_correct_detected'] and catalog['answers'][0]['response'] is None


def test_refresh_rechecks_canvas_and_excludes_old_results_on_failure(db, setup, session_factory):
    for u in setup:
        save(session_factory, u.id, now=NOW - timedelta(minutes=1))
    calls = []
    class Client:
        def __init__(self, base, token): self.token = token
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def fetch_my_submission(self, cid, aid):
            calls.append(self.token)
            raise CanvasRateLimited('limited')
    catalog = asyncio.run(run_quiz_results_job(session_factory, now=NOW, settings=settings(),
        client_factory=Client, assignment_id='assignment:10'))
    assert len(calls) == 3
    assert not catalog['answers'] and not catalog['all_correct_detected']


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


def test_refresh_api_checks_access_and_invokes_live_reader(db, setup, session_factory, monkeypatch):
    calls = []
    async def run(factory, **kwargs):
        calls.append(kwargs['assignment_id'])
        return {'answers': [], 'all_correct_detected': False, 'conflicts': 0, 'checked_at': None}
    monkeypatch.setattr(quiz, 'run_quiz_results_job', run)
    monkeypatch.setattr(quiz, 'get_settings', settings)
    quiz.quiz_refresh_limiter.reset()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: setup[1]
    try:
        client = TestClient(app)
        res = client.post('/api/assignments/assignment:10/quiz-answers/refresh')
        assert res.status_code == 200 and res.headers['cache-control'] == 'no-store'
        assert calls == ['assignment:10']
        db.delete(db.get(UserCourse, (setup[1].id, 1))); db.commit()
        assert client.post('/api/assignments/assignment:10/quiz-answers/refresh').status_code == 404
        assert len(calls) == 1
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("restricted", [False, True, "page", "items"])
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
            return httpx.Response(200,json={"participant_session":{"view_permissions":{"result_view_restricted":restricted is True,
                "can_see_results_page": restricted != "page", "can_see_results_items": restricted != "items"}},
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


def test_historical_completion_never_notifies_even_when_first_fetched_after_cutover(db,setup,session_factory):
    from app.jobs.quiz_results import ensure_notice_start
    assert ensure_notice_start(session_factory,now=NOW)==NOW
    answers,full=extract_answers([item()],[result(True)])
    later=NOW+timedelta(minutes=1)
    store_result(session_factory,setup[0].id,'assignment:10',{'status':'available','answers':answers,'all_correct':full,'submitted_at':(NOW-timedelta(days=7)).isoformat()},later)
    calls=[]
    notify_quiz_answers(session_factory,now=later,settings=settings(),sender=lambda *a,**k:calls.append(k) or (1,0))
    assert calls==[]
    assert shared_catalog(db,'assignment:10',later)['all_correct_detected']
    assert ensure_notice_start(session_factory,now=later)==NOW


def test_new_completion_after_cutover_notifies_once(db,setup,session_factory):
    from app.jobs.quiz_results import ensure_notice_start
    ensure_notice_start(session_factory,now=NOW-timedelta(minutes=1))
    save(session_factory,setup[0].id)
    calls=[]
    sender=lambda *a,**k:calls.append(k) or (1,0)
    notify_quiz_answers(session_factory,now=NOW,settings=settings(),sender=sender)
    notify_quiz_answers(session_factory,now=NOW+timedelta(seconds=30),settings=settings(),sender=sender)
    assert len(calls)==3


@pytest.mark.parametrize('submitted',[None,'2099-01-01T00:00:00Z'])
def test_unknown_or_future_submission_time_does_not_notify(db,setup,session_factory,submitted):
    answers,full=extract_answers([item()],[result(True)])
    store_result(session_factory,setup[0].id,'assignment:10',{'status':'available','answers':answers,'all_correct':full,'submitted_at':submitted},NOW)
    calls=[]
    notify_quiz_answers(session_factory,now=NOW,settings=settings(),sender=lambda *a,**k:calls.append(k) or (1,0))
    assert not calls


def test_old_full_score_cannot_unlock_notice_using_a_recent_incorrect_submission(db,setup,session_factory):
    from app.jobs.quiz_results import ensure_notice_start
    ensure_notice_start(session_factory,now=NOW)
    for u,correct,date in [(setup[0],True,NOW-timedelta(days=3)),(setup[1],False,NOW+timedelta(seconds=10))]:
        answers,full=extract_answers([item()],[result(correct)])
        store_result(session_factory,u.id,'assignment:10',{'status':'available','answers':answers,'all_correct':full,'submitted_at':date.isoformat()},NOW+timedelta(seconds=20))
    calls=[]
    notify_quiz_answers(session_factory,now=NOW+timedelta(seconds=20),settings=settings(),sender=lambda *a,**k:calls.append(k) or (1,0))
    assert not calls


def test_only_partial_results_expire_and_revoked_complete_sources_are_excluded(db, setup, session_factory):
    save(session_factory, setup[1].id, correct=False)
    assert not shared_catalog(db, "assignment:10", NOW + timedelta(minutes=11))["answers"]
    save(session_factory, setup[1].id)
    assert shared_catalog(db, "assignment:10", NOW + timedelta(days=30))["all_correct_detected"]
    db.get(CanvasLink, setup[1].id).status = "invalid"
    db.commit()
    assert not shared_catalog(db, "assignment:10", NOW)["all_correct_detected"]


def test_completed_quiz_is_skipped_globally_but_explicit_refresh_can_recheck(db, setup, session_factory):
    from app.jobs.quiz_results import plan
    save(session_factory, setup[1].id, now=NOW - timedelta(days=30))
    assert plan(session_factory, settings(), NOW) == []
    assert len(plan(session_factory, settings(), NOW, assignment_id="assignment:10")) == 3
    row = db.get(QuizResultSnapshot, (setup[1].id, "assignment:10"))
    payload = json.loads(row.payload)
    payload[0]["identity"]["version"] = 1
    row.payload = json.dumps(payload)
    db.commit()
    assert len(plan(session_factory, settings(), NOW)) == 3


def test_conflicting_complete_answers_do_not_stop_monitoring(db, setup, session_factory):
    from app.jobs.quiz_results import plan
    save(session_factory, setup[0].id)
    save(session_factory, setup[1].id)
    row = db.get(QuizResultSnapshot, (setup[1].id, "assignment:10"))
    payload = json.loads(row.payload);payload[0]["response"] = "a"
    row.payload = json.dumps(payload);db.commit()
    assert len(plan(session_factory, settings(), NOW)) == 3


@pytest.mark.parametrize("workers", [1, 3, 8])
def test_monitor_runs_users_concurrently_with_a_three_user_limit(db, setup, session_factory, workers):
    extra = User(quiz_share_answers=True, quiz_data_consent=True, quiz_consent_version=1, quiz_consent_at=NOW, display_name="parallel-extra")
    db.add(extra);db.flush()
    db.add(UserCourse(user_id=extra.id, course_id=1))
    db.add(CanvasLink(user_id=extra.id, canvas_user_id=extra.id+100, token_enc=encrypt_token("extra",KEY), status="ok"))
    db.commit()
    active = peak = count = 0
    class Client:
        def __init__(self, base, token): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def fetch_my_submission(self, cid, aid):
            nonlocal active, peak, count
            active += 1;count += 1;peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
            return {"workflow_state": "unsubmitted"}
    config = settings()
    config.canvas_request_concurrency = 4  # 通常枠が監視人数より少ない設定も検証する
    config.quiz_monitor_concurrency = workers
    asyncio.run(run_quiz_results_job(session_factory, now=NOW, settings=config, client_factory=Client))
    assert peak == min(workers, 3) and count == 4 and active == 0


def test_frozen_result_notification_retries_after_quiet_hours_without_refetch(db, setup, session_factory):
    from app.jobs.quiz_results import ensure_notice_start
    ensure_notice_start(session_factory, now=NOW - timedelta(minutes=1))
    save(session_factory, setup[1].id)
    calls = []
    def sender(db, uid, **kwargs): calls.append(uid);return 1, 0
    notify_quiz_answers(session_factory, now=NOW + timedelta(hours=2), settings=settings(), sender=sender)
    assert len(calls) == 3
    notify_quiz_answers(session_factory, now=NOW + timedelta(hours=3), settings=settings(), sender=sender)
    assert len(calls) == 3


@pytest.mark.parametrize("status", ["restricted", "no_answers"])
def test_uncertain_results_are_rechecked_after_ten_minutes_and_manual_refresh_can_bypass(db, setup, session_factory, status):
    from app.jobs.quiz_results import plan
    for u in setup:
        store_result(session_factory, u.id, "assignment:10", {"status": status, "monitor_reason": "results_hidden"}, NOW)
    assert plan(session_factory, settings(), NOW + timedelta(minutes=9)) == []
    assert len(plan(session_factory, settings(), NOW + timedelta(minutes=10))) == 3
    assert len(plan(session_factory, settings(), NOW + timedelta(minutes=1), assignment_id="assignment:10")) == 3
    row = db.get(QuizResultSnapshot, (setup[0].id, "assignment:10"))
    assert row.fail_count == 0 and row.monitor_reason == "results_hidden"


def test_excluded_results_are_skipped_until_explicit_refresh(db, setup, session_factory):
    from app.jobs.quiz_results import plan
    for u in setup:
        store_result(session_factory, u.id, "assignment:10", {"status": "excluded", "monitor_reason": "subjective_only"}, NOW)
    assert plan(session_factory, settings(), NOW + timedelta(days=30)) == []
    assert len(plan(session_factory, settings(), NOW, assignment_id="assignment:10")) == 3


def test_pending_results_stay_on_fast_monitoring_schedule(db, setup, session_factory):
    from app.jobs.quiz_results import plan
    for u in setup:
        store_result(session_factory, u.id, "assignment:10", {"status": "pending"}, NOW)
    assert len(plan(session_factory, settings(), NOW + timedelta(minutes=1))) == 3


def test_results_reappear_after_slow_recheck_and_clear_reason(db, setup, session_factory):
    uid = setup[1].id
    store_result(session_factory, uid, "assignment:10", {"status": "no_answers", "monitor_reason": "no_visible_answers"}, NOW)
    save(session_factory, uid, now=NOW + timedelta(minutes=10))
    db.expire_all()
    row = db.get(QuizResultSnapshot, (uid, "assignment:10"))
    assert row.monitor_reason is None and row.retry_after is None
    assert shared_catalog(db, "assignment:10", NOW + timedelta(minutes=10))["all_correct_detected"]


@pytest.mark.parametrize("mode,expected_status,reason", [
    ("survey", "excluded", "survey"),
    ("essay", "excluded", "subjective_only"),
    ("incomplete_essay", "no_answers", "no_visible_answers"),
    ("empty_key", "no_answers", "no_visible_answers"),
    ("mixed", "no_answers", "no_visible_answers"),
    ("pending", "pending", None),
])
def test_new_quiz_distinguishes_confirmed_exclusions_from_unknown_answers(monkeypatch, mode, expected_status, reason):
    from app.canvas import quiz_results as module
    calls = []
    async def launch(*args, **kwargs):
        return {"lti_origin": LTI, "participant_session_id": "p1", "access_token": "secret", "account_uuid": "a"}
    monkeypatch.setattr(module, "launch_new_quizzes", launch)
    q = item("essay" if mode in ("essay", "incomplete_essay", "mixed") else "choice")
    qs = [q, item(position=2)] if mode == "mixed" else [q]
    def handle(req):
        calls.append(req.url.path)
        p = req.url.path
        if p.endswith("/results"):
            return httpx.Response(200, json={"participant_session": {}, "host": HOST, "token": "secret", "quiz_api_quiz_session_id": "q1"})
        if p.endswith("/quiz_sessions/q1"):
            return httpx.Response(200, json={"status": "pending" if mode == "pending" else "graded", "quiz": {
                "quiz_type": "survey" if mode == "survey" else "graded_quiz", "quiz_entries_count": 2 if mode == "incomplete_essay" else len(qs)}, "authoritative_result": {"id": "r1"}})
        if p.endswith("/session_items"): return httpx.Response(200, json=qs)
        if p.endswith("/session_item_results"): return httpx.Response(200, json=[])
        raise AssertionError(p)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            return await ResultReader().read(object(), 1, 10, "secret", http=http)
    output = asyncio.run(run())
    assert output["status"] == expected_status
    assert output.get("monitor_reason") == reason
    if expected_status in ("excluded", "pending"):
        assert not any(p.endswith("/session_item_results") for p in calls)


def test_recheck_interval_is_spread_and_stable():
    from app.jobs.quiz_results import recheck_interval
    values = {recheck_interval(u, f"quiz:{n}") for u in range(1, 12) for n in range(5)}
    assert len(values) >= 10
    assert all(timedelta(minutes=20) <= v <= timedelta(minutes=40) for v in values)
    assert recheck_interval(3, "quiz:1") == recheck_interval(3, "quiz:1")


# 2026-12-11 実測（土質力学 第７回）の形：組み合わせ（整合）と、文字を入力する空欄（openEntry）
def matching_item(position=2):
    return {"position": position, "item": {"id": "m1", "item_body": "空欄に当てはまる語句", "interaction_type": {"slug": "matching"},
        "user_response_type": "HashOfTexts",
        "interaction_data": {"answers": ["減少", "増加"], "questions": [
            {"id": "41336", "item_body": "① 密度は（ア）する。"}, {"id": "61860", "item_body": "② 有効応力は（イ）する。"}]}}}


def matching_result(correct=True, second="減少", position=2):
    return {"position": position, "item_id": "m1", "scored_data": {"correct": correct, "value": [
        {"id": "41336", "result_score": 1, "user_responded": "増加", "value": "増加"},
        {"id": "61860", "result_score": 1 if correct else 0, "user_responded": second, "value": second}]}}


def open_item(position=3):
    return {"position": position, "item": {"id": "o1", "item_body": "語句を選べ", "interaction_type": {"slug": "rich-fill-blank"},
        "interaction_data": {"blanks": [{"id": "b1", "answer_type": "openEntry"}, {"id": "b2", "answer_type": "openEntry"}]}}}


def open_result(correct=True, position=3):
    return {"position": position, "item_id": "o1", "scored_data": {"correct": correct, "value": {
        "b2": {"correct": correct, "correct_answer": "⑥", "result_score": 1 if correct else 0, "user_response": "⑥" if correct else "⑦"},
        "b1": {"correct": True, "correct_answer": "①", "result_score": 1, "user_response": "①"}}}}


def test_matching_and_open_entry_answers_are_extracted_for_autofill():
    answers, full = extract_answers([matching_item(), open_item()], [matching_result(), open_result()])
    assert full is True
    m, o = answers
    assert m["response"] == {"41336": "増加", "61860": "減少"}
    assert [line["answers"] for line in m["lines"]] == [["増加"], ["減少"]]
    assert m["lines"][0]["label"].startswith("① 密度は")
    # 空欄の並びは問題の順（結果の辞書の順ではない）
    assert o["response"] == [{"id": "b1", "value": "①", "type": "Text"}, {"id": "b2", "value": "⑥", "type": "Text"}]
    assert o["lines"] == [{"label": "空欄1", "answers": ["①"]}, {"label": "空欄2", "answers": ["⑥"]}]
    assert "user_responded" not in json.dumps(answers, ensure_ascii=False)


def test_wrong_matching_and_open_entry_are_never_autofilled():
    answers, full = extract_answers([matching_item(), open_item()], [matching_result(False, "増加"), open_result(False)])
    assert full is False
    m, o = answers
    assert m["response"] is None and [line["answers"] for line in m["lines"]] == [["増加"]]  # 0点の組は出さない
    assert o["response"] is None
    assert o["lines"] == [{"label": "空欄1", "answers": ["①"]}, {"label": "空欄2", "answers": ["⑥"]}]  # Canvas の correct_answer


def test_all_correct_requires_every_question_to_yield_an_answer():
    # 正誤が true でも、正解を取り出せない形式が混ざっていれば全問正解として扱わない
    ordering = {"position": 2, "item": {"id": "z", "item_body": "並べ替え", "interaction_type": {"slug": "ordering"},
        "interaction_data": {"choices": {"a": {"id": "a", "item_body": "A"}}}}}
    assert extract_answers([item(), ordering], [result(True), {"position": 2, "scored_data": {"correct": True, "value": {"a": {}}}}])[1] is False
    assert extract_answers([item(), matching_item()], [result(True), matching_result()])[1] is True


@pytest.mark.parametrize("graded,score,unlimited,left,days,final", [
    (True, 0, False, 0, 1, True),
    (True, 8, True, 0, 1, False),
    (True, 8, True, None, -1, True),
    (True, 8, False, 1, 1, False),
    (False, 8, False, 0, -1, False),
    (True, None, False, 0, -1, False),
])
def test_graded_recheck(db, setup, session_factory, graded, score, unlimited, left, days, final):
    from app.jobs.quiz_results import plan
    uid = setup[0].id
    aid = "assignment:10"
    store_result(session_factory, uid, aid, {
        "status": "available", "graded": graded, "score": score,
        "attempts": {"unlimited": unlimited, "remaining": left},
        "lock_at": (NOW + timedelta(days=days)).isoformat(),
    }, NOW)

    def planned(target=None):
        return {u for u, _, _ in plan(session_factory, settings(), NOW, target)}

    assert (uid not in planned()) == final
    assert setup[1].id in planned()
    assert uid in planned(aid)
    db.get(Assignment, aid).quiz_version += 1
    db.commit()
    assert uid in planned()


def test_monitor_remembers_limit_without_sharing_scores(db, setup, session_factory):
    aid = "assignment:10"
    assignment = db.get(Assignment, aid)
    assignment.remember_quiz_conditions({"allowed_attempts": 1})
    db.commit()
    calls = []

    class Client:
        def __init__(self, base, token): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass

        async def fetch_my_submission(self, cid, number):
            calls.append(number)
            return {"workflow_state": "graded", "submitted_at": NOW.isoformat(), "attempt": 1, "score": 0}

    class Reader:
        async def read(self, *args, **kwargs):
            return {"status": "available", "responses": [], "score": 0}

    def check(target=None):
        asyncio.run(run_quiz_results_job(session_factory, settings=settings(), now=NOW,
                    assignment_id=target, client_factory=Client, result_reader=Reader()))

    check()
    check()
    assert len(calls) == 3
    assert db.get(QuizResultSnapshot, (setup[0].id, aid)).score is None
    check(aid)
    assert len(calls) == 6
    assignment.remember_quiz_conditions({"allowed_attempts": 2})
    db.commit()
    check()
    check()
    assert len(calls) == 12
