"""Canvas から課題を取ってきて DB に反映するジョブ（spec「Canvas連携仕様」）。

差分の扱い:
  - 新規：詳細（説明文・unlock_at）を取得して保存。新着通知の候補になる
  - 変更：締切が変わったら更新する。送信済み記録は due_at_snapshot が変わることで
          自然に無効になるので消さない
  - 消えた：取得範囲内なのに返ってこなくなった課題に deleted_at を立てる（物理削除しない）
  - ロック解除：詳細の unlock_at を保存する。解除の判定は通知ジョブが行う

取得元が複数ある（運用者と、Canvas と連携したメンバー）。課題ごとにどの取得元に
見えているかを assignment_sources に記録し、ある取得元に返ってこなくなったら
その取得元の記録だけを消す。削除フラグは、どの取得元にも見えなくなった時にだけ立てる。

新しいコースの初回取得では、そのコースの課題を全部「新着」扱いにしない。
assignments.first_seen_at を courses.first_synced_at と同じ値にすることで印を付け、
通知ジョブがこれを見て新着通知を出さない。
"""

from __future__ import annotations

from ..canvas.urls import assignment_url

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..canvas.client import (
    CanvasAuthError,
    CanvasClient,
    CanvasError,
    PlannerItem,
    parse_dt,
)
from ..canvas.forms import extract_form_urls
from ..config import get_settings
from ..course_selection import run_auto_selection
from ..models import (
    Assignment,
    AssignmentSource,
    CanvasLinkCourse,
    Course,
    User,
    FeedbackEvent,
    UserAssignmentState,
)
from ..terms import apply_course_term, course_term
from . import state

logger = logging.getLogger(__name__)

# Planner に渡す start_date を今日から何日戻すか
PLANNER_DAYS_BACK = 1
# 1回の取得で詳細を取る最大件数（新しい課題を先に。残りは次の回）
MAX_DETAILS_PER_SYNC = 10

# 取得元の名前。運用者（.env のトークン）と、各メンバー（"user:<id>"）
ADMIN_SOURCE = "admin"


def user_source(user_id: int) -> str:
    return f"user:{user_id}"


@dataclass
class SyncResult:
    """1回の取得で何が起きたか。テストとログで使う。"""

    fetched: int = 0
    created: list[str] = field(default_factory=list)
    due_changed: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    restored: list[str] = field(default_factory=list)
    detail_fetched: list[str] = field(default_factory=list)
    new_courses: list[int] = field(default_factory=list)
    skipped_no_course: list[str] = field(default_factory=list)
    # Canvas の提出状況から自動で付けた・外した提出済み
    auto_done: list[str] = field(default_factory=list)
    auto_undone: list[str] = field(default_factory=list)

    @property
    def needs_notify(self) -> bool:
        """取得の直後に通知判定を走らせるべきか（spec「課題の解放から1分以内に気づく」）。

        新しい課題・締切の変更・復活・公開日時が分かった課題があれば、次の定期判定を
        待たずにその場で判定する。
        """
        return bool(self.created or self.due_changed or self.restored or self.detail_fetched)

    def summary(self) -> str:
        return (
            f"取得{self.fetched}件 新規{len(self.created)} 締切変更{len(self.due_changed)} "
            f"削除{len(self.deleted)} 復活{len(self.restored)} 詳細取得{len(self.detail_fetched)} "
            f"自動提出済み{len(self.auto_done)}/解除{len(self.auto_undone)}"
        )


def _planner_cutoff(now: datetime, days_back: int = PLANNER_DAYS_BACK) -> datetime:
    """Planner が返す範囲の下限。これより前の締切の課題は「消えた」判定から外す。"""
    day = (now.astimezone(timezone.utc) - timedelta(days=days_back)).date()
    return datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)


