"""未受験の New Quizzes だけを対象にする。開始以降の通信は再試行しない。"""
import asyncio
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
from uuid import uuid4

import httpx
from sqlalchemy import select, update

from ..api.submit import _own_token
from ..canvas import new_quizzes as nq
from ..canvas.client import CanvasClient, next_link
from ..models import (Assignment, CanvasLink, Course, QuizAutoAttempt, QuizResultSnapshot, User,
                      UserAssignmentState, UserCourse)
from .quiz_results import run_quiz_results_job
from ..push import send_to_user
from ..quiz_answers import identity, shared_catalog

log = logging.getLogger(__name__)

# 受験開始の途中（starting）でサーバーが止まった記録を、中断とみなすまでの時間。
# 開始から送信直前までの待ちは最長でも約90秒と通信分なので、動いている処理とは重ならない
ABANDONED_AFTER = timedelta(minutes=3)
JST = timezone(timedelta(hours=9))

# 対象外の設定（時間制限など）・通信の失敗が続く小テストは、次に確かめるまでの間隔を2倍ずつ延ばす。
# {(利用者, 課題): (次に確かめる時刻, 続いた回数)}。メモリだけなので、再起動すれば最初から数え直す
RETRY_MAX = timedelta(minutes=30)
_retry: dict[tuple[int, str], tuple[datetime, int]] = {}


def retry_delay(count, now, due_at):
    """1分から2倍ずつ、最大30分。締切が近い時は残り時間の半分までにして、直前の変更を見落とさない。"""
    delay = min(timedelta(minutes=2 ** min(count, 10)), RETRY_MAX)
    if due_at is not None:
        delay = min(delay, (due_at - now) / 2)
    return max(delay, timedelta(0))


# Canvasが取得ごとに発行する画像の署名だけを比較から外す。
# ホスト・パス・画像名・追加パラメーターが異なる場合は一致させない。
_IMAGE = re.compile(
    r'(<img\b[^<>]*?\ssrc="https://inst-fs-sin-prod\.inscloudgate\.net/files/'
    r'[a-zA-Z0-9._/-]+\.png\?token=)[^"&\s<>]+(?=")'
)


def stable_body(body):
    return _IMAGE.sub(r'\1', body)


def verified(catalog):
    if not catalog or not catalog["all_correct_detected"] or catalog["conflicts"]:
        return []
    unique = {}
    for answer in catalog["answers"]:
        if answer["response"] is None:
            continue
        ident = answer["identity"]
        ident = dict(ident, body=stable_body(ident["body"]))
        key = json.dumps(ident, sort_keys=True)
        value = json.dumps(answer["response"], sort_keys=True)
        if key in unique and unique[key] != value:
            return []  # 署名の違いで隠れていた正答の競合
        unique[key] = value
    return [dict(identity=json.loads(k), response=json.loads(unique[k])) for k in sorted(unique)]


def answer_key(ident, response):
    return json.dumps([dict(ident, body=stable_body(ident["body"])), response], sort_keys=True)


def answer_sources(factory, aid, since):
    """今回読み直せた正答を、誰が答えていたか。[(利用者ID, 表示名, 提出時刻, 正答の印の集合)] を提出の早い順に返す。

    運用者がサーバーのログで確かめるためだけに使う（API・通知には出さない）。失敗しても提出は止めない。
    """
    try:
        with factory() as db:
            rows = db.execute(select(QuizResultSnapshot, User.display_name)
                .join(User, User.id == QuizResultSnapshot.user_id)
                .outerjoin(CanvasLink, CanvasLink.user_id == User.id)
                .where(QuizResultSnapshot.assignment_id == aid, QuizResultSnapshot.status == "available",
                       QuizResultSnapshot.checked_at >= since,
                       (CanvasLink.status == "ok") | User.is_admin.is_(True))).all()
            found = [(row.user_id, " ".join(name.split()), row.submitted_at,
                      {answer_key(a["identity"], a["response"]) for a in json.loads(row.payload)
                       if a["identity"].get("version") == 2 and a["response"] is not None})
                     for row, name in rows]
        return sorted(found, key=lambda s: (s[2] is None, s[2] or since, s[0]))
    except Exception as exc:
        log.warning("正答の元の確認に失敗 assignment=%s error=%s", aid, type(exc).__name__)
        return []


