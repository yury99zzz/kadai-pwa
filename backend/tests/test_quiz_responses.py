"""「みんなの回答」用の、本人の回答の取り出しと保存（spec「小テストの回答共有」）。"""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from cryptography.fernet import Fernet

from app.canvas.token_crypto import encrypt_token
from app.config import Settings
from app.jobs.quiz_results import run_quiz_results_job, store_result
from app.models import Assignment, CanvasLink, CanvasLinkCourse, Course, QuizResultSnapshot, User, UserCourse
from app.quiz_responses import classic_history_responses, classic_responses, new_quiz_responses, normalize_answer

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
    users = [User(quiz_share_answers=True, quiz_data_consent=True, quiz_consent_version=1, quiz_consent_at=NOW, display_name=f"u{i}", is_admin=(i == 0), quiet_start=0, quiet_end=0) for i in range(2)]
    db.add_all(users)
    db.add(Course(id=1, name="C"))
    db.flush()
    db.add(Assignment(id="quiz:10", course_id=1, title="Quiz", type="quiz", quiz_kind="classic"))
    db.flush()
    for u in users:
        db.add(UserCourse(user_id=u.id, course_id=1))
        db.add(CanvasLink(user_id=u.id, canvas_user_id=u.id + 100, token_enc=encrypt_token(f"t{u.id}", KEY), status="ok"))
        db.flush()
        db.add(CanvasLinkCourse(user_id=u.id, course_id=1))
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


# ---- 集計・API ----
from fastapi.testclient import TestClient  # noqa: E402

from app.api import quiz  # noqa: E402
from app.api.deps import get_current_user  # noqa: E402
from app.db import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.quiz_responses import build_detail, build_summary, suggested_answers, verified_answers  # noqa: E402


def r(qid, values, label="", slug="short", pos=0):
    return {"id": qid, "position": pos, "label": label, "slug": slug, "body": f"問{qid}", "values": values}


def put(factory, uid, responses, score=None, pp=None, status="restricted"):
    store_result(factory, uid, "quiz:10", {"status": status, "responses": responses, "score": score, "points_possible": pp}, NOW)


def test_summary_counts_percent_normalizes_and_skips_long_answers(db, setup, session_factory):
    long_text = "これは十五文字を超える長い記述の回答です"
    put(session_factory, setup[0].id, [r("1", ["Apple"]), r("2", [long_text])])
    put(session_factory, setup[1].id, [r("1", ["ａｐｐｌｅ "]), r("2", ["別の長い記述の回答もここにあります"])])
    s = build_summary(db, "quiz:10")
    assert s["respondents"] == 2
    q1, q2 = s["questions"]
    assert q1["answered"] == 2 and q1["answers"] == [{"text": "Apple", "count": 2, "percent": 100, "correct": None, "correct_ids": []}]
    assert q1["correct_known"] is False
    assert q2["answers"] == [] and q2["long_count"] == 2   # 15文字以上は集計しない
    # 境界：14文字は集計、15文字は集計しない
    put(session_factory, setup[0].id, [r("3", ["あ" * 14])])
    put(session_factory, setup[1].id, [r("3", ["あ" * 15])])
    q3 = [q for q in build_summary(db, "quiz:10")["questions"] if q["id"] == "3"][0]
    assert q3["answers"][0]["count"] == 1 and q3["answers"][0]["percent"] == 50 and q3["long_count"] == 1


def test_summary_marks_correct_only_when_confirmed(db, setup, session_factory):
    put(session_factory, setup[0].id, [r("1", ["B"], slug="choice")])
    put(session_factory, setup[1].id, [r("1", ["A"], slug="choice")])
    catalog = [{"identity": {"id": "1"}, "response": None, "lines": [{"label": "", "answers": ["B"]}]}]
    q = build_summary(db, "quiz:10", catalog)["questions"][0]
    assert {a["text"]: a["correct"] for a in q["answers"]} == {"B": True, "A": False} and q["correct_known"]
    q = build_summary(db, "quiz:10", [])["questions"][0]
    assert all(a["correct"] is None for a in q["answers"]) and not q["correct_known"]