def upsert_courses(
    db: Session,
    raw_courses: list[dict[str, Any]],
    now: datetime,
    *,
    classified: list[int] | None = None,
) -> list[int]:
    """コース一覧を反映する。運用者が付けた display_name などは上書きしない。

    新しく登録したコースのIDを返す。classified を渡すと、年度・学期・Qが
    この回に初めて分かったコース（既存のもの）のIDをそこに足す。どちらも自動チェックのきっかけになる。
    """
    seen: list[int] = []
    new_ids: list[int] = []
    for raw in raw_courses:
        cid = raw.get("id")
        if cid is None:
            continue
        cid = int(cid)
        seen.append(cid)
        course = db.get(Course, cid)
        if course is None:
            course = Course(
                id=cid,
                name=raw.get("name") or f"コース {cid}",
                course_code=raw.get("course_code"),
                first_synced_at=now,
                is_active=True,
                admin_enrolled=True,
            )
            apply_course_term(course, raw)
            db.add(course)
            new_ids.append(cid)
        else:
            was_term_course = course_term(course).is_term_course
            course.name = raw.get("name") or course.name
            course.course_code = raw.get("course_code") or course.course_code
            course.is_active = True
            course.admin_enrolled = True
            apply_course_term(course, raw)
            if classified is not None and not was_term_course and course_term(course).is_term_course:
                classified.append(cid)

    # 運用者の一覧から消えたコース。連携したメンバーの誰かに見えていればアクティブのまま
    # （選択やデータは残す）
    if seen:
        linked = set(db.execute(select(CanvasLinkCourse.course_id)).scalars())
        for course in db.execute(select(Course).where(Course.admin_enrolled.is_(True))).scalars():
            if course.id not in seen:
                course.admin_enrolled = False
                if course.id not in linked:
                    course.is_active = False
    db.flush()
    return new_ids


def _ensure_course(
    db: Session, course_id: int, now: datetime, result: SyncResult, source: str = "admin"
) -> Course:
    """課題のコースが未登録なら、最低限の行を作る。

    コース一覧の取得は1時間ごとなので、間に増えたコースはここで拾う。
    """
    course = db.get(Course, course_id)
    if course is None:
        course = Course(
            id=course_id,
            name=f"コース {course_id}",
            first_synced_at=now,
            is_active=True,
            admin_enrolled=source == ADMIN_SOURCE,
        )
        db.add(course)
        db.flush()
        result.new_courses.append(course_id)
    return course


# 採点などの状態と、通知の種類
_FEEDBACK_FLAGS = (("graded", "graded"), ("has_feedback", "feedback"), ("redo_request", "redo"))


def _touch_source(
    db: Session,
    item: PlannerItem,
    source: str,
    now: datetime,
    owner_user_id: int | None = None,
    emit_feedback: bool = True,
) -> None:
    """その取得元に課題が見えたことと、その人の提出状況を記録する。

    採点・コメント・再提出の依頼が「なし→あり」に変わったら、持ち主（owner_user_id）に
    通知する出来事を作る。最初の記録（flags_initialized が偽）では作らない。すでに採点
    されている課題で、連携した瞬間やこの機能を入れた瞬間に一斉に通知しないため。
    クイズは受けた直後に自動で採点されるので、採点の通知は出さない。
    emit_feedback が偽なら、状態は更新するが出来事は作らない（過去の課題をさかのぼって取った時。
    見ていない間に採点された古い課題を、今の通知として送らないため）。
    """
    row = db.get(AssignmentSource, {"assignment_id": item.assignment_id, "source": source})
    if row is None:
        db.add(
            AssignmentSource(
                assignment_id=item.assignment_id,
                source=source,
                submitted=item.submitted,
                graded=item.graded,
                has_feedback=item.has_feedback,
                redo_request=item.redo_request,
                flags_initialized=True,
                last_seen_at=now,
            )
        )
        return

    if row.flags_initialized and owner_user_id is not None and emit_feedback:
        for attr, kind in _FEEDBACK_FLAGS:
            if kind == "graded" and item.type == "quiz":
                continue
            if getattr(item, attr) and not getattr(row, attr):
                # 同じ人に別の取得元（運用者が自分でも連携している時など）から同じ出来事が
                # 来ることがあるので、1日以内に同じものがあれば作らない
                dup = db.execute(
                    select(FeedbackEvent.id).where(
                        FeedbackEvent.user_id == owner_user_id,
                        FeedbackEvent.assignment_id == item.assignment_id,
                        FeedbackEvent.kind == kind,
                        FeedbackEvent.created_at > now - timedelta(days=1),
                    ).limit(1)
                ).first()
                if dup is not None:
                    continue
                db.add(
                    FeedbackEvent(
                        user_id=owner_user_id,
                        assignment_id=item.assignment_id,
                        kind=kind,
                        created_at=now,
                    )
                )
    row.submitted = item.submitted
    row.graded = item.graded
    row.has_feedback = item.has_feedback
    row.redo_request = item.redo_request
    row.flags_initialized = True
    row.last_seen_at = now


