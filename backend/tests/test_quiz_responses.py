"""「みんなの回答」用の、本人の回答の取り出しと保存（spec「小テストの回答共有」）。"""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet

from app.canvas.token_crypto import encrypt_token
from app.config import Settings
from app.jobs.quiz_results import run_quiz_results_job, store_result
from app.models import Assignment, CanvasLink, Course, QuizResultSnapshot, User, UserCourse
from app.quiz_responses import classic_responses, new_quiz_responses, normalize_answer

NOW = datetime(2026, 12, 3, 4, tzinfo=timezone.utc)
KEY = Fernet.generate_key().decode()


def test_classic_choice_multi_text_and_fill_blank():
    rows = [
        {"id": 1, "question_type": "multiple_choice_question", "question_text": "<p>Q1</p>", "answer": 11,
         "answers": [{"id": 10, "text": "A"}, {"id": 11, "html": "<b>B</b>"}]},
        {"id": 2, "question_type": "multiple_answers_question", "question_text": "Q2", "answer": [21, 22],
         "answers": [{"id": 22, "text": "Y"}, {"id": 21, "text": "X"}, {"id": 23, "text": "Z"}]},
        {"id": 3, "question_type": "short_answer_question", "question_text": "Q3", "answer": "  apple "},
        {"id": 4, "question_type": "fill_in_multiple_blanks_question", "question_text": "Q4", "answer": {"b1": "x", "b2": "y"}},
        {"id": 5, "question_type": "multiple_dropdowns_question", "question_text": "Q5", "answer": {"d1": 51},
         "answers": [{"id": 51, "blank_id": "d1", "text": "red"}, {"id": 52, "blank_id": "d1", "text": "blue"}]},
        {"id": 6, "question_type": "essay_question", "question_text": "Q6", "answer": "<p>long <i>text</i></p>"},
        {"id": 7, "question_type": "text_only_question", "question_text": "説明"},
        {"id": 8, "question_type": "multiple_choice_question", "question_text": "未回答", "answer": None,
         "answers": [{"id": 80, "text": "A"}]},
    ]
    out = classic_responses(rows)
    by = {(r["id"], r["label"]): r["values"] for r in out}
    assert by[("1", "")] == ["B"]
    assert by[("2", "")] == ["X", "Y"]
    assert by[("3", "")] == ["apple"]
    assert by[("4", "空欄 b1")] == ["x"] and by[("4", "空欄 b2")] == ["y"]
    assert by[("5", "空欄 d1")] == ["red"]
    assert by[("6", "")] == ["long text"]
    assert {r["id"] for r in out} == {"1", "2", "3", "4", "5", "6"}  # 説明文・未回答は出さない


def test_new_quizzes_choice_numeric_essay_and_wrong_item():
    items = [
        {"position": 1, "item": {"id": "a", "item_body": "Q1", "interaction_type": {"slug": "choice"},
            "interaction_data": {"choices": [{"id": "c1", "item_body": "One"}, {"id": "c2", "item_body": "Two"}]}}},
        {"position": 2, "item": {"id": "b", "item_body": "Q2", "interaction_type": {"slug": "numeric"}, "interaction_data": {}}},
        {"position": 3, "item": {"id": "c", "item_body": "Q3", "interaction_type": {"slug": "essay"}, "interaction_data": {}}},
        {"position": 4, "item": {"id": "d", "item_body": "Q4", "interaction_type": {"slug": "choice"},
            "interaction_data": {"choices": [{"id": "x", "item_body": "X"}]}}},
    ]
    results = [
        {"position": 1, "scored_data": {"correct": False, "value": {"c1": {"user_responded": False, "result_score": 1},
                                                                    "c2": {"user_responded": True, "result_score": 0}}}},
        {"position": 2, "scored_data": {"value": {"user_response": "1.5", "correct_answer": 2}}},
        {"position": 3, "scored_data": {"value": "my essay"}},
        {"position": 4, "item_id": "other", "scored_data": {"value": {"x": {"user_responded": True}}}},
    ]
    out = {r["id"]: r["values"] for r in new_quiz_responses(items, results)}
    assert out == {"a": ["Two"], "b": ["1.5"], "c": ["my essay"]}


def test_normalize_answer_unifies_width_case_and_spaces():
    assert normalize_answer("  Ａｐｐｌｅ ") == normalize_answer("apple")
    assert normalize_answer("a   b") == normalize_answer("A b")


@pytest.fixture
def setup(db):
    users = [User(display_name=f"u{i}", is_admin=(i == 0), quiet_start=0, quiet_end=0) for i in range(2)]
    db.add_all(users)
    db.add(Course(id=1, name="C"))
    db.flush()
    db.add(Assignment(id="quiz:10", course_id=1, title="Quiz", type="quiz", quiz_kind="classic"))
    db.flush()
    for u in users:
        db.add(UserCourse(user_id=u.id, course_id=1))
        db.add(CanvasLink(user_id=u.id, canvas_user_id=u.id + 100, token_enc=encrypt_token(f"t{u.id}", KEY), status="ok"))
    db.commit()
    return users


def test_store_result_saves_clears_and_keeps_responses(db, setup, session_factory):
    uid = setup[0].id
    resp = [{"id": "1", "position": 0, "label": "", "slug": "choice", "body": "Q", "values": ["A"]}]
    store_result(session_factory, uid, "quiz:10", {"status": "restricted", "responses": resp, "score": 8, "points_possible": 10}, NOW)
    row = db.get(QuizResultSnapshot, (uid, "quiz:10"))
    assert json.loads(row.responses) == resp and (row.score, row.points_possible) == (8.0, 10.0)
    # 取得失敗では、保存済みの回答を消さない
    store_result(session_factory, uid, "quiz:10", {"status": "error"}, NOW)
    db.expire_all()
    assert json.loads(db.get(QuizResultSnapshot, (uid, "quiz:10")).responses) == resp
    # 未提出に戻ったら消す
    store_result(session_factory, uid, "quiz:10", {"status": "unsubmitted"}, NOW)
    db.expire_all()
    row = db.get(QuizResultSnapshot, (uid, "quiz:10"))
    assert row.responses is None and row.score is None


def _run(session_factory, enabled, now=NOW):
    class Client:
        def __init__(self, base, token): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): pass
    import app.jobs.quiz_results as job

    async def fake(client, cid, aid):
        return {"status": "restricted", "monitor_reason": "results_hidden", "score": 3, "points_possible": 5,
                "responses": [{"id": "1", "position": 0, "label": "", "slug": "choice", "body": "Q", "values": ["A"]}]}
    orig = job.read_classic_result
    job.read_classic_result = fake
    try:
        cfg = Settings(quiz_sharing_enabled=True, quiz_answer_sharing_enabled=enabled, canvas_token_key=KEY,
                       canvas_base_url="https://nu.instructure.com", canvas_token="")
        asyncio.run(run_quiz_results_job(session_factory, now=now, settings=cfg, client_factory=Client))
    finally:
        job.read_classic_result = orig


def test_job_stores_responses_only_when_flag_is_on(db, setup, session_factory):
    _run(session_factory, False)
    db.expire_all()
    assert all(db.get(QuizResultSnapshot, (u.id, "quiz:10")).responses is None for u in setup)
    _run(session_factory, True, NOW + timedelta(minutes=11))  # 受付制限の再確認間隔（10分）を過ぎてから
    db.expire_all()
    assert all(json.loads(db.get(QuizResultSnapshot, (u.id, "quiz:10")).responses)[0]["values"] == ["A"] for u in setup)