def test_detail_has_names_scores_sorted_and_excludes_unsubmitted(db, setup, session_factory):
    put(session_factory, setup[0].id, [r("1", ["A"])], score=5, pp=10)
    put(session_factory, setup[1].id, [r("1", ["B"])], score=9, pp=10)
    store_result(session_factory, setup[1].id, "quiz:10", {"status": "unsubmitted"}, NOW)
    d = build_detail(db, "quiz:10", setup[0].id)
    assert [m["name"] for m in d["members"]] == ["u0"] and d["members"][0]["is_me"]
    put(session_factory, setup[1].id, [r("1", ["B"])], score=9, pp=10)
    d = build_detail(db, "quiz:10", setup[0].id)
    assert [m["name"] for m in d["members"]] == ["u1", "u0"]  # 得点の高い順


def test_api_requires_flags_and_selected_course(db, setup, session_factory, monkeypatch):
    put(session_factory, setup[0].id, [r("1", ["A"])], score=5, pp=10)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: setup[1]
    try:
        c = TestClient(app)
        for on, expected in ((False, 404), (True, 200)):
            monkeypatch.setattr(quiz, "get_settings", lambda on=on: Settings(
                quiz_sharing_enabled=True, quiz_answer_sharing_enabled=on, canvas_token_key=KEY, canvas_token=""))
            for path in ("quiz-responses", "quiz-responses/detail"):
                res = c.get(f"/api/assignments/quiz:10/{path}")
                assert res.status_code == expected
        assert res.headers["cache-control"] == "no-store" and "u0" in res.text and "token" not in res.text.lower()
        # 自分が未提出でも見られる（setup[1] は提出していない）
        # コースを外すと見られない
        db.delete(db.get(UserCourse, (setup[1].id, 1)))
        db.commit()
        assert c.get("/api/assignments/quiz:10/quiz-responses").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_受講を確かめられない人には名前つきの回答を見せない(db, setup, session_factory, monkeypatch):
    """コースを自分で選んだだけの人（Canvas で受講が確認できない人）には出さない。"""
    put(session_factory, setup[0].id, [r("1", ["A"])], score=5, pp=10)
    monkeypatch.setattr(quiz, "get_settings", lambda: Settings(
        quiz_sharing_enabled=True, quiz_answer_sharing_enabled=True, canvas_token_key=KEY, canvas_token=""))
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: setup[1]
    try:
        c = TestClient(app)
        db.delete(db.get(CanvasLinkCourse, (setup[1].id, 1)))
        db.commit()
        for path in ("quiz-responses", "quiz-responses/detail", "quiz-responses/verified", "quiz-responses/suggested"):
            res = c.get(f"/api/assignments/quiz:10/{path}")
            assert res.status_code == 403 and "u0" not in res.text
        # 終わったQで受講一覧から消えていても、本人の結果の記録があれば見られる
        put(session_factory, setup[1].id, [r("1", ["A"])])
        assert c.get("/api/assignments/quiz:10/quiz-responses/detail").status_code == 200
        app.dependency_overrides[get_current_user] = lambda: setup[0]  # 運用者は例外
        assert c.get("/api/assignments/quiz:10/quiz-responses/detail").status_code == 200
    finally:
        app.dependency_overrides.clear()


def test_本人が共有を切ると集計にも詳細にも出ない(db, setup, session_factory):
    put(session_factory, setup[0].id, [r("1", ["A"])])
    put(session_factory, setup[1].id, [r("1", ["A"])])
    assert build_summary(db, "quiz:10")["respondents"] == 2
    setup[1].quiz_share_answers = False
    db.commit()
    assert build_summary(db, "quiz:10")["respondents"] == 1
    assert [m["name"] for m in build_detail(db, "quiz:10", setup[1].id)["members"]] == ["u0"]
    # 回答そのものは消さないので、戻せばまた出る
    setup[1].quiz_share_answers = True
    db.commit()
    assert build_summary(db, "quiz:10")["respondents"] == 2


