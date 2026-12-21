"""未受験の New Quizzes だけを対象にする。開始以降の通信は再試行しない。"""
import asyncio
import logging
import time
from datetime import datetime, timezone
from urllib.parse import quote
from uuid import uuid4

import httpx
from sqlalchemy import select

from ..api.submit import _own_token
from ..canvas import new_quizzes as nq
from ..canvas.client import CanvasClient, next_link
from ..models import (Assignment, Course, QuizAutoAttempt, QuizResultSnapshot, User,
                      UserAssignmentState, UserCourse)
from .quiz_results import run_quiz_results_job
from ..push import send_to_user
from ..quiz_answers import identity, shared_catalog

log = logging.getLogger(__name__)


def active(info):
    now = datetime.now(timezone.utc)
    return (not info.get("unlock_at") or info["unlock_at"] <= now) and all(
        not info.get(k) or now < info[k] for k in ("due_at", "lock_at"))


def candidates():
    now = datetime.now(timezone.utc)
    return (select(User.id, Assignment.id)
        .join(UserCourse, UserCourse.user_id == User.id)
        .join(Course, Course.id == UserCourse.course_id)
        .join(Assignment, Assignment.course_id == Course.id)
        .where(User.quiz_auto_submit.is_(True), Course.is_active, ~Course.is_hidden,
               Assignment.quiz_kind == "new", Assignment.deleted_at.is_(None),
               Assignment.due_at > now, (Assignment.unlock_at.is_(None) | (Assignment.unlock_at <= now)),
               Assignment.id.in_(select(QuizResultSnapshot.assignment_id).where(
                   QuizResultSnapshot.all_correct, QuizResultSnapshot.status == "available")))
        .order_by(Assignment.due_at))


def context(factory, settings, key, *, claimed=False):
    uid, aid = key
    with factory() as db:
        if not db.execute(candidates().where(User.id == uid, Assignment.id == aid)).first():
            return
        user = db.get(User, uid)
        if settings.quiz_in_app_admin_only and not user.is_admin:
            return
        state = db.get(UserAssignmentState, key)
        if state and (state.done_at or state.muted_at):
            return
        attempt = db.get(QuizAutoAttempt, key)
        if (attempt is not None) != claimed or (attempt and attempt.status != "starting"):
            return
        catalog = shared_catalog(db, aid, datetime.now(timezone.utc))
        if not catalog["all_correct_detected"] or catalog["conflicts"]:
            return
        answers = [a for a in catalog["answers"] if a["response"] is not None]
        token, _ = _own_token(db, user, settings)
        if token and answers:
            return token, db.get(Assignment, aid).course_id, sorted(answers, key=lambda a: a["identity"]["id"])


def match(items, count, answers):
    if type(count) is not int or not count or len(items) != count:
        raise ValueError("count")
    positions, ids, entries = set(), set(), []
    for row in items:
        pos, item = row["position"], row["item"]
        if type(pos) is not int or pos < 0 or pos in positions or not item.get("id"):
            raise ValueError("position")
        positions.add(pos)
        ident = identity(item, row)
        if ident["slug"] == "no-interaction":
            continue
        valid = [a for a in answers if a["identity"] == ident and a["response"] is not None]
        if len(valid) != 1 or ident["id"] in ids or ident["slug"] not in {
                "choice", "true-false", "multi-answer", "matching", "rich-fill-blank", "fill-blank", "numeric"}:
            raise ValueError("identity")
        ids.add(ident["id"])
        entries.append(dict(position=pos, itemId=item["id"], userResponse={"value": valid[0]["response"]}))
    if not entries:
        raise ValueError("empty")
    return sorted(entries, key=lambda e: e["position"])


def quiz_access(data):
    host = nq.allowed_origin(data["host"])
    if not data["token"] or not data["quiz_api_quiz_session_id"]:
        raise ValueError("session")
    qid = str(data["quiz_api_quiz_session_id"])
    return host + "/api/quiz_sessions/" + quote(qid, safe=""), {
        "Authorization": data["token"], "AuthType": "Signature"}, qid


async def questions(http, base, headers):
    items, url = [], base + "/session_items"
    for _ in range(50):
        if nq.allowed_origin(url) != nq.allowed_origin(base) or url.split("?")[0] != base + "/session_items":
            raise ValueError("page")
        res = (await http.get(url, headers=headers)).raise_for_status()
        items.extend(res.json())
        url = next_link(res.headers.get("link"))
        if not url:
            return items
    raise ValueError("pagination")


