"""全連携ユーザーの公開済み結果を最大3ユーザー並列で取得。監視から受験開始・提出しない。"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import zlib
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from sqlalchemy import select

from ..canvas.client import CanvasClient, CanvasAuthError, CanvasRateLimited, parse_dt
from ..canvas.new_quizzes import QuizLocked
from ..canvas.quiz_results import reader
from ..canvas.classic_quizzes import read_result as read_classic_result
from ..canvas.token_crypto import decrypt_token
from ..config import get_settings
from ..locks import loop_lock
from ..models import (Assignment, CanvasLink, QuizAnswerNotice, QuizAutoAttempt, QuizMonitorState,
                      QuizResultSnapshot, User, UserCourse)
from ..push import send_to_user
from ..quiz_answers import shared_catalog
from .notify import in_quiet_hours
from .sync import admin_user_id
from . import state

logger = logging.getLogger(__name__)
_notice_lock = threading.Lock()
NOTICE_STARTED_AT = "quiz_answer_notice_started_at"
SLOW_RECHECK_MINUTES = 10
ANSWER_RECHECK_MINUTES = 30
ANSWER_RECHECK_SPREAD = 10  # 取り直しの間隔は 30±10 分。人・小テストごとに固定でずらし、同じ周への集中を防ぐ


def recheck_interval(user_id, assignment_id):
    offset = zlib.crc32(f"{user_id}:{assignment_id}".encode()) % (2 * ANSWER_RECHECK_SPREAD + 1) - ANSWER_RECHECK_SPREAD
    return timedelta(minutes=ANSWER_RECHECK_MINUTES + offset)


def _notice_start(db, now):
    started = state.get_dt(db, NOTICE_STARTED_AT)
    if started is None:
        started = now
        state.set_dt(db, NOTICE_STARTED_AT, started)
    return started


def ensure_notice_start(factory, *, now=None):
    """最初の有効化時刻を固定する。再起動・再同期では変更しない。"""
    with _notice_lock, factory() as db:
        started = _notice_start(db, now or datetime.now(timezone.utc))
        db.commit()
        return started



def revision(a):
    return [a.quiz_kind, a.quiz_version, str(a.canvas_updated_at), str(a.due_at), str(a.unlock_at), a.quiz_conditions]


def graded_conditions(a, result):
    if not result.get("graded") or _number(result.get("grade_score", result.get("score"))) is None:
        return None
    conditions = a.quiz_conditions or {}
    allowed = conditions.get("allowed_attempts")
    attempts = result.get("attempts") or {}
    remaining = attempts.get("remaining")
    used = result.get("attempt")
    if attempts.get("unlimited") or attempts.get("max") == -1:
        remaining = None
    elif remaining is None and type(allowed) is int and allowed > 0 and type(used) is int:
        remaining = max(0, allowed - used)
    lock = result.get("lock_at") or conditions.get("lock_at")
    return {"revision": revision(a), "remaining": remaining, "lock_at": str(lock) if lock else None}


def plan(factory, settings, now, assignment_id=None):
    with factory() as db:
        out = []
        owner = admin_user_id(db)
        completed = set()
        # 「みんなの回答」が有効な間は、全問正解が確定しても取得を省かない（他の人の回答が集まらなくなるため）
        if assignment_id is None and not settings.quiz_answer_sharing_enabled:
            candidates = db.scalars(select(QuizResultSnapshot.assignment_id).where(
                QuizResultSnapshot.status == "available", QuizResultSnapshot.all_correct.is_(True)).distinct())
            for aid in candidates:
                catalog = shared_catalog(db, aid, now)
                if catalog["all_correct_detected"] and not catalog["conflicts"]:
                    completed.add(aid)
        for user in db.execute(select(User).order_by(User.id)).scalars():
            if not user.quiz_sharing_allowed:
                continue
            state = db.get(QuizMonitorState, user.id)
            if state and state.retry_after and state.retry_after > now:
                continue
            link = db.get(CanvasLink, user.id)
            if link and link.status == "ok":
                try:
                    token = decrypt_token(link.token_enc, settings.canvas_token_key)
                except Exception:
                    continue
            elif user.id == owner and settings.canvas_token:
                token = settings.canvas_token
            else:
                continue
            tasks = []
            assignments = db.execute(select(Assignment).join(UserCourse, UserCourse.course_id == Assignment.course_id)
                .where(UserCourse.user_id == user.id, Assignment.quiz_kind.in_(("new", "classic")), Assignment.deleted_at.is_(None))
                .order_by(Assignment.course_id, Assignment.id)).scalars()
            for a in assignments:
                if assignment_id is not None and a.id != assignment_id:
                    continue
                prefix, _, number = a.id.partition(":")
                if prefix not in ("assignment", "quiz") or not number.isdigit():
                    continue
                row = db.get(QuizResultSnapshot, (user.id, a.id))
                changed = False
                if row and row.graded_conditions and assignment_id is None:
                    graded = row.graded_conditions
                    changed = graded["revision"] != revision(a)
                    lock = parse_dt(graded["lock_at"])
                    if not changed and (graded["remaining"] == 0 or (lock and lock < now)):
                        continue
                if a.id in completed and not changed:
                    continue
                if row and not changed:
                    if assignment_id is None and row.status == "excluded":
                        continue
                    # Explicit refresh bypasses classification delays, but not auth/rate-limit backoff.
                    force_slow = assignment_id is not None and row.status in ("restricted", "no_answers", "excluded")
                    if row.retry_after and row.retry_after > now and not force_slow:
                        continue
                    # 回答を取得済みの人は、毎分ではなく一定間隔でだけ取り直す（採点の変更を拾う）
                    if (settings.quiz_answer_sharing_enabled and assignment_id is None and row.responses is not None
                            and row.status in ("available", "no_answers", "restricted")
                            and row.checked_at > now - recheck_interval(user.id, a.id)):
                        continue
                tasks.append((a.course_id, a.id, int(number), a.quiz_kind))
            if tasks:
                out.append((user.id, token, tasks))
        return out


def _number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def store_result(factory, uid, aid, result, now):
    with factory() as db:
        a = db.get(Assignment, aid)
        user = db.get(User, uid)
        if not user or a is None or not user.quiz_sharing_allowed:
            return
        row = db.get(QuizResultSnapshot, (uid, aid))
        if row is None:
            row = QuizResultSnapshot(user_id=uid, assignment_id=aid, fail_count=0)
            db.add(row)
        status = result["status"]
        row.graded_conditions = graded_conditions(a, result)
        row.status, row.checked_at = status, now
        row.payload = json.dumps(result.get("answers", []), ensure_ascii=False)
        row.monitor_reason = result.get("monitor_reason")
        row.all_correct = bool(result.get("all_correct", False))
        row.submitted_at = parse_dt(result.get("submitted_at"))
        # 「みんなの回答」用。止め弁が切れている間や、取得に失敗した時は触らない（古い回答を残す）。
        # 未提出に戻った時は消す。
        if status == "unsubmitted":
            row.responses = row.score = row.points_possible = None
        elif "responses" in result:
            row.responses = json.dumps(result["responses"], ensure_ascii=False)
            row.score, row.points_possible = _number(result.get("score")), _number(result.get("points_possible"))
        if status in ("error", "locked"):
            row.fail_count += 1
            row.retry_after = now + timedelta(seconds=min(60 * 2 ** min(row.fail_count - 1, 7), 7200))
        elif status in ("restricted", "no_answers"):
            row.fail_count = 0
            row.retry_after = now + timedelta(minutes=SLOW_RECHECK_MINUTES)
        else:
            row.fail_count, row.retry_after = 0, None
        db.commit()


def member_failure(factory, uid, now, failed):
    with factory() as db:
        if db.get(User, uid) is None:
            return
        row = db.get(QuizMonitorState, uid)
        if row is None:
            row = QuizMonitorState(user_id=uid, fail_count=0)
            db.add(row)
        row.fail_count = row.fail_count + 1 if failed else 0
        row.retry_after = now + timedelta(seconds=min(60 * 2 ** min(row.fail_count - 1, 7), 7200)) if failed else None
        db.commit()


async def run_quiz_results_job(factory, *, now=None, settings=None, client_factory=CanvasClient, result_reader=None, assignment_id=None):
    settings = settings or get_settings()
    if not settings.quiz_sharing_enabled:
        return
    fixed_now = now
    now = now or datetime.now(timezone.utc)
    result_reader = result_reader or reader
    async with loop_lock("quiz_results_job"):
        started_at = fixed_now or datetime.now(timezone.utc)
        tasks = await asyncio.to_thread(plan, factory, settings, started_at, assignment_id)
        workers = asyncio.Semaphore(min(settings.quiz_monitor_concurrency, settings.canvas_request_concurrency - 1))
        writes = asyncio.Lock()

        async def persist(fn, *args):
            async with writes:
                await asyncio.to_thread(fn, *args)

        async def process_user(uid, token, assignments):
            async with workers:
                failed = False
                async with client_factory(settings.canvas_base_url_clean, token) as client:
                    for cid, aid, number, kind in assignments:
                        try:
                            # 新しい受験や未提出の回答には触れない。
                            if kind == "classic":
                                result = await read_classic_result(client, cid, aid)
                                result["grade_score"] = result.get("score")
                                if not settings.quiz_answer_sharing_enabled:
                                    for k in ("responses", "score", "points_possible"):
                                        result.pop(k, None)
                                checked_at = fixed_now or datetime.now(timezone.utc)
                                await persist(store_result, factory, uid, aid, result, checked_at)
                                continue
                            sub = await client.fetch_my_submission(cid, number)
                            if not sub.get("submitted_at") or sub.get("workflow_state") not in ("submitted", "graded"):
                                result = {"status": "unsubmitted"}
                            else:
                                result = await result_reader.read(client, cid, number, token,
                                    attempt=(sub.get("attempt"), sub.get("submitted_at")))
                                result = {**result, "submitted_at": sub.get("submitted_at"),
                                          "graded": sub.get("workflow_state") == "graded",
                                          "grade_score": sub.get("score"), "attempt": sub.get("attempt")}
                            if not settings.quiz_answer_sharing_enabled:
                                for k in ("responses", "score", "points_possible"):
                                    result.pop(k, None)
                        except QuizLocked:
                            result = {"status": "locked"}
                        except (CanvasAuthError, CanvasRateLimited):
                            result, failed = {"status": "error"}, True
                        except Exception as exc:
                            # 例外の本文にはトークンや応答内容が混ざりうるので種類だけ。
                            logger.warning("小テスト結果取得失敗 user_id=%s assignment=%s type=%s", uid, aid, type(exc).__name__)
                            result = {"status": "error"}
                        checked_at = fixed_now or datetime.now(timezone.utc)
                        await persist(store_result, factory, uid, aid, result, checked_at)
                        if failed:
                            break
                await persist(member_failure, factory, uid, fixed_now or datetime.now(timezone.utc), failed)

        started = asyncio.get_running_loop().time()
        async with asyncio.TaskGroup() as group:
            for uid, token, assignments in tasks:
                group.create_task(process_user(uid, token, assignments))
        logger.info("小テスト監視完了 users=%s pairs=%s elapsed_ms=%s", len(tasks),
                    sum(len(assignments) for _, _, assignments in tasks),
                    round((asyncio.get_running_loop().time() - started) * 1000))
        if assignment_id is not None:
            def catalog():
                with factory() as db:
                    return shared_catalog(db, assignment_id, fixed_now or datetime.now(timezone.utc), checked_after=started_at)
            return await asyncio.to_thread(catalog)


def notify_quiz_answers(factory, *, now=None, settings=None, sender=send_to_user):
    with _notice_lock:
        _notify_quiz_answers(factory, now=now, settings=settings, sender=sender)


def _notify_quiz_answers(factory, *, now=None, settings=None, sender=send_to_user):
    settings = settings or get_settings()
    if not settings.quiz_sharing_enabled:
        return
    now = now or datetime.now(timezone.utc)
    with factory() as db:
        started = _notice_start(db, now)
        db.commit()
        ids = db.execute(select(QuizResultSnapshot.assignment_id).where(
            QuizResultSnapshot.all_correct.is_(True), QuizResultSnapshot.status == "available",
            QuizResultSnapshot.submitted_at >= started,
            QuizResultSnapshot.submitted_at <= now).distinct()).scalars().all()
        for aid in ids:
            catalog = shared_catalog(db, aid, now)
            if not catalog["all_correct_detected"] or not catalog["answers"] or catalog["conflicts"]:
                continue
            a = db.get(Assignment, aid)
            if a is None or a.deleted_at:
                continue
            users = db.execute(select(User).join(UserCourse, UserCourse.user_id == User.id)
                .where(UserCourse.course_id == a.course_id)).scalars().all()
            for user in users:
                if not user.notify_feedback or in_quiet_hours(now, user.quiet_start, user.quiet_end):
                    continue
                if db.get(QuizAutoAttempt, (user.id, aid)) or db.get(QuizAnswerNotice, (user.id, aid)):
                    continue
                sent, _ = sender(db, user.id, title="小テストの全問正解を確認しました",
                    body=f"{a.title}：共有された正答を確認できます。",
                    url=f"/a/{quote(aid, safe='')}/take?shared=1", tag=f"kadai-quiz-{aid}")
                if sent:
                    db.add(QuizAnswerNotice(user_id=user.id, assignment_id=aid, sent_at=now))
                    db.commit()