def test_history_submission_data_short_answer_fill_blank_and_skips_empty():
    data = [
        {"question_id": 1, "text": "neutral", "answer_id": 5, "correct": True, "points": 1.0},
        {"question_id": 2, "text": "", "correct": "no_score", "points": 0},                      # 説明・未回答
        {"question_id": 3, "text": "", "answer_for_1": "ｍｂℓ", "answer_id_for_1": None, "correct": False},
        {"question_id": 4, "text": "", "answer_for_a": "x", "answer_for_b": "y", "correct": False},
        {"question_id": 5, "text": "", "answer_for_a": "x", "answer_for_b": "y", "correct": True},
        {"question_id": 6, "text": "<p>long <b>essay</b></p>", "correct": "undefined"},
    ]
    out = {(r["id"], r["label"]): (r["values"], r["correct"]) for r in classic_history_responses(data)}
    assert out[("1", "")] == (["neutral"], True)
    assert ("2", "") not in out
    assert out[("3", "空欄 1")] == (["ｍｂℓ"], False)                  # 空欄が1つなら不正解と言える
    assert out[("4", "空欄 a")] == (["x"], None) and out[("4", "空欄 b")] == (["y"], None)  # 複数空欄の不正解はどこが違うか不明
    assert out[("5", "空欄 a")] == (["x"], True)
    assert out[("6", "")] == (["long essay"], None)


def test_summary_uses_members_correct_flags_and_exposes_the_correct_answer(db, setup, session_factory):
    def mk(v, c):
        return {"id": "1", "position": 0, "label": "", "slug": "essay", "body": "", "values": [v], "correct": c}
    put(session_factory, setup[0].id, [mk("B", True)])
    put(session_factory, setup[1].id, [mk("A", False)])
    q = build_summary(db, "quiz:10")["questions"][0]
    assert {a["text"]: a["correct"] for a in q["answers"]} == {"B": True, "A": False} and q["correct_known"]
    put(session_factory, setup[0].id, [mk("B", None)])
    put(session_factory, setup[1].id, [mk("A", None)])
    q = build_summary(db, "quiz:10")["questions"][0]
    assert all(a["correct"] is None for a in q["answers"]) and not q["correct_known"]


def test_stats_survive_invalid_token_but_not_unlinking(db, setup, session_factory):
    put(session_factory, setup[0].id, [r("1", ["A"])])
    put(session_factory, setup[1].id, [r("1", ["A"])])
    link = db.get(CanvasLink, setup[1].id)
    link.status = "invalid"                       # トークン切れ：統計は残す
    db.commit()
    assert build_summary(db, "quiz:10")["respondents"] == 2
    db.delete(link)                               # 連携解除：共有をやめたので外す
    db.commit()
    assert build_summary(db, "quiz:10")["respondents"] == 1   # 残るのは管理者（setup[0]）だけ


def test_history_choice_ids_become_option_text_and_unresolved_ones_are_dropped():
    rows = [
        {"id": 9, "question_type": "multiple_choice_question", "question_text": "Q9",
         "answers": [{"id": 2752, "text": "the more"}, {"id": 7321, "html": "<b>the more current</b>"}]},
        {"id": 10, "question_type": "short_answer_question", "question_text": "Q10"},
        {"id": 11, "question_type": "multiple_dropdowns_question", "question_text": "Q11",
         "answers": [{"id": 51, "blank_id": "d1", "text": "red"}, {"id": 52, "blank_id": "d1", "text": "blue"}]},
    ]
    data = [
        {"question_id": 9, "answer_id": "7321", "text": "7321", "correct": False},          # 選択式：textはID
        {"question_id": 10, "answer_id": "5", "text": "works", "correct": True},           # 短答：textは入力文字
        {"question_id": 11, "answer_for_d1": "52", "answer_id_for_d1": "52", "correct": True},
    ]
    out = {(r["id"], r["label"]): (r["values"], r["correct"]) for r in classic_history_responses(data, rows)}
    assert out[("9", "")] == (["the more current"], False)
    assert out[("10", "")] == (["works"], True)          # 短答は文字のまま（IDと取り違えない）
    assert out[("11", "空欄 d1")] == (["blue"], True)
    # 問題一覧が読めない時：選択式（textがanswer_idと同じ）はIDのままにせず保存しない。短答は保存する
    out = {(r["id"], r["label"]) for r in classic_history_responses(data, [])}
    assert ("9", "") not in out and ("10", "") in out


