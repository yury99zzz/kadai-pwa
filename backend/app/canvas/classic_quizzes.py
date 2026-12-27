"""Classic Quizzes: own submission API and publicly rendered result extraction."""
from __future__ import annotations

import html as html_lib
import re
import hashlib
import unicodedata
from urllib.parse import urlsplit, urljoin
from bs4 import BeautifulSoup

from .client import CanvasError, CanvasForbidden, CanvasNotFound, next_link
from ..quiz_answers import identity
from ..quiz_responses import add_question_bodies, classic_history_responses

SUPPORTED = {"multiple_choice_question", "true_false_question", "multiple_answers_question",
             "numerical_question", "short_answer_question", "essay_question",
             "fill_in_multiple_blanks_question", "multiple_dropdowns_question", "text_only_question"}
COMPLETED = {"complete", "pending_review"}

class InvalidAnswer(CanvasError):
    """本人が入力を直せる誤り。文言は画面にそのまま出す。"""


NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
GROUPED = re.compile(r"[+-]?[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]*)?")


def clean_number(value):
    """全角・前後の空白・3桁区切りのカンマを直す。数値でなければ None。"""
    text = unicodedata.normalize("NFKC", value).replace("\u2212", "-").strip()
    if GROUPED.fullmatch(text): text = text.replace(",", "")
    return text if NUMBER.fullmatch(text) else None


async def quiz_id(client, course_id, assignment_id):
    prefix, _, number = assignment_id.partition(":")
    if not number.isdigit() or prefix not in ("quiz", "assignment"):
        raise CanvasError("小テストIDを確認できません")
    result = int(number) if prefix == "quiz" else (await client.fetch_assignment_detail(course_id, int(number))).get("quiz_id")
    if type(result) is not int or result <= 0:
        raise CanvasError("クラシッククイズIDを確認できません")
    return result

def supported(detail):
    return (detail.get("published") is True and not detail.get("locked_for_user", True)
        and not detail.get("time_limit") and not detail.get("access_code") and not detail.get("has_access_code")
        and not detail.get("ip_filter") and not detail.get("one_question_at_a_time")
        and not detail.get("require_lockdown_browser") and not detail.get("require_lockdown_browser_for_results")
        and detail.get("quiz_type") in ("assignment", "practice_quiz"))

async def questions(client, sid):
    path = f"/api/v1/quiz_submissions/{int(sid)}/questions"
    seen, out = set(), []
    for _ in range(50):
        absolute = urljoin(client.base_url, path)
        if (urlsplit(absolute).scheme != urlsplit(client.base_url).scheme
                or urlsplit(absolute).netloc != urlsplit(client.base_url).netloc or absolute in seen):
            raise CanvasError("問題のページ送りが不正です")
        seen.add(absolute)
        res = await client._get(path)
        body = res.json()
        rows = body.get("quiz_submission_questions") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            raise CanvasError("問題を取得できません")
        out.extend(rows)
        path = next_link(res.headers.get("link"))
        if not path:
            if len({str(q.get("id")) for q in out}) != len(out):
                raise CanvasError("問題が重複しています")
            return out
    raise CanvasError("問題の全ページを取得できません")

def normalize(q, position):
    kind = q.get("question_type")
    choices = [{"id": str(a["id"]), "item_body": a.get("html") or a.get("text") or ""} for a in q.get("answers") or []]
    slug = {"multiple_choice_question": "choice", "true_false_question": "choice", "multiple_answers_question": "multi-answer",
        "numerical_question": "numeric", "short_answer_question": "essay", "essay_question": "essay",
        "text_only_question": "no-interaction", "fill_in_multiple_blanks_question": "rich-fill-blank", "multiple_dropdowns_question": "rich-fill-blank"}.get(kind, "unsupported")
    body = q.get("question_text") or ""
    data = {}
    if slug in ("choice", "multi-answer"):
        data["choices"] = choices
    if slug == "rich-fill-blank":
        soup = BeautifulSoup(body, "html.parser")
        markers = list(dict.fromkeys(re.findall(r"\[([A-Za-z0-9_]+)\]", soup.get_text())))
        candidates = set(markers)
        if isinstance(q.get("answer"), dict): candidates.update(q["answer"])
        candidates.update(str(a["blank_id"]) for a in q.get("answers") or [] if a.get("blank_id") is not None)
        digests = {hashlib.md5(f"dropdown,{name},instructure-key".encode()).hexdigest(): name for name in candidates}
        names, unresolved = [], False
        for control in soup.select("input[name], select[name]"):
            match = re.fullmatch(rf"question_{int(q['id'])}_([0-9a-f]{{32}})", control.get("name", ""))
            if not match:
                unresolved = True
                continue
            name = digests.get(match[1])
            if not name:
                unresolved = True
                continue
            names.append(name)
            span = soup.new_tag("span", id=f"blank_{name}")
            control.replace_with(span)
        names = list(dict.fromkeys(names + markers))
        if unresolved or not names:
            slug = "unsupported"
        data["blanks"] = [{"id": n, "answer_type": "dropdown" if kind == "multiple_dropdowns_question" else "openEntry",
            "choices": [c for c, a in zip(choices, q.get("answers") or []) if str(a.get("blank_id")) == n]} for n in names]
        body = str(soup)
        for n in markers:
            body = body.replace(f"[{n}]", f'<span id="blank_{n}"></span>')
    return {"position": position, "question_number": position + 1, "item": {"id": str(q["id"]), "item_body": body,
        "interaction_type": {"slug": slug}, "interaction_data": data, "properties": {"classic_type": kind}}}