def log_sources(key, sources, items, entries):
    """提出に使った答えと同じ正答を持っていた人を、提出の早い順に残す。答えの中身は書かない。"""
    try:
        responses = {e["position"]: e["userResponse"]["value"] for e in entries}
        used = {answer_key(identity(row["item"], row), responses[row["position"]])
                for row in items if row["position"] in responses}
        parts = []
        for uid, name, at, keys in sources:
            if n := len(used & keys):
                when = at.astimezone(JST).strftime("%m/%d %H:%M:%S") if at else "時刻不明"
                parts.append(f"{name}(id={uid}) {n}/{len(used)}問 {when}提出")
        log.info("小テスト自動提出の正答元 user=%s assignment=%s sources=[%s]", *key, "、".join(parts) or "不明")
    except Exception as exc:
        log.warning("正答の元の記録に失敗 user=%s assignment=%s error=%s", *key, type(exc).__name__)


def stable_items(items):
    return [dict(row, item=dict(row["item"], item_body=stable_body(row["item"].get("item_body") or "")))
            for row in items]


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
        answers = verified(catalog)
        token, _ = _own_token(db, user, settings)
        if token and answers:
            return token, db.get(Assignment, aid).course_id, answers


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
    """対象外と分かって何もしなかった時は False を返す（呼び出し側が次に確かめる間隔を延ばす）。"""
    uid, aid = key
    _, cid, answers = initial
    number = int(aid.removeprefix("assignment:"))
    sub = await client.fetch_my_submission(cid, number)
    if sub.get("workflow_state") != "unsubmitted" or sub.get("attempt") or sub.get("submitted_at") or sub.get("excused"):
        return False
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
        return False
    base, headers, qid = quiz_access(ps)
    session = await get(base, headers)
    info = nq.normalize_new(ps, session, launch.get("participant_params"))
    if (not nq.in_app_support(info)[0] or session["quiz"].get("has_time_limit") is not False
            or info["attempts"]["remaining"] == 0 or not info["question_count"]):
        return False
    if not active(info):
        return
    # 保存された過去の正答だけでは開始しない。今回読み直せた回答だけを使う。
    since = datetime.now(timezone.utc)
    fresh = await run_quiz_results_job(factory, settings=settings, assignment_id=aid)
    answers = [a for a in verified(fresh) if a in answers]
    if not answers or not active(info):
        return
    sources = await asyncio.to_thread(answer_sources, factory, aid, since)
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
        items = stable_items(await questions(http, base, headers))
        try:
            entries = match(items, info["question_count"], answers)
        except ValueError:
            return
        if items != stable_items(await questions(http, base, headers)):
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
        # POST直前に永続化。通信切断・再起動後も、以降は提出状況のGETだけを行う。
        with factory() as db:
            attempt = db.get(QuizAutoAttempt, key)
            if not attempt or attempt.status != "starting":
                return
            attempt.status = "verifying"
            db.commit()
        status = "verifying"
        log_sources(key, sources, items, entries)
        res = await http.post(base + "/submit", headers=headers, json={
            "session_item_responses": entries, "submission_source": f"browser_session_id:{uuid4()}"})
        if res.status_code in (200, 204):
            (await http.patch(url, headers=auth)).raise_for_status()
    finally:
        if status == "verifying":
            await confirm(factory, key, client, cid)
        else:
            await asyncio.to_thread(record, factory, key, status)


async def confirm(factory, key, client, cid, *, now=None):
    """提出時刻と状態の両方が揃うまで待つ。結果不明でも再送しない。"""
    now = now or datetime.now(timezone.utc)
    with factory() as db:
        attempt = db.get(QuizAutoAttempt, key)
        if not attempt or attempt.status != "verifying":
            return
        warn_at = attempt.created_at + timedelta(minutes=4)
        due = db.get(Assignment, key[1]).due_at
        if due:
            warn_at = min(warn_at, max(attempt.created_at + timedelta(seconds=60),
                                       due - timedelta(minutes=2)))
    try:
        sub = await client.fetch_my_submission(cid, int(key[1].split(":")[1])) if client else {}
    except Exception as exc:
        log.warning("提出確認待ち user=%s assignment=%s error=%s", *key, type(exc).__name__)
        sub = {}
    if sub.get("submitted_at") and sub.get("workflow_state") in ("submitted", "graded", "pending_review"):
        await asyncio.to_thread(record, factory, key, "submitted")
    elif now >= warn_at:
        await asyncio.to_thread(record, factory, key, "unknown")