def test_long_choice_text_is_still_aggregated_but_long_free_text_is_not(db, setup, session_factory):
    long_choice = "the more current flows"          # 15文字以上でも、選択式は集計する
    put(session_factory, setup[0].id, [r("9", [long_choice], slug="choice"), r("2", ["これは十五文字を超える長い記述の回答です"], slug="essay")])
    put(session_factory, setup[1].id, [r("9", [long_choice], slug="choice"), r("2", ["別の十五文字を超える長い記述の回答です"], slug="essay")])
    qs = {q["id"]: q for q in build_summary(db, "quiz:10")["questions"]}
    assert qs["9"]["answers"][0]["count"] == 2 and qs["9"]["answers"][0]["percent"] == 100 and qs["9"]["long_count"] == 0
    assert qs["2"]["answers"] == [] and qs["2"]["long_count"] == 2


def rc(qid, values, correct, label="", slug="essay", pos=0):
    return {**r(qid, values, label, slug, pos), "correct": correct}


def test_旧設定がオンでも同意なしなら掲載と一括入力に使わない(db, setup, session_factory):
    from app.quiz_responses import suggested_answers
    setup[0].quiz_data_consent = False
    db.commit()
    put(session_factory, setup[0].id, [rc("1", ["answer"], True)])
    assert build_summary(db, "quiz:10")["respondents"] == 0
    assert not verified_answers(db, "quiz:10")["questions"]
    assert not suggested_answers(db, "quiz:10")["questions"]


def test_verified_answers_use_only_fully_correct_questions_and_hide_names(db, setup, session_factory):
    put(session_factory, setup[0].id, [
        rc("1", ["proportional"], True),
        rc("2", ["x"], False),                       # 不正解は使わない
        rc("3", ["a"], True, label="空欄 b1"), rc("3", ["z"], True, label="空欄 b2"),
        rc("4", ["m"], None, label="空欄 b1"), rc("4", ["n"], None, label="空欄 b2"),   # 正誤不明
    ])
    put(session_factory, setup[1].id, [rc("1", ["Proportional"], True), rc("2", ["y"], None)])
    v = verified_answers(db, "quiz:10")
    by_id = {q["id"]: q for q in v["questions"]}
    assert set(by_id) == {"1", "3"}                  # 2（不正解・不明）と4（不明）は出さない
    assert by_id["3"]["rows"] == [{"label": "空欄 b1", "values": ["a"]}, {"label": "空欄 b2", "values": ["z"]}]
    assert by_id["3"]["supporters"] == 1
    # 正解が2種類（大文字小文字の違い）なら、同数のとき表記の小さい方を毎回同じに選ぶ
    assert by_id["1"]["rows"] == [{"label": "", "values": ["Proportional"]}] and by_id["1"]["supporters"] == 1
    dumped = json.dumps(v, ensure_ascii=False, default=str)
    assert "u0" not in dumped and "u1" not in dumped


def test_verified_answers_prefer_the_answer_confirmed_by_more_people_and_skip_partly_wrong_questions(db, setup, session_factory):
    extra = User(quiz_share_answers=True, quiz_data_consent=True, quiz_consent_version=1, quiz_consent_at=NOW, display_name="u2", quiet_start=0, quiet_end=0)
    db.add(extra)
    db.flush()
    db.add(UserCourse(user_id=extra.id, course_id=1))
    db.add(CanvasLink(user_id=extra.id, canvas_user_id=999, token_enc=encrypt_token("t9", KEY), status="ok"))
    db.commit()
    put(session_factory, setup[0].id, [rc("1", ["insulators"], True)])
    put(session_factory, setup[1].id, [rc("1", ["insulators"], True)])
    put(session_factory, extra.id, [rc("1", ["Insulators"], True),
                                    rc("5", ["a"], True, label="空欄 b1"), rc("5", ["q"], False, label="空欄 b2")])
    v = verified_answers(db, "quiz:10")
    assert [q["id"] for q in v["questions"]] == ["1"]   # 一部の空欄が不正解の設問は使わない
    assert v["questions"][0]["rows"] == [{"label": "", "values": ["insulators"]}]
    assert v["questions"][0]["supporters"] == 2