def apply_planner_items(
    db: Session,
    items: list[PlannerItem],
    now: datetime,
    *,
    days_back: int = PLANNER_DAYS_BACK,
    new_course_ids: set[int] | None = None,
    source: str = ADMIN_SOURCE,
    scope_course_ids: set[int] | None = None,
    no_new_notice: bool = False,
    detect_lost: bool = True,
    owner_user_id: int | None = None,
    emit_feedback: bool = True,
) -> SyncResult:
    """Planner の結果を DB に反映する。現在時刻を引数で受けてテストしやすくする。

    new_course_ids にはこの回に初めて登録したコースのIDを渡す。そのコースの課題は
    新着通知の対象にしない。

    source は取得元。scope_course_ids を渡すと、そのコースだけに絞って取った結果とみなし、
    削除の判定もそのコースの課題だけで行う（高速取得）。

    no_new_notice は、新しく作った課題に新着通知を出さない印を付ける（連携直後の初回取得）。
    detect_lost を偽にすると削除の判定をしない（締切のない課題だけを取った時）。
    """
    result = SyncResult(fetched=len(items))
    result.new_courses.extend(sorted(new_course_ids or ()))

    for item in items:
        course = _ensure_course(db, item.course_id, now, result, source)
        row = db.get(Assignment, item.assignment_id)

        if row is None:
            # そのコースを初めて取得した回の課題は、新着通知の対象にしない。
            # 印として first_seen_at を courses.first_synced_at に合わせる
            is_first_sync_of_course = item.course_id in result.new_courses
            db.add(
                Assignment(
                    id=item.assignment_id,
                    course_id=item.course_id,
                    type=item.type,
                    title=item.title,
                    due_at=item.due_at,
                    html_url=assignment_url(item.html_url, item.course_id, item.assignment_id),
                    canvas_updated_at=item.canvas_updated_at,
                    first_seen_at=course.first_synced_at if is_first_sync_of_course else now,
                    no_new_notice=no_new_notice,
                )
            )
            result.created.append(item.assignment_id)
            continue

        if row.due_at != item.due_at:
            # 締切が変わった。notifications の due_at_snapshot が変わるので
            # 送信済み記録を消さなくても新しい締切に対して再通知される
            row.due_at = item.due_at
            result.due_changed.append(item.assignment_id)

        row.title = item.title
        row.course_id = item.course_id
        row.html_url = assignment_url(item.html_url or row.html_url, item.course_id, item.assignment_id)
        row.canvas_updated_at = item.canvas_updated_at
        if row.deleted_at is not None:
            row.deleted_at = None
            result.restored.append(item.assignment_id)

    db.flush()
    for item in items:
        _touch_source(db, item, source, now, owner_user_id, emit_feedback)
    db.flush()
    if detect_lost:
        _mark_lost(
            db, items, now, result, days_back=days_back, source=source, scope=scope_course_ids
        )
        db.flush()
    return result