def response_value(q):
    value = q.get("answer")
    if q.get("question_type") in ("multiple_choice_question", "true_false_question"):
        return str(value) if value is not None else None
    if q.get("question_type") == "multiple_answers_question":
        return [str(v) for v in value] if isinstance(value, list) else None
    if q.get("question_type") in ("fill_in_multiple_blanks_question", "multiple_dropdowns_question"):
        return [{"id": k, "value": str(v) if v is not None else None, "type": "Text"} for k,v in value.items()] if isinstance(value, dict) else None
    if q.get("question_type") == "short_answer_question" and isinstance(value, str):
        # Canvas はただの文字で持つ。画面と下書きは記述と同じ HTML の段落なので、そろえて返す
        return f"<p>{html_lib.escape(value, quote=False)}</p>" if value.strip() else ""
    return str(value) if isinstance(value, (str, int, float)) else None

def question_count(rows):
    return sum(q.get("question_type") != "text_only_question" for q in rows)


def validate_answers(rows, incoming):
    by_id = {str(q["id"]): q for q in rows}
    if len({str(a["id"]) for a in incoming}) != len(incoming):
        raise CanvasError("回答の問題IDが重複しています")
    out = []
    if any(q.get("question_type") not in SUPPORTED or normalize(q, pos)["item"]["interaction_type"]["slug"] == "unsupported" for pos, q in enumerate(rows)):
        raise CanvasError("未対応の問題形式があります。Canvasで受けてください")
    numbers, count = {}, 0
    for q in rows:
        count += q.get("question_type") != "text_only_question"
        numbers[str(q["id"])] = count
    for a in incoming:
        q = by_id.get(str(a["id"]))
        if q is None: raise CanvasError("回答の問題が一致しません")
        kind, value = q["question_type"], a["answer"]
        allowed = {str(c["id"]) for c in q.get("answers") or []}
        if kind in ("multiple_choice_question", "true_false_question"):
            if str(value) not in allowed: raise CanvasError("選択肢が一致しません")
            value = int(value)
        elif kind == "multiple_answers_question":
            if not isinstance(value, list) or any(str(v) not in allowed for v in value): raise CanvasError("選択肢が一致しません")
            value = [int(v) for v in value]
        elif kind in ("fill_in_multiple_blanks_question", "multiple_dropdowns_question"):
            names = {b["id"] for b in normalize(q, 0)["item"]["interaction_data"]["blanks"]}
            if not isinstance(value, dict) or set(value) - names: raise CanvasError("空欄が一致しません")
            if kind == "multiple_dropdowns_question":
                for k, v in value.items():
                    if str(v) not in {str(c["id"]) for c in q.get("answers") or [] if str(c.get("blank_id")) == k}: raise CanvasError("空欄の選択肢が一致しません")
                value = {k: int(v) for k,v in value.items()}
            elif any(not isinstance(v, str) or len(v) > 16384 for v in value.values()): raise CanvasError("空欄の回答が不正です")
        elif kind == "numerical_question":
            if not isinstance(value, str): raise CanvasError("数値の回答が不正です")
            where = f"問{numbers[str(q['id'])]}"
            if not value.strip():
                # 空欄は未回答として送らない。保存済みの値があると、送らないだけでは消えないので止める
                if q.get("answer") not in (None, ""):
                    raise InvalidAnswer(f"{where}はCanvasに保存済みの回答があり、アプリでは空に戻せません。数値を入れるか、Canvasで続きを受けてください")
                continue
            value = clean_number(value)
            if value is None: raise InvalidAnswer(f"{where}に数値を入力してください（例：12、-3.5）")
        elif kind in ("short_answer_question", "essay_question"):
            if not isinstance(value, str): raise CanvasError("回答が不正です")
            if len(value) > 16384: raise InvalidAnswer(f"問{numbers[str(q['id'])]}の回答が長すぎます")
            if kind == "short_answer_question": value = BeautifulSoup(value, "html.parser").get_text()
        else: continue
        out.append({"id": int(q["id"]), "answer": value})
    return out