def test_verified_api_needs_flags_classic_and_selected_course(db, setup, session_factory, monkeypatch):
    put(session_factory, setup[0].id, [rc("1", ["A"], True)])
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: setup[1]
    try:
        c = TestClient(app)
        for on, expected in ((False, 404), (True, 200)):
            monkeypatch.setattr(quiz, "get_settings", lambda on=on: Settings(
                quiz_sharing_enabled=True, quiz_answer_sharing_enabled=on, canvas_token_key=KEY, canvas_token=""))
            res = c.get("/api/assignments/quiz:10/quiz-responses/verified")
            assert res.status_code == expected
        assert res.headers["cache-control"] == "no-store" and "u0" not in res.text
        assert res.json()["questions"][0]["rows"] == [{"label": "", "values": ["A"]}]
        # New Quizzes の課題には使えない
        db.get(Assignment, "quiz:10").quiz_kind = "new"
        db.commit()
        assert c.get("/api/assignments/quiz:10/quiz-responses/verified").status_code == 404
        db.get(Assignment, "quiz:10").quiz_kind = "classic"
        db.delete(db.get(UserCourse, (setup[1].id, 1)))
        db.commit()
        assert c.get("/api/assignments/quiz:10/quiz-responses/verified").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_new_quizzes_matching_and_open_entry_responses():
    items = [
        {"position": 1, "item": {"id": "m", "item_body": "Q", "interaction_type": {"slug": "matching"},
            "interaction_data": {"answers": ["減少", "増加"], "questions": [{"id": "q1", "item_body": "① ア"}, {"id": "q2", "item_body": "② イ"}]}}},
        {"position": 2, "item": {"id": "o", "item_body": "Q", "interaction_type": {"slug": "rich-fill-blank"},
            "interaction_data": {"blanks": [{"id": "b1", "answer_type": "openEntry"}, {"id": "b2", "answer_type": "openEntry"}]}}},
    ]
    results = [
        {"position": 1, "scored_data": {"correct": False, "value": [{"id": "q2", "user_responded": "減少", "result_score": 0},
                                                                    {"id": "q1", "user_responded": "増加", "result_score": 1}]}},
        {"position": 2, "scored_data": {"correct": True, "value": {"b2": {"correct": True, "user_response": "⑥"},
                                                                   "b1": {"correct": True, "user_response": "①"}}}},
    ]
    out = [(r["id"], r["label"], r["slug"], r["values"], r["correct"]) for r in new_quiz_responses(items, results)]
    assert out == [("m", "① ア", "matching", ["増加"], None), ("m", "② イ", "matching", ["減少"], None),
                   ("o", "空欄1", "fill-blank", ["①"], True), ("o", "空欄2", "fill-blank", ["⑥"], True)]


def test_一括入力の材料は正解を優先し_なければ多数派を印つきで返す(db, setup, session_factory):
    extra = User(quiz_share_answers=True, quiz_data_consent=True, quiz_consent_version=1, quiz_consent_at=NOW, display_name="u2", quiet_start=0, quiet_end=0)
    db.add(extra)
    db.flush()
    db.add(UserCourse(user_id=extra.id, course_id=1))
    db.add(CanvasLink(user_id=extra.id, canvas_user_id=999, token_enc=encrypt_token("t9", KEY), status="ok"))
    db.commit()

    def blanks(a, b):  # 空欄が2つで、全体では正解にならなかった回答
        return [{**rc("3", [a], None, label="空欄 a"), "whole": False}, {**rc("3", [b], None, label="空欄 b"), "whole": False}]
    put(session_factory, setup[0].id, [rc("1", ["x"], True), rc("2", ["p"], None), *blanks("k", "m"), rc("4", ["bad"], False), rc("5", ["ng"], False)])
    put(session_factory, setup[1].id, [rc("1", ["y"], False), rc("2", ["Ｐ"], None), *blanks("k", "m"), rc("4", ["bad"], False), rc("5", ["maybe"], None)])
    put(session_factory, extra.id, [rc("1", ["y"], False), rc("2", ["q"], None), *blanks("k", "n")])
    v = suggested_answers(db, "quiz:10")
    q = {x["id"]: x for x in v["questions"]}
    assert (q["1"]["kind"], q["1"]["rows"][0]["values"], q["1"]["supporters"], q["1"]["answered"]) == ("correct", ["x"], 1, 3)  # 多数派の y は不正解
    assert (q["2"]["kind"], q["2"]["supporters"], q["2"]["tied"], q["2"]["rejected"]) == ("majority", 2, False, False)
    # 全員が同じでも、その組み合わせで正解になっていなければ印を付ける
    assert (q["3"]["kind"], q["3"]["supporters"], q["3"]["rejected"]) == ("majority", 2, True)
    assert q["3"]["rows"] == [{"label": "空欄 a", "values": ["k"]}, {"label": "空欄 b", "values": ["m"]}]
    assert (q["4"]["kind"], q["4"]["rows"]) == ("none", [])                    # 出ている回答がすべて不正解
    assert (q["5"]["kind"], q["5"]["rows"][0]["values"]) == ("majority", ["maybe"])   # 不正解の回答は候補から外す
    dumped = json.dumps(v, ensure_ascii=False, default=str)
    assert not any(n in dumped for n in ("u0", "u1", "u2"))
    none = {x["id"]: x["none_correct"] for x in build_summary(db, "quiz:10")["questions"]}
    assert none == {"1": False, "2": False, "3": True, "4": True, "5": False}