async def reconcile(factory, settings):
    # 締切後、受験設定の変更後、正答共有データの失効後も送信済みの結果を確認する。
    with factory() as db:
        keys = db.execute(select(QuizAutoAttempt.user_id, QuizAutoAttempt.assignment_id)
                          .where(QuizAutoAttempt.status == "verifying")).all()
    for uid, aid in keys:
        try:
            with factory() as db:
                user = db.get(User, uid)
                cid = db.get(Assignment, aid).course_id
                token, _ = _own_token(db, user, settings)
            if token:
                async with CanvasClient(settings.canvas_base_url_clean, token) as client:
                    await confirm(factory, (uid, aid), client, cid)
            else:
                await confirm(factory, (uid, aid), None, cid)
        except Exception as exc:
            log.warning("提出確認エラー user=%s assignment=%s error=%s", uid, aid, type(exc).__name__)


def record(factory, key, status):
    uid, aid = key
    with factory() as db:
        previous = "starting" if status == "stopped" else "verifying"
        changed = db.execute(update(QuizAutoAttempt).where(
            QuizAutoAttempt.user_id == uid, QuizAutoAttempt.assignment_id == aid,
            QuizAutoAttempt.status == previous).values(status=status))
        if changed.rowcount != 1:
            return
        title = db.get(Assignment, aid).title
        db.commit()
        log.info("小テスト自動提出の結果 user=%s assignment=%s status=%s", uid, aid, status)
        message = {"submitted": "小テストを自動提出しました", "unknown": "提出の反映を確認できません。Canvasで確認してください",
                   "stopped": "自動提出を停止しました。受験状況を確認してください"}[status]
        send_to_user(db, uid, title=message, body=title, url=f"/a/{quote(aid, safe='')}/take", tag=f"auto-{aid}")
        db.commit()


def stop_abandoned(factory, *, now=None):
    """受験開始の途中でサーバーが止まり、残ったままの記録を「停止」にして本人に知らせる。

    提出の送信は verifying にしてから行うので、starting の間は提出していない。やり直しもしない。
    """
    now = now or datetime.now(timezone.utc)
    with factory() as db:
        keys = db.execute(select(QuizAutoAttempt.user_id, QuizAutoAttempt.assignment_id).where(
            QuizAutoAttempt.status == "starting", QuizAutoAttempt.created_at <= now - ABANDONED_AFTER)).all()
    for key in keys:
        try:
            log.warning("途中で止まった自動提出を停止にした user=%s assignment=%s", *key)
            record(factory, tuple(key), "stopped")
        except Exception as exc:
            log.warning("途中で止まった自動提出の記録に失敗 user=%s assignment=%s error=%s", *key, type(exc).__name__)


async def run_auto(factory, settings):
    await asyncio.to_thread(stop_abandoned, factory)
    await reconcile(factory, settings)
    if not settings.quiz_sharing_enabled or not settings.quiz_in_app_enabled:
        return
    with factory() as db:
        due = {(uid, aid): at for uid, aid, at in db.execute(candidates().add_columns(Assignment.due_at))}
    for key in [k for k in _retry if k not in due]:
        del _retry[key]
    for key in due:
        until, count = _retry.get(key, (None, 0))
        if until and datetime.now(timezone.utc) < until:
            continue
        result = None
        try:
            initial = context(factory, settings, key)
            if initial:
                async with CanvasClient(settings.canvas_base_url_clean, initial[0]) as client, httpx.AsyncClient(timeout=nq.TIMEOUT) as http:
                    result = await execute(factory, settings, key, http, client, initial)
        except Exception as exc:
            result = False
            log.warning("小テスト自動提出停止 user=%s assignment=%s error=%s", *key, type(exc).__name__)
        if result is False:
            now = datetime.now(timezone.utc)
            _retry[key] = (now + retry_delay(count, now, due[key]), count + 1)
        else:
            _retry.pop(key, None)