def _mark_lost(
    db: Session,
    items: list[PlannerItem],
    now: datetime,
    result: SyncResult,
    *,
    days_back: int,
    source: str,
    scope: set[int] | None,
) -> None:
    """取得範囲内なのに返ってこなくなった課題を処理する。

    その取得元の記録だけを消し、どの取得元にも見えなくなった課題に削除フラグを立てる。
    ある人のセクションにだけ出された課題が、見えない人の取得で消されないようにするため。
    """
    returned = {i.assignment_id for i in items}
    cutoff = _planner_cutoff(now, days_back)
    in_range = (
        Assignment.deleted_at.is_(None),
        Assignment.due_at.is_not(None),
        Assignment.due_at >= cutoff,
    )

    query = (
        select(AssignmentSource, Assignment)
        .join(Assignment, Assignment.id == AssignmentSource.assignment_id)
        .where(AssignmentSource.source == source, *in_range)
    )
    if scope is not None:
        query = query.where(Assignment.course_id.in_(scope))
    lost: list[Assignment] = []
    for src, assignment in db.execute(query).all():
        if assignment.id not in returned:
            db.delete(src)
            lost.append(assignment)

    # どの取得元の記録もない課題（取得元の記録を始める前からあるもの）は、
    # 運用者の全体の取得で返ってこなければ消えたとみなす
    if source == ADMIN_SOURCE and scope is None:
        has_source = select(AssignmentSource.assignment_id).where(
            AssignmentSource.assignment_id == Assignment.id
        )
        orphans = db.execute(select(Assignment).where(*in_range, ~has_source.exists())).scalars()
        lost.extend(a for a in orphans if a.id not in returned)
    db.flush()

    for assignment in lost:
        remaining = db.execute(
            select(AssignmentSource.source)
            .where(AssignmentSource.assignment_id == assignment.id)
            .limit(1)
        ).first()
        if remaining is None and assignment.deleted_at is None:
            assignment.deleted_at = now
            result.deleted.append(assignment.id)


def apply_submissions(
    db: Session, user_id: int, items: list[PlannerItem], now: datetime, result: SyncResult
) -> None:
    """Canvas の提出状況から、その人の提出済みを自動で付ける・外す。

    本人が手で付けた・外した記録（done_source = manual）があれば触らない。
    Canvas で未提出に戻った時は、自動で付けた分（canvas）だけ外す。
    """
    for item in items:
        if db.get(Assignment, item.assignment_id) is None:
            continue
        row = db.get(
            UserAssignmentState, {"user_id": user_id, "assignment_id": item.assignment_id}
        )
        if row is not None and row.done_source == "manual":
            continue
        if item.submitted:
            if row is None:
                db.add(
                    UserAssignmentState(
                        user_id=user_id,
                        assignment_id=item.assignment_id,
                        done_at=now,
                        done_source="canvas",
                    )
                )
                result.auto_done.append(item.assignment_id)
            elif row.done_at is None:
                row.done_at = now
                row.done_source = "canvas"
                result.auto_done.append(item.assignment_id)
        elif row is not None and row.done_source == "canvas" and row.done_at is not None:
            row.done_at = None
            row.done_source = None
            result.auto_undone.append(item.assignment_id)
    db.flush()


def admin_user_id(db: Session) -> int | None:
    """.env のトークンの持ち主（運用者）。最初に登録した運用者とみなす。"""
    return db.execute(
        select(User.id).where(User.is_admin.is_(True)).order_by(User.id).limit(1)
    ).scalar_one_or_none()


def _needs_detail(row: Any, item: PlannerItem) -> bool:
    """説明文を取り直すか。新規と、Canvas 側の更新日時が変わった時だけ取る。

    row は apply_planner_items で書き換える前の値（書いた後だと、更新日時がいつも同じになる）。
    """
    if row.description is None and row.form_urls is None:
        return True
    if row.submission_types is None:
        # 提出方法をまだ知らない（この項目を足す前に取った課題）
        return True
    if row.quiz_kind is None:
        # 小テストの種類をまだ知らない（この項目を足す前に取った課題。取る件数に上限があるので少しずつ埋まる）
        return True
    return row.canvas_updated_at != item.canvas_updated_at