def test_多数派が同数なら印を付ける(db, setup, session_factory):
    put(session_factory, setup[0].id, [rc("1", ["b"], None)])
    put(session_factory, setup[1].id, [rc("1", ["a"], None)])
    q = suggested_answers(db, "quiz:10")["questions"][0]
    assert q["tied"] and q["rows"][0]["values"] == ["a"] and q["supporters"] == 1


def test_一括入力の材料はNew_Quizzesでも使え_氏名を返さない(db, setup, session_factory, monkeypatch):
    put(session_factory, setup[0].id, [rc("1", ["A"], None)])
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: setup[1]
    try:
        c = TestClient(app)
        for kind in ("classic", "new"):
            db.get(Assignment, "quiz:10").quiz_kind = kind
            db.commit()
            for on, expected in ((False, 404), (True, 200)):
                monkeypatch.setattr(quiz, "get_settings", lambda on=on: Settings(
                    quiz_sharing_enabled=True, quiz_answer_sharing_enabled=on, canvas_token_key=KEY, canvas_token=""))
                res = c.get("/api/assignments/quiz:10/quiz-responses/suggested")
                assert res.status_code == expected
            assert res.headers["cache-control"] == "no-store" and "u0" not in res.text
    finally:
        app.dependency_overrides.clear()


def test_数式の画像だけの選択肢も_数式の文字で保存する():
    rows = [{"id": 1, "question_type": "multiple_choice_question", "question_text": "", "answers": [
        {"id": 11, "html": '<img class="equation_image" data-equation-content="\\lambda &lt; 2" src="/equation_images/a">'},
        {"id": 12, "html": '<p>値 <img alt="LaTeX: x^2" src="/equation_images/b"></p>'},
        {"id": 13, "html": '<img alt="photo.png" src="/files/1">'}]}]

    def saved(n):
        return classic_history_responses([{"question_id": 1, "text": str(n), "answer_id": n, "correct": True}], rows)
    assert saved(11)[0]["values"] == ["\\lambda < 2"]
    assert saved(12)[0]["values"] == ["値 x^2"]
    assert saved(13) == []                       # 数式でない画像は、選択肢を文字で言えないので保存しない


def test_空欄が複数の設問は_全体で正解にならなかった印を残す():
    def saved(flag):
        return [x.get("whole") for x in classic_history_responses([{"question_id": 1, "text": "", "answer_for_a": "x", "answer_for_b": "y", "correct": flag}])]
    assert saved(False) == saved("partial") == [False, False]
    assert saved(True) == saved("undefined") == [None, None]


BLANKS = ["11111111-1111-4111-8111-11111111111a", "22222222-2222-4222-8222-22222222222b"]


