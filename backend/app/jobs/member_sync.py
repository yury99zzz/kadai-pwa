"""メンバーの Canvas 連携の取得（spec「メンバーのCanvas連携」「課題の解放から1分以内に気づく」）。

運用者の取得（sync.py）の直後に、同じジョブの中で1分ごとに呼ぶ。1回で行うこと：

  1. 高速取得：運用者が受講していない今のQのコースを、連携している誰かのトークンで
     コースを絞って取る。1つのコースを取るのは代表の1人だけで、できるだけ少ない人数で
     全コースを覆うように選ぶ
  2. 締切のない課題の確認：Planner には締切のない課題が出てこないので、今のQのコースを
     毎分確認する（UNDATED_CHECK_ALL=false なら1回に1コースずつ順番に）
  3. 通常取得：次の取得時刻を過ぎた人を最大20人まで、その人の全コース・提出状況を取る（各人15分ごと）

失敗した時は人ごとに再試行の時刻を延ばす（1分から2倍ずつ、最大2時間）。運用者の取得状態や
/healthz には影響させない。401 か復号できない時は連携を「切れた」にし、通知ジョブが本人に知らせる。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..canvas.client import CanvasAuthError, CanvasClient, CanvasError, CanvasRateLimited, PlannerItem
from ..canvas.token_crypto import TokenDecryptError, decrypt_token, is_available
from ..config import Settings, get_settings
from ..course_selection import auto_select_for_user
from ..locks import sync_job_lock
from .token_expiry import extend_link_expiry, link_needs_check, read_expiry, set_link_expiry
from ..models import (
    Assignment,
    AssignmentSource,
    CanvasLink,
    CanvasLinkCourse,
    Course,
    User,
    UserCourse,
)
from ..terms import (
    CurrentQuarter,
    apply_course_term,
    course_term,
    current_quarter_from_db,
    is_in_quarter,
    is_past,
)
from . import state
from .sync import (
    ADMIN_SOURCE,
    PLANNER_DAYS_BACK,
    SyncResult,
    admin_user_id,
    apply_planner_items,
    apply_submissions,
    collect_details,
    store_details,
    user_source,
)

logger = logging.getLogger(__name__)

RETRY_BASE_SEC = 60
RETRY_MAX_SEC = 2 * 60 * 60  # 2時間
COURSES_SYNC_INTERVAL = timedelta(hours=1)
# 連携した人の過去の課題の提出状況を、1回だけさかのぼって反映する日数（1学期分より長く）
BACKFILL_DAYS = 120
# アプリを開いた時の取得は、同じ人について1分に1回まで
ON_DEMAND_MIN_INTERVAL = timedelta(minutes=1)
# 提出した直後の即時取得（force）の最短間隔。連打で Canvas に負荷をかけないための下限
FORCE_MIN_INTERVAL = timedelta(seconds=10)
# 締切のない課題の確認で、最後に見たコースID
UNDATED_CURSOR = "undated_cursor"

ClientFactory = Callable[[str, str], CanvasClient]


def _default_client(base_url: str, token: str) -> CanvasClient:
    return CanvasClient(base_url, token)


@dataclass
class MemberSyncResult:
    results: list[SyncResult] = field(default_factory=list)
    # この回に「切れた」にした連携の user_id
    invalidated: list[int] = field(default_factory=list)

    @property
    def needs_notify(self) -> bool:
        return bool(self.invalidated) or any(r.needs_notify for r in self.results)


# --- 連携の状態 ---


def record_success(link: CanvasLink) -> None:
    link.fail_count = 0
    link.retry_after = None
    link.last_error = None


def record_failure(link: CanvasLink, now: datetime, message: str) -> None:
    """再試行の時刻を延ばす。1分・2分・4分…と2倍ずつ、最大2時間。"""
    link.fail_count += 1
    delay = min(RETRY_BASE_SEC * 2 ** (link.fail_count - 1), RETRY_MAX_SEC)
    link.retry_after = now + timedelta(seconds=delay)
    link.last_error = message[:200]


def invalidate(link: CanvasLink, message: str) -> None:
    """連携が切れた。取得を止め、通知ジョブが本人に知らせる。"""
    link.status = "invalid"
    link.last_error = message[:200]
    link.retry_after = None
    link.invalid_notified_at = None


def _usable(link: CanvasLink, now: datetime) -> bool:
    return link.status == "ok" and (link.retry_after is None or link.retry_after <= now)


def _link_courses(db: Session, user_id: int) -> set[int]:
    return set(
        db.execute(
            select(CanvasLinkCourse.course_id).where(CanvasLinkCourse.user_id == user_id)
        ).scalars()
    )


# --- 高速取得の計画 ---


def plan_fast_fetch(
    db: Session, now: datetime, cur: CurrentQuarter | None, *, include_admin_courses: bool = False
) -> dict[int, list[int]]:
    """運用者が受講していない今のQのコースを、誰のトークンで取るかを決める。

    include_admin_courses が真なら、運用者のコースも対象にする（運用者のトークンが切れた・
    無効な時の予備。友人が1人でも連携していれば、課題の取得が止まらない）。

    1つのコースは代表の1人だけが取る。できるだけ少ない人数で全コースを覆うように、
    まだ覆えていないコースを一番多く持つ人から順に選ぶ（同数なら user_id の小さい人）。
    戻り値は {user_id: [course_id, ...]}。
    """
    if cur is None:
        return {}
    targets = {
        c.id
        for c in db.execute(
            select(Course).where(
                Course.is_hidden.is_(False),
                Course.is_active.is_(True),
                *(() if include_admin_courses else (Course.admin_enrolled.is_(False),)),
            )
        ).scalars()
        if is_in_quarter(course_term(c), cur)
    }
    if not targets:
        return {}

    candidates: dict[int, set[int]] = {}
    for link in db.execute(select(CanvasLink).order_by(CanvasLink.user_id)).scalars():
        # 初回取得が済んでいない人は受講コースがまだ分からない
        if not _usable(link, now) or link.initial_synced_at is None:
            continue
        covered = _link_courses(db, link.user_id) & targets
        if covered:
            candidates[link.user_id] = covered

    plan: dict[int, list[int]] = {}
    uncovered = set(targets)
    while uncovered and candidates:
        uid = max(candidates, key=lambda u: (len(candidates[u] & uncovered), -u))
        take = candidates.pop(uid) & uncovered
        if not take:
            break
        plan[uid] = sorted(take)
        uncovered -= take
    return plan


# --- 取得して反映する ---


async def _apply_with_details(
    db: Session,
    client: CanvasClient,
    items: list[PlannerItem],
    now: datetime,
    *,
    source: str,
    user_id: int | None,
    scope: set[int] | None = None,
    courses: Callable[[], set[int]] | None = None,
    no_new_notice: bool = False,
    detect_lost: bool = True,
    emit_feedback: bool = True,
) -> SyncResult:
    """詳細を集めてから、課題・詳細・提出状況を DB に反映する。

    courses は、集め終わった後に受講コースを書いて、初めて登録したコースのIDを返す関数。
    """
    new_course_ids: set[int] | None = None
    # Canvas への問い合わせを全部済ませてから書く（書き込みの錠を持ったまま待たない）
    plan = await collect_details(db, client, items)
    if courses is not None:
        new_course_ids = courses()
    result = apply_planner_items(
        db,
        items,
        now,
        source=source,
        scope_course_ids=scope,
        new_course_ids=new_course_ids,
        no_new_notice=no_new_notice,
        detect_lost=detect_lost,
        owner_user_id=user_id,
        emit_feedback=emit_feedback,
    )
    store_details(db, plan, result)
    if user_id is not None:
        apply_submissions(db, user_id, items, now, result)
    return result


def upsert_member_courses(
    db: Session, link: CanvasLink, raw_courses: list[dict], now: datetime
) -> tuple[set[int], list[int]]:
    """メンバーの受講コースを反映する。

    戻り値は（この人の受講コースに新しく加わったコース, 新しく作ったコース）。
    運用者が受講していないコースも全員のコース選択に出す（運用者は非表示にできる）。
    """
    created: list[int] = []
    seen: set[int] = set()
    for raw in raw_courses:
        cid = raw.get("id")
        if cid is None:
            continue
        cid = int(cid)
        seen.add(cid)
        course = db.get(Course, cid)
        if course is None:
            course = Course(
                id=cid,
                name=raw.get("name") or f"コース {cid}",
                course_code=raw.get("course_code"),
                first_synced_at=now,
                is_active=True,
                admin_enrolled=False,
            )
            apply_course_term(course, raw)
            db.add(course)
            created.append(cid)
        else:
            course.is_active = True
            if not course_term(course).is_term_course:
                apply_course_term(course, raw)
    db.flush()

    if not seen:
        # 空の一覧は取得の失敗かもしれないので、受講コースを消さない
        return set(), created

    old = _link_courses(db, link.user_id)
    for cid in seen - old:
        db.add(CanvasLinkCourse(user_id=link.user_id, course_id=cid))
    removed = old - seen
    for row in db.execute(
        select(CanvasLinkCourse).where(
            CanvasLinkCourse.user_id == link.user_id, CanvasLinkCourse.course_id.in_(removed)
        )
    ).scalars():
        db.delete(row)
    # 受講をやめたコースは、本人のコースからも外す。終わったQ・前年度のものは、資料を見返せるように残す
    cur = current_quarter_from_db(db, now)
    if cur is not None and removed:
        for row in db.execute(
            select(UserCourse).where(
                UserCourse.user_id == link.user_id, UserCourse.course_id.in_(removed)
            )
        ).scalars():
            course = db.get(Course, row.course_id)
            if course is not None and not is_past(course_term(course), cur):
                db.delete(row)
    db.flush()
    deactivate_orphan_courses(db, removed)
    return seen - old, created


def deactivate_orphan_courses(db: Session, course_ids: set[int]) -> None:
    """運用者にも、連携した誰にも見えなくなったコースを非アクティブにする。"""
    if not course_ids:
        return
    still = set(
        db.execute(
            select(CanvasLinkCourse.course_id).where(CanvasLinkCourse.course_id.in_(course_ids))
        ).scalars()
    )
    for cid in course_ids - still:
        course = db.get(Course, cid)
        if course is not None and not course.admin_enrolled:
            course.is_active = False
    db.flush()


def _decrypt(link: CanvasLink, settings: Settings, out: MemberSyncResult) -> str | None:
    try:
        return decrypt_token(link.token_enc, settings.canvas_token_key)
    except TokenDecryptError:
        invalidate(link, "トークンを復号できない（鍵が変わった可能性）")
        out.invalidated.append(link.user_id)
        logger.warning("連携を切れた扱いにした（復号できない）: user_id=%s", link.user_id)
        return None


def _handle_error(link: CanvasLink, now: datetime, e: CanvasError, out: MemberSyncResult) -> None:
    if isinstance(e, CanvasAuthError):
        invalidate(link, "401：トークンが無効（期限切れか Canvas 側で削除）")
        out.invalidated.append(link.user_id)
        logger.warning("連携が切れた（401）: user_id=%s", link.user_id)
    else:
        record_failure(link, now, type(e).__name__)
        logger.warning(
            "メンバーの取得に失敗（user_id=%s、%d回連続）: %s", link.user_id, link.fail_count, type(e).__name__
        )


async def fast_fetch(
    db: Session,
    link: CanvasLink,
    course_ids: list[int],
    now: datetime,
    settings: Settings,
    client_factory: ClientFactory,
    out: MemberSyncResult,
) -> None:
    """高速取得：その人のトークンで、指定したコースだけを取る。"""
    token = _decrypt(link, settings, out)
    if token is None:
        return
    scope = set(course_ids)
    async with client_factory(settings.canvas_base_url_clean, token) as client:
        try:
            items = await client.fetch_planner_items(
                days_back=PLANNER_DAYS_BACK, course_ids=course_ids
            )
            # 絞り込みが効かなかった場合に備えて、指定したコースだけ使う
            items = [i for i in items if i.course_id in scope]
            result = await _apply_with_details(
                db, client, items, now, source=user_source(link.user_id),
                user_id=link.user_id, scope=scope,
            )
        except CanvasError as e:
            _handle_error(link, now, e, out)
            return
    record_success(link)
    out.results.append(result)


async def sync_link_full(
    db: Session,
    link: CanvasLink,
    now: datetime,
    settings: Settings,
    client_factory: ClientFactory,
    out: MemberSyncResult,
) -> None:
    """通常取得：その人のコース一覧（1時間ごと）・全課題・提出状況を取る。"""
    token = _decrypt(link, settings, out)
    if token is None:
        return
    initial = link.initial_synced_at is None
    # 過去の課題（締切が過ぎたもの）の提出状況は、普段の取得範囲（昨日から先）に入らないので、
    # 連携ごとに1回だけ広く取る。取り損ねると、出した課題が「未提出（期限切れ）」で並び続ける
    backfill = link.backfilled_at is None
    async with client_factory(settings.canvas_base_url_clean, token) as client:
        try:
            added: set[int] = set()
            course_list = None
            if (
                initial
                or link.courses_synced_at is None
                or now - link.courses_synced_at >= COURSES_SYNC_INTERVAL
            ):
                course_list = await client.fetch_courses()

            def store_courses() -> set[int]:
                nonlocal added
                if course_list is None:
                    return set()
                added, created = upsert_member_courses(db, link, course_list, now)
                link.courses_synced_at = now
                return set(created)

            items = await client.fetch_planner_items(
                days_back=BACKFILL_DAYS if backfill else PLANNER_DAYS_BACK
            )
            result = await _apply_with_details(
                db, client, items, now, source=user_source(link.user_id),
                user_id=link.user_id, courses=store_courses,
                # 連携直後の初回取得・さかのぼりで見つかった課題は新着にしない
                no_new_notice=initial or backfill,
                # さかのぼった範囲は、普段の範囲より広い。「返ってこなくなった」判定は普段の範囲でだけ行う
                detect_lost=not backfill,
                # 見ていない間に採点された古い課題を、今の「採点されました」として通知しない
                emit_feedback=not backfill,
            )
            # 受講コースに新しく加わった今のQのコースを、本人の選択に足す（連携時の自動チェックもこれ）
            user = db.get(User, link.user_id)
            if user is not None and added:
                auto_select_for_user(db, user, current_quarter_from_db(db, now), only=added)

            record_success(link)
            link.last_sync_at = now
            link.next_sync_at = now + timedelta(seconds=settings.member_sync_interval_sec)
            if initial:
                link.initial_synced_at = now
            if backfill:
                link.backfilled_at = now
                logger.info("過去の課題の提出状況をさかのぼって反映した: user_id=%s 取得%d件", link.user_id, result.fetched)
            out.results.append(result)
            # 取得の結果を確定してから、トークンの期限を確かめる（書き込みの錠を持ったまま Canvas を待たない）
            db.commit()

        except CanvasError as e:
            _handle_error(link, now, e, out)
            return

    # トークンの期限を1日1回読み直し、残りが少なければ延ばす（通常取得と同じクライアントは閉じたので、開き直す）
    if link_needs_check(link, now):
        async with client_factory(settings.canvas_base_url_clean, token) as client:
            known, expires_at = await read_expiry(client)
            if known:
                set_link_expiry(link, expires_at, now)
                await extend_link_expiry(client, link, now, settings)


async def _check_undated_course(
    db: Session,
    course: Course,
    now: datetime,
    settings: Settings,
    client_factory: ClientFactory,
    out: MemberSyncResult,
    *,
    member_enabled: bool,
    admin_down: bool = False,
) -> None:
    """1コース分の締切のない課題を取る。"""
    # 運用者のコースは運用者のトークンで。延長中なら今回は見送る。
    # 運用者のトークンが無効な時は、受講している友人のトークンで取る
    if course.admin_enrolled and settings.canvas_token and not admin_down:
        if not state.may_run(db, now) or state.is_token_invalid(db):
            return
        async with client_factory(settings.canvas_base_url_clean, settings.canvas_token) as client:
            try:
                items = await client.fetch_undated_items(course.id)
                out.results.append(
                    await _apply_with_details(
                        db, client, items, now, source=ADMIN_SOURCE,
                        user_id=admin_user_id(db), detect_lost=False,
                    )
                )
            except CanvasError as e:
                # 運用者の取得状態は sync.py が管理するので、ここではログだけ
                logger.warning("締切のない課題の確認に失敗（運用者、コース%s）: %s", course.id, e)
        return

    if not member_enabled:
        return
    for link in db.execute(select(CanvasLink).order_by(CanvasLink.user_id)).scalars():
        if not _usable(link, now) or link.initial_synced_at is None:
            continue
        if course.id not in _link_courses(db, link.user_id):
            continue
        token = _decrypt(link, settings, out)
        if token is None:
            continue
        async with client_factory(settings.canvas_base_url_clean, token) as client:
            try:
                items = await client.fetch_undated_items(course.id)
                out.results.append(
                    await _apply_with_details(
                        db, client, items, now, source=user_source(link.user_id),
                        user_id=link.user_id, detect_lost=False,
                    )
                )
            except CanvasError as e:
                _handle_error(link, now, e, out)
        return


async def check_undated(
    db: Session,
    now: datetime,
    cur: CurrentQuarter | None,
    settings: Settings,
    client_factory: ClientFactory,
    out: MemberSyncResult,
    *,
    member_enabled: bool = True,
    admin_down: bool = False,
) -> None:
    """締切のない課題を、今のQのコースについて確認する。

    既定（UNDATED_CHECK_ALL=true）は全コースを毎分確認し、1分以内の要件を満たす。
    偽にすると1回に1コースずつ順番に確認し、Canvas への問い合わせを減らす
    （気づくまでの時間は「コース数」分以内になる）。
    """
    if cur is None:
        return
    course_ids = sorted(
        c.id
        for c in db.execute(
            select(Course).where(Course.is_hidden.is_(False), Course.is_active.is_(True))
        ).scalars()
        if is_in_quarter(course_term(c), cur)
    )
    if not course_ids:
        return
    if not settings.undated_check_all:
        last = state.get_int(db, UNDATED_CURSOR, 0)
        course_id = next((c for c in course_ids if c > last), course_ids[0])
        state.set_value(db, UNDATED_CURSOR, str(course_id))
        db.commit()
        course_ids = [course_id]
    for course_id in course_ids:
        await _check_undated_course(
            db, db.get(Course, course_id), now, settings, client_factory, out,
            member_enabled=member_enabled, admin_down=admin_down,
        )
        # 1コースごとに確定する（次のコースを Canvas に聞いている間、書き込みの錠を持たない）
        db.commit()


def _condition_hash(values: list) -> str:
    # 64文字の列に課題とクイズの指紋を区切って格納する。
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()[:31]


def _quiz_changes(rows: list[Assignment], assignments: list[dict], quizzes: list[dict]) -> list[str]:
    by_id = {f"assignment:{a['id']}": a for a in assignments if a.get("id")}
    by_id.update({f"quiz:{a['quiz_id']}": a for a in assignments if a.get("quiz_id")})
    classic = {q["id"]: q for q in quizzes if q.get("id")}
    for q in classic.values():
        if q.get("assignment_id"):
            a = by_id.get(f"assignment:{q['assignment_id']}")
            if a and not a.get("quiz_id"):
                a["quiz_id"] = q["id"]
                by_id[f"quiz:{q['id']}"] = a

    changed = []
    for row in rows:
        item = by_id.get(row.id)
        if not item:
            continue
        values = [item.get(k) for k in ("allowed_attempts", "lock_at", "unlock_at", "due_at", "points_possible")]
        old_item, separator, old_quiz = (row.quiz_fingerprint or "").partition(":")
        quiz_hash = ""
        if row.quiz_kind == "classic" or row.type == "quiz":
            quiz = classic.get(item.get("quiz_id"))
            quiz_hash = old_quiz
            if quiz:
                quiz_hash = _condition_hash([
                    quiz.get("time_limit"), quiz.get("allowed_attempts"), bool(quiz.get("access_code")),
                    quiz.get("one_question_at_a_time"), bool(quiz.get("ip_filter")), quiz.get("question_count"),
                ])
        else:
            # New は一覧に制限時間が出ない場合も課題の更新を検出する。
            values.extend([item.get("time_limit"), item.get("updated_at")])
        row.remember_quiz_conditions(item)
        item_hash = _condition_hash(values)
        # 一覧の初取得は比較対象がない。欠落時は最後に取得できた値を残す。
        if separator and (old_item != item_hash or (old_quiz and old_quiz != quiz_hash)):
            row.quiz_version += 1
            changed.append(row.id)
        row.quiz_fingerprint = f"{item_hash}:{quiz_hash}"
    return changed


async def check_quiz_conditions(
    db: Session, now: datetime, cur: CurrentQuarter | None, settings: Settings,
    client_factory: ClientFactory, out: MemberSyncResult, *, member_enabled: bool, admin_down: bool,
) -> None:
    if cur is None:
        return
    groups: dict[int, list[Assignment]] = {}
    for row, course in db.execute(
        select(Assignment, Course).join(Course).where(
            Course.is_active.is_(True), Course.is_hidden.is_(False), Assignment.deleted_at.is_(None),
            Assignment.due_at.is_(None) | (Assignment.due_at > now),
            Assignment.quiz_kind.in_(("new", "classic")) | (Assignment.type == "quiz"),
        )
    ):
        if is_in_quarter(course_term(course), cur):
            groups.setdefault(course.id, []).append(row)
    if not groups:
        return

    plan = plan_fast_fetch(db, now, cur, include_admin_courses=admin_down) if member_enabled else {}
    reps = {cid: uid for uid, ids in plan.items() for cid in ids}
    for cid, rows in groups.items():
        link = None
        if db.get(Course, cid).admin_enrolled and not admin_down:
            if not state.may_run(db, now):
                continue
            token = settings.canvas_token
        elif cid in reps:
            link = db.get(CanvasLink, reps[cid])
            if not _usable(link, now):
                continue
            token = _decrypt(link, settings, out)
            if not token:
                db.commit()
                continue
        else:
            continue
        classic = any(a.quiz_kind == "classic" or a.type == "quiz" for a in rows)
        try:
            async with client_factory(settings.canvas_base_url_clean, token) as client:
                data = await client.fetch_quiz_conditions(cid, classic)
        except CanvasError as e:
            if not isinstance(e, (CanvasAuthError, CanvasRateLimited)):
                logger.warning("小テストの条件確認をスキップ: course=%s %s", cid, type(e).__name__)
            elif link is not None:
                _handle_error(link, now, e, out)
            else:
                if isinstance(e, CanvasAuthError):
                    state.mark_token_invalid(db, True)
                state.record_failure(db, now, settings.sync_interval_sec, str(e))
            db.commit()
            continue
        changed = _quiz_changes(rows, *data)
        db.commit()
        if changed:
            from ..api.quiz import invalidate_quiz_info

            for assignment_id in changed:
                invalidate_quiz_info(assignment_id)


async def run_member_sync(
    session_factory: Callable[[], Session],
    now: datetime | None = None,
    *,
    client_factory: ClientFactory = _default_client,
) -> MemberSyncResult | None:
    """1分ごとの入口。運用者の取得の直後に呼ぶ。"""
    settings = get_settings()
    if not settings.canvas_base_url:
        return None
    # 鍵がなければ連携機能は無効。運用者のコースの締切なしの確認だけ行う
    member_enabled = is_available(settings.canvas_token_key)
    now = now or datetime.now(timezone.utc)
    out = MemberSyncResult()

    with session_factory() as db:
        cur = current_quarter_from_db(db, now)
        # 運用者のトークンがない・無効なら、友人のトークンで運用者のコースも1分ごとに取る
        admin_down = not settings.canvas_token or state.is_token_invalid(db)

        if member_enabled:
            plan = plan_fast_fetch(db, now, cur, include_admin_courses=admin_down)
            for user_id, course_ids in plan.items():
                link = db.get(CanvasLink, user_id)
                if link is None:
                    continue
                try:
                    await fast_fetch(db, link, course_ids, now, settings, client_factory, out)
                    db.commit()
                except Exception:
                    db.rollback()
                    logger.error("高速取得に失敗: user_id=%s", user_id)
                    failed = db.get(CanvasLink, user_id)
                    if failed is not None:
                        record_failure(failed, now, "高速取得に失敗しました")
                        db.commit()

        await check_undated(
            db, now, cur, settings, client_factory, out,
            member_enabled=member_enabled, admin_down=admin_down,
        )
        db.commit()

        await check_quiz_conditions(
            db, now, cur, settings, client_factory, out,
            member_enabled=member_enabled, admin_down=admin_down,
        )

        if member_enabled:
            # 20人/分で15分に300人。通信の総数はCanvasClientの共通上限にも従う。
            ids = list(db.scalars(
                select(CanvasLink.user_id).where(
                    CanvasLink.status == "ok",
                    (CanvasLink.retry_after.is_(None)) | (CanvasLink.retry_after <= now),
                    (CanvasLink.next_sync_at.is_(None)) | (CanvasLink.next_sync_at <= now),
                ).order_by(CanvasLink.next_sync_at, CanvasLink.user_id).limit(20)
            ))
            db.commit()  # 通信中は対象選択用の接続をプールに返す
            slots = asyncio.Semaphore(10)

            async def sync_one(uid: int) -> None:
                async with slots:
                    try:
                        with session_factory() as worker:
                            link = worker.get(CanvasLink, uid)
                            if link is None or not _usable(link, now):
                                return
                            await sync_link_full(worker, link, now, settings, client_factory, out)
                            worker.commit()
                    except Exception:
                        logger.error("通常取得に失敗: user_id=%s", uid)
                        with session_factory() as retry:
                            link = retry.get(CanvasLink, uid)
                            if link is not None:
                                record_failure(link, now, "通常取得に失敗しました")
                                retry.commit()

            await asyncio.gather(*(sync_one(uid) for uid in ids))

    return out


async def sync_member_now(
    session_factory: Callable[[], Session],
    user_id: int,
    now: datetime | None = None,
    *,
    client_factory: ClientFactory = _default_client,
    force: bool = False,
) -> MemberSyncResult | None:
    """本人がアプリを開いた時・引っ張って更新した時に、その人の分だけすぐ取る（1分に1回まで）。

    連携直後の初回取得にも使う。取らなかった時は None。
    force=True は提出した直後用で、1分の間隔を短い間隔（FORCE_MIN_INTERVAL）に縮める。
    """
    settings = get_settings()
    if not settings.canvas_base_url or not is_available(settings.canvas_token_key):
        return None
    now = now or datetime.now(timezone.utc)
    # 1分ごとの取得ジョブと重ならないようにする（同じ人の取得が混ざらない）
    async with sync_job_lock():
        with session_factory() as db:
            link = db.get(CanvasLink, user_id)
            if link is None or not _usable(link, now):
                return None
            min_interval = FORCE_MIN_INTERVAL if force else ON_DEMAND_MIN_INTERVAL
            if link.last_sync_at is not None and now - link.last_sync_at < min_interval:
                return None
            out = MemberSyncResult()
            await sync_link_full(db, link, now, settings, client_factory, out)
            db.commit()
            return out


def remove_link(db: Session, user_id: int) -> None:
    """連携を消す（解除・登録の削除・別アカウントへの付け替え）。

    トークン・受講コース・取得元の記録をすぐ消す。その人しか受講していなかったコースは
    一覧から外れる。自動で付いた提出済みの記録は事実なので残す。
    """
    course_ids = _link_courses(db, user_id)
    # 外部キーの CASCADE に頼らず明示的に消す（PRAGMA foreign_keys が無効な接続でも確実に）
    db.execute(CanvasLinkCourse.__table__.delete().where(CanvasLinkCourse.user_id == user_id))
    link = db.get(CanvasLink, user_id)
    if link is not None:
        db.delete(link)
    db.flush()
    db.execute(
        AssignmentSource.__table__.delete().where(AssignmentSource.source == user_source(user_id))
    )
    db.flush()
    deactivate_orphan_courses(db, course_ids)