def quiz_kind_of(item_type: str, detail: dict) -> str:
    """課題の詳細から小テストの種類を決める。new / classic / none。"""
    if item_type == "quiz" or detail.get("is_quiz_assignment"):
        return "classic"
    if detail.get("is_quiz_lti_assignment"):
        return "new"
    return "none"


@dataclass
class DetailPlan:
    """詳細（説明文・unlock_at・フォームURL・提出方法）を取った結果。DB にはまだ書いていない。"""

    details: dict[str, dict] = field(default_factory=dict)
    # 1回の上限で取り残した課題の、今 DB にある更新日時。次の回でまた「更新された」と分かるように残す
    left_over: dict[str, datetime | None] = field(default_factory=dict)


async def collect_details(db: Session, client: CanvasClient, items: list[PlannerItem]) -> DetailPlan:
    """新しい課題と、Canvas 側で更新された課題の詳細を1件ずつ取る。DB は読むだけで、書かない。

    書き込みを始めてから Canvas の返事を待つと、その間 DB の書き込みの錠を持ち続け、画面の操作が
    待たされて失敗する。先に全部集めてから、呼び出し側が短くまとめて書く。
    1件の失敗で取得全体を止めない。1回に取るのは MAX_DETAILS_PER_SYNC 件まで（新しい課題を先に）。
    """
    known = {
        r.id: r
        for r in db.execute(
            select(
                Assignment.id,
                Assignment.description,
                Assignment.form_urls,
                Assignment.submission_types,
                Assignment.quiz_kind,
                Assignment.canvas_updated_at,
            ).where(Assignment.id.in_([i.assignment_id for i in items]))
        )
    }
    targets = {
        i.assignment_id: i
        for i in items
        if i.assignment_id not in known or _needs_detail(known[i.assignment_id], i)
    }
    ordered = sorted(targets, key=lambda a: (a in known, a))
    plan = DetailPlan(
        left_over={a: known[a].canvas_updated_at for a in ordered[MAX_DETAILS_PER_SYNC:] if a in known}
    )
    for assignment_id in ordered[:MAX_DETAILS_PER_SYNC]:
        item = targets[assignment_id]
        try:
            if item.type == "quiz":
                detail = await client.fetch_quiz_detail(item.course_id, item.canvas_id)
            else:
                detail = await client.fetch_assignment_detail(item.course_id, item.canvas_id)
        except CanvasAuthError:
            raise
        except CanvasError as e:
            logger.warning("詳細の取得に失敗（次の回で再試行）: %s: %s", assignment_id, e)
            continue
        plan.details[assignment_id] = detail
    return plan


def store_details(db: Session, plan: DetailPlan, result: SyncResult) -> None:
    """collect_details で取った詳細を課題に書く。apply_planner_items の後に呼ぶ。"""
    for assignment_id, detail in plan.details.items():
        row = db.get(Assignment, assignment_id)
        if row is None:
            continue
        description = detail.get("description")
        row.description = description
        row.form_urls = json.dumps(extract_form_urls(description), ensure_ascii=False)
        row.unlock_at = parse_dt(detail.get("unlock_at"))
        types = detail.get("submission_types")
        if row.type == "quiz":
            types = ["online_quiz"]
        row.submission_types = json.dumps(types if isinstance(types, list) else [])
        row.quiz_kind = quiz_kind_of(row.type, detail)
        if row.quiz_kind in ("new", "classic"):
            row.remember_quiz_conditions(detail)
        result.detail_fetched.append(assignment_id)
    for assignment_id, updated_at in plan.left_over.items():
        row = db.get(Assignment, assignment_id)
        if row is not None:
            row.canvas_updated_at = updated_at
    db.flush()