def revised(db, setup, session_factory, people, blanks=lambda qid: BLANKS):
    """New Quizzes。people＝1人ずつの {問題のID: (空欄1, 空欄2, 設問全体の正誤)}"""
    db.get(Assignment, "quiz:10").quiz_kind = "new"
    users = [setup[0].id, setup[1].id]
    for i in range(2, len(people)):
        u = User(quiz_share_answers=True, quiz_data_consent=True, quiz_consent_version=1, quiz_consent_at=NOW, display_name=f"u{i}", quiet_start=0, quiet_end=0)
        db.add(u)
        db.flush()
        db.add(UserCourse(user_id=u.id, course_id=1))
        db.add(CanvasLink(user_id=u.id, canvas_user_id=900 + i, token_enc=encrypt_token(f"t{i}", KEY), status="ok"))
        users.append(u.id)
    db.commit()
    for uid, answers in zip(users, people):
        responses, payload = [], []
        for qid, (a, b, ok) in answers.items():
            rows = [rc(qid, [v], ok, label=f"空欄{n + 1}", slug="fill-blank", pos=3) for n, v in enumerate((a, b))]
            responses += [{**x, "correct": True if ok else None, **({"whole": False} if ok is False else {}), "body": f"本文{qid}"} for x in rows]
            payload.append({"identity": {"version": 2, "id": qid, "body": f"本文{qid}", "slug": "rich-fill-blank", "choices": [],
                                         "blanks": [[x, "openEntry", []] for x in blanks(qid)], "context": {}}, "response": None, "lines": []})
        store_result(session_factory, uid, "quiz:10", {"status": "available", "answers": payload, "responses": responses,
                                                       "score": 1, "points_possible": 1, "all_correct": False}, NOW)
    db.expire_all()


def test_先生が途中で直した問題は_直す前と後を合わせて数える(db, setup, session_factory):
    revised(db, setup, session_factory, [{"501": ("x", "y", True)}, {"501": ("x", "y", True)}, {"502": ("x", "y", None)}])
    qs = build_summary(db, "quiz:10")["questions"]
    assert [(q["id"], q["ids"], q["label"], q["answered"], q["body"]) for q in qs] == [
        ("502", ["501", "502"], "空欄1", 3, "本文502"), ("502", ["501", "502"], "空欄2", 3, "本文502")]
    assert qs[0]["answers"] == [{"text": "x", "count": 3, "percent": 100, "correct": True, "correct_ids": ["501"]}]
    s = {q["id"]: q for q in suggested_answers(db, "quiz:10")["questions"]}
    assert (s["501"]["kind"], s["501"]["answered"], s["501"]["revised"]) == ("correct", 3, None)
    # 直した後の問題では、まだ正解と確かめられていない。直す前の正解は「正解」とは呼ばない
    assert (s["502"]["kind"], s["502"]["supporters"], s["502"]["revised"]) == ("majority", 2, "before")
    assert s["501"]["key"] == s["502"]["key"] == f"rich-fill-blank|{','.join(BLANKS)}|"
    assert [q["id"] for q in verified_answers(db, "quiz:10")["questions"]] == ["501"]   # 続けて提出する時の材料は広げない


def test_直す前と後で正解が食い違う問題は_まとめない(db, setup, session_factory):
    for people in ([{"501": ("x", "y", True)}, {"502": ("x", "z", True)}],     # 正解が変わった
                   [{"501": ("x", "y", True)}, {"502": ("x", "y", False)}]):   # 前の正解が、後では正解にならない
        revised(db, setup, session_factory, people)
        assert {q["id"]: q["answered"] for q in build_summary(db, "quiz:10")["questions"]} == {"501": 1, "502": 1}
        s = {q["id"]: q for q in suggested_answers(db, "quiz:10")["questions"]}
        assert s["502"]["revised"] is None and s["502"]["key"] is None and s["502"]["answered"] == 1


def test_同じ人が両方に答えた問題と_空欄の並びが違う問題は_まとめない(db, setup, session_factory):
    revised(db, setup, session_factory, [{"501": ("x", "y", True), "502": ("x", "y", True)}, {"501": ("x", "y", True)}])
    assert {q["id"]: q["answered"] for q in build_summary(db, "quiz:10")["questions"]} == {"501": 2, "502": 1}
    revised(db, setup, session_factory, [{"501": ("x", "y", True)}, {"502": ("x", "y", True)}], lambda q: BLANKS if q == "501" else BLANKS[::-1])
    assert {q["id"]: q["answered"] for q in build_summary(db, "quiz:10")["questions"]} == {"501": 1, "502": 1}
    revised(db, setup, session_factory, [{"501": ("x", "y", True)}, {"502": ("x", "y", True)}], lambda q: ["1", "2"])   # どこでも使われうる番号
    assert {q["id"]: q["answered"] for q in build_summary(db, "quiz:10")["questions"]} == {"501": 1, "502": 1}