async def read_result(client, course_id, assignment_id):
    qid = await quiz_id(client, course_id, assignment_id)
    detail = await client.fetch_quiz_detail(course_id, qid)
    if detail.get("quiz_type") in ("survey", "graded_survey"):
        return {"status": "excluded", "monitor_reason": "survey"}
    raw_types = detail.get("question_types")
    types = set(raw_types) if isinstance(raw_types, list) and all(isinstance(t, str) for t in raw_types) else set()
    subjective = {"essay", "essay_question", "file_upload", "file_upload_question"}
    if types & subjective and types <= subjective | {"text_only", "text_only_question"}:
        return {"status": "excluded", "monitor_reason": "subjective_only"}
    sub = await client.fetch_classic_quiz_submission(course_id, qid)
    if not sub or sub.get("workflow_state") not in COMPLETED:
        return {"status": "unsubmitted"}
    # 「みんなの回答」用の本人の回答と得点。結果画面・問題一覧が非表示でも、提出履歴から読める。
    history: list = []
    try:
        if type(detail.get("assignment_id")) is int:
            history = await client.fetch_submission_data(course_id, detail["assignment_id"])
    except (CanvasError, ValueError):
        pass  # 読めなければ回答なしのまま（結果の判定は続ける）
    from .new_quizzes import normalize_classic
    info = normalize_classic(detail, sub)
    extra: dict = {"responses": [], "graded": sub.get("workflow_state") == "complete",
        "attempts": info["attempts"], "lock_at": detail.get("lock_at"),
        "score": sub.get("kept_score") if sub.get("kept_score") is not None else sub.get("score"),
        "points_possible": detail.get("points_possible") if detail.get("points_possible") is not None else sub.get("quiz_points_possible")}
    rows: list = []

    def responses():
        # 選択肢のIDは、問題一覧が読めた時だけ文字に直せる
        return add_question_bodies(classic_history_responses(history, rows), rows)
    try:
        rows = await questions(client, sub["id"])
        kinds = {q.get("question_type") for q in rows if q.get("question_type") != "text_only_question"}
        if (type(detail.get("question_count")) is int and detail["question_count"] == question_count(rows)
                and kinds and kinds <= {"essay_question", "file_upload_question"}):
            return {"status": "excluded", "monitor_reason": "subjective_only", "submitted_at": sub.get("finished_at")}
        extra["responses"] = responses()
        # Result URL is checked before requesting a one-use authenticated session.
        url = sub.get("result_url")
        expected = f"/courses/{course_id}/quizzes/{qid}/history"
        if (not isinstance(url, str) or urlsplit(url).scheme != urlsplit(client.base_url).scheme
                or urlsplit(url).netloc != urlsplit(client.base_url).netloc or urlsplit(url).path != expected):
            return {"status": "restricted", "monitor_reason": "results_hidden", **extra}
        session_url = await client.create_session_url(url)
        html = await client.fetch_launch_page(session_url)
    except (CanvasForbidden, CanvasNotFound):
        extra["responses"] = responses()
        return {"status": "restricted", "monitor_reason": "results_hidden", **extra}
    result = extract_result(rows, html)
    result.update(extra)
    result["submitted_at"] = sub.get("finished_at")
    if type(detail.get("question_count")) is not int or detail["question_count"] != question_count(rows):
        result["all_correct"] = False
    return result

def extract_result(rows, html):
    soup = BeautifulSoup(html, "html.parser")
    answers, complete = [], question_count(rows) > 0
    for pos, q in enumerate(rows):
        if q.get("question_type") == "text_only_question": continue
        node = soup.select_one(f"#question_{int(q['id'])}")
        if not node or "question" not in node.get("class", []):
            complete = False
            continue
        correct = "correct" in node.get("class", []) and q.get("correct") is True
        complete &= correct
        # Only explicit, visible correct-answer elements; never infer from a score.
        texts = []
        for a in node.select(".answer.correct_answer"):
            text = a.select_one(".answer_html") or a.select_one(".answer_text")
            value = text.get_text(" ", strip=True) if text else ""
            if not value:
                field = a.select_one('input[name="answer_text"]')
                if field: value = field.get("value", "")
            if not value:
                exact = a.select_one(".answer_exact")
                lower, upper = a.select_one(".answer_range_start"), a.select_one(".answer_range_end")
                if exact: value = exact.get_text(strip=True)
                elif lower and upper: value = f"{lower.get_text(strip=True)} ～ {upper.get_text(strip=True)}"
            if value:
                blank = a.select_one(".blank_id")
                label = blank.get_text(strip=True) if blank else ""
                texts.append(f"{label}：{value}" if label and label != "none" else value)
        if texts:
            si = normalize(q, pos)
            answers.append({"identity": identity(si["item"], si), "response": None, "verified": True,
                "lines": [{"label": "", "answers": list(dict.fromkeys(texts))}]})
    return {"status": "available" if answers else "no_answers", "answers": answers,
            "all_correct": bool(complete and answers), "monitor_reason": None if answers else "no_visible_answers"}