async def sync_once(
    db: Session,
    client: CanvasClient,
    now: datetime | None = None,
    *,
    sync_courses: bool | None = None,
) -> SyncResult:
    """1回分の取得。例外は呼び出し側（run_sync_job）で扱う。

    前半で Canvas から全部集め、後半で DB に書く（書いている間は Canvas を待たない）。
    """
    now = now or datetime.now(timezone.utc)

    # コース一覧は1時間ごと
    if sync_courses is None:
        last = state.get_dt(db, state.LAST_COURSES_SYNC_AT)
        sync_courses = last is None or (now - last) >= timedelta(hours=1)
    courses = await client.fetch_courses() if sync_courses else None
    items = await client.fetch_planner_items(days_back=PLANNER_DAYS_BACK)
    plan = await collect_details(db, client, items)

    # ここから先は書くだけ
    new_course_ids: set[int] = set()
    classified: list[int] = []
    if courses is not None:
        new_course_ids = set(upsert_courses(db, courses, now, classified=classified))
        state.set_dt(db, state.LAST_COURSES_SYNC_AT, now)
        logger.info("コース一覧を更新（新規 %d 件）", len(new_course_ids))

    # コース一覧で新しく作ったコースも「初回取得」として扱う
    admin_id = admin_user_id(db)
    result = apply_planner_items(
        db, items, now, new_course_ids=new_course_ids, owner_user_id=admin_id
    )

    store_details(db, plan, result)

    # 運用者自身の提出状況を、運用者の提出済みに反映する
    if admin_id is not None:
        apply_submissions(db, admin_id, items, now, result)

    # Q の切り替わり・新しく分かったコースに自動でチェックを入れる
    run_auto_selection(db, now, changed_course_ids=set(result.new_courses) | set(classified))

    return result


async def run_sync_job(session_factory: Any, now: datetime | None = None) -> SyncResult | None:
    """スケジューラから1分ごとに呼ばれる入口。

    間隔を延ばしている最中や、トークンが無効な時は何もしない。
    取得に失敗しても例外を投げず、次の取得までの間隔を2倍にする。
    """
    settings = get_settings()
    now = now or datetime.now(timezone.utc)

    with session_factory() as db:
        if not state.may_run(db, now):
            return None
        if not settings.canvas_base_url or not settings.canvas_token:
            logger.warning(".env の CANVAS_BASE_URL / CANVAS_TOKEN が空なので取得しない")
            return None

    async with CanvasClient(settings.canvas_base_url_clean, settings.canvas_token) as client:
        with session_factory() as db:
            try:
                result = await sync_once(db, client, now)
            except CanvasAuthError as e:
                # トークンが無効。取得を止めて運用者に警告する（通知はステップ7）
                state.mark_token_invalid(db, True)
                state.record_failure(db, now, settings.sync_interval_sec, str(e))
                db.commit()
                logger.error("Canvas トークンが無効。取得を止めた: %s", e)
                return None
            except CanvasError as e:
                fails = state.record_failure(db, now, settings.sync_interval_sec, str(e))
                db.commit()
                logger.warning(
                    "取得に失敗（%d回連続、次の間隔 %s秒）: %s",
                    fails,
                    state.current_interval(db, settings.sync_interval_sec),
                    e,
                )
                return None

            state.record_success(db, now, settings.sync_interval_sec)
            db.commit()
            logger.info("取得完了: %s", result.summary())

            # 運用者のトークンの期限を1日1回読み直す（切れる前に知らせるため）。
            # 取得の結果を確定した後に行い、ここでの失敗は取得の失敗に数えない
            from .token_expiry import refresh_admin_expiry

            try:
                await refresh_admin_expiry(db, client, now)
                db.commit()
            except CanvasError as e:
                db.rollback()
                logger.warning("運用者のトークンの期限の確認に失敗: %s", e)
            return result