async def execute(factory, settings, key, http, client, initial):
    uid, aid = key
    _, cid, answers = initial
    number = int(aid.removeprefix("assignment:"))
    sub = await client.fetch_my_submission(cid, number)
    if sub.get("workflow_state") != "unsubmitted" or sub.get("attempt") or sub.get("submitted_at") or sub.get("excused"):
        return
    launch = await nq.launch_new_quizzes(client, cid, number, http=http)
    url = launch["lti_origin"] + "/api/participant_sessions/" + quote(launch["participant_session_id"], safe="")
    auth = {"Authorization": "Bearer " + launch["access_token"], "X-Domain": launch["account_uuid"]}

    async def get(path, headers):
        return (await http.get(path, headers=headers)).raise_for_status().json()

    ps = await get(url, auth)
    def pending(data):
        count = data.get("completed_attempt_count")
        return data["participant_session"]["status"] == "pending" and type(count) is int and count == 0

    if not pending(ps):
        return
    base, headers, qid = quiz_access(ps)
    session = await get(base, headers)
    info = nq.normalize_new(ps, session, launch.get("participant_params"))
    if (not nq.in_app_support(info)[0] or session["quiz"].get("has_time_limit") is not False
            or info["attempts"]["remaining"] == 0 or not info["question_count"] or not active(info)):
        return
    # 保存された過去の正答だけでは開始しない。今回読み直せた回答だけを使う。
    fresh = await run_quiz_results_job(factory, settings=settings, assignment_id=aid)
    if not fresh or not fresh["all_correct_detected"] or fresh["conflicts"]:
        return
    answers = [a for a in fresh["answers"] if a["response"] is not None and a in answers]
    if not answers or not active(info):
        return
    latest = await get(url, auth)
    if not pending(latest) or str(latest["quiz_api_quiz_session_id"]) != qid or context(factory, settings, key) != initial:
        return
    # 複合主キーで多重起動を防ぐ。通信結果が不明でもこの記録を残す。
    with factory() as db:
        db.add(QuizAutoAttempt(user_id=uid, assignment_id=aid))
        db.commit()
    status = "stopped"
    try:
        (await http.patch(url, headers=auth)).raise_for_status()
        take = (await http.post(url + "/take", headers=auth)).raise_for_status().json()
        target, headers, current = quiz_access(take)
        if target != base or current != qid:
            return
        (await http.post(base + "/take", headers=headers)).raise_for_status()
        for _ in range(45):
            current_session = await get(base, headers)
            if current_session["status"] == "in_progress":
                break
            if current_session["status"] in ("failed_to_start", "failure", "graded", "needs_grading"):
                return
            await asyncio.sleep(2)
        else:
            return
        items = await questions(http, base, headers)
        try:
            entries = match(items, info["question_count"], answers)
        except ValueError:
            return
        if items != await questions(http, base, headers):
            return
        resume = await get(base + "/session_item_responses/resume_data", headers)
        if not isinstance(resume, list) or any(r.get("user_response") for r in resume):
            return
        final = await get(base, headers)
        check = nq.normalize_new(ps, final, launch.get("participant_params"))
        if (final["status"] != "in_progress" or check != info or not active(check)
                or final["quiz"].get("has_time_limit") is not False
                or context(factory, settings, key, claimed=True) != initial):
            return
        stamp = int(time.time() * 1000)
        for entry in entries:
            entry.update(clientTimestamp=stamp, quizSessionId=qid, id=f"{qid}_{entry['position']}")
        status = "unknown"
        res = await http.post(base + "/submit", headers=headers, json={
            "session_item_responses": entries, "submission_source": f"browser_session_id:{uuid4()}"})
        if res.status_code in (200, 204):
            (await http.patch(url, headers=auth)).raise_for_status()
            status = "submitted"
    finally:
        await asyncio.to_thread(record, factory, key, status)


def record(factory, key, status):
    uid, aid = key
    with factory() as db:
        attempt = db.get(QuizAutoAttempt, key)
        if not attempt:
            return
        attempt.status = status
        title = db.get(Assignment, aid).title
        db.commit()
        message = {"submitted": "小テストを自動提出しました", "unknown": "提出結果をCanvasで確認してください",
                   "stopped": "自動提出を停止しました。受験状況を確認してください"}[status]
        send_to_user(db, uid, title=message, body=title, url=f"/a/{quote(aid, safe='')}/take", tag=f"auto-{aid}")
        db.commit()


async def run_auto(factory, settings):
    if not settings.quiz_sharing_enabled or not settings.quiz_in_app_enabled:
        return
    with factory() as db:
        keys = [tuple(row) for row in db.execute(candidates())]
    for key in keys:
        try:
            initial = context(factory, settings, key)
            if initial:
                async with CanvasClient(settings.canvas_base_url_clean, initial[0]) as client, httpx.AsyncClient(timeout=nq.TIMEOUT) as http:
                    await execute(factory, settings, key, http, client, initial)
        except Exception as exc:
            log.warning("小テスト自動提出停止 user=%s assignment=%s error=%s", *key, type(exc).__name__)
