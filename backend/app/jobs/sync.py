"""Canvas から課題を取ってきて DB に反映するジョブ（spec「Canvas連携仕様」）。

差分の扱い:
  - 新規：詳細（説明文・unlock_at）を取得して保存。新着通知の候補になる
  - 変更：締切が変わったら更新する。送信済み記録は due_at_snapshot が変わることで
          自然に無効になるので消さない
  - 消えた：取得範囲内なのに返ってこなくなった課題に deleted_at を立てる（物理削除しない）
  - ロック解除：詳細の unlock_at を保存する。解除の判定は通知ジョブが行う

新しいコースの初回取得では、そのコースの課題を全部「新着」扱いにしない。
assignments.first_seen_at を courses.first_synced_at と同じ値にすることで印を付け、
通知ジョブがこれを見て新着通知を出さない。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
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
from ..models import Assignment, Course
from ..terms import apply_course_term, course_term
from . import state

logger = logging.getLogger(__name__)

# Planner に渡す start_date を今日から何日戻すか
PLANNER_DAYS_BACK = 1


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

    def summary(self) -> str:
        return (
            f"取得{self.fetched}件 新規{len(self.created)} 締切変更{len(self.due_changed)} "
            f"削除{len(self.deleted)} 復活{len(self.restored)} 詳細取得{len(self.detail_fetched)}"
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

    # 一覧から消えたコースは非アクティブにする（選択やデータは残す）
    if seen:
        for course in db.execute(select(Course).where(Course.is_active.is_(True))).scalars():
            if course.id not in seen:
                course.is_active = False
                course.admin_enrolled = False
    db.flush()
    return new_ids


def _ensure_course(db: Session, course_id: int, now: datetime, result: SyncResult) -> Course:
    """課題のコースが未登録なら、最低限の行を作る。

    コース一覧の取得は1時間ごとなので、間に増えたコースはここで拾う。
    """
    course = db.get(Course, course_id)
    if course is None:
        course = Course(id=course_id, name=f"コース {course_id}", first_synced_at=now, is_active=True)
        db.add(course)
        db.flush()
        result.new_courses.append(course_id)
    return course


def apply_planner_items(
    db: Session,
    items: list[PlannerItem],
    now: datetime,
    *,
    days_back: int = PLANNER_DAYS_BACK,
    new_course_ids: set[int] | None = None,
) -> SyncResult:
    """Planner の結果を DB に反映する。現在時刻を引数で受けてテストしやすくする。

    new_course_ids にはこの回に初めて登録したコースのIDを渡す。そのコースの課題は
    新着通知の対象にしない。
    """
    result = SyncResult(fetched=len(items))
    result.new_courses.extend(sorted(new_course_ids or ()))

    for item in items:
        course = _ensure_course(db, item.course_id, now, result)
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
                    html_url=item.html_url,
                    canvas_updated_at=item.canvas_updated_at,
                    first_seen_at=course.first_synced_at if is_first_sync_of_course else now,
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
        row.html_url = item.html_url or row.html_url
        row.canvas_updated_at = item.canvas_updated_at
        if row.deleted_at is not None:
            row.deleted_at = None
            result.restored.append(item.assignment_id)

    # 取得範囲内なのに返ってこなくなった課題に削除フラグを立てる
    returned = {i.assignment_id for i in items}
    cutoff = _planner_cutoff(now, days_back)
    stale = db.execute(
        select(Assignment).where(
            Assignment.deleted_at.is_(None),
            Assignment.due_at.is_not(None),
            Assignment.due_at >= cutoff,
        )
    ).scalars()
    for row in stale:
        if row.id not in returned:
            row.deleted_at = now
            result.deleted.append(row.id)

    db.flush()
    return result


def _needs_detail(row: Assignment, item: PlannerItem) -> bool:
    """説明文を取り直すか。新規と、Canvas 側の更新日時が変わった時だけ取る。"""
    if row.description is None and row.form_urls is None:
        return True
    return row.canvas_updated_at != item.canvas_updated_at


async def fetch_details(
    db: Session,
    client: CanvasClient,
    items: list[PlannerItem],
    targets: set[str],
    result: SyncResult,
) -> None:
    """指定された課題の詳細（説明文・unlock_at・フォームURL）を1件ずつ取る。

    1件の失敗で取得全体を止めない。次の回でまた試す。
    """
    by_id = {i.assignment_id: i for i in items}
    for assignment_id in targets:
        item = by_id.get(assignment_id)
        row = db.get(Assignment, assignment_id)
        if item is None or row is None:
            continue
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

        description = detail.get("description")
        row.description = description
        row.form_urls = json.dumps(extract_form_urls(description), ensure_ascii=False)
        row.unlock_at = parse_dt(detail.get("unlock_at"))
        result.detail_fetched.append(assignment_id)


async def sync_once(
    db: Session,
    client: CanvasClient,
    now: datetime | None = None,
    *,
    sync_courses: bool | None = None,
) -> SyncResult:
    """1回分の取得。例外は呼び出し側（run_sync_job）で扱う。"""
    now = now or datetime.now(timezone.utc)

    # コース一覧は1時間ごと
    new_course_ids: set[int] = set()
    classified: list[int] = []
    if sync_courses is None:
        last = state.get_dt(db, state.LAST_COURSES_SYNC_AT)
        sync_courses = last is None or (now - last) >= timedelta(hours=1)
    if sync_courses:
        new_course_ids = set(
            upsert_courses(db, await client.fetch_courses(), now, classified=classified)
        )
        state.set_dt(db, state.LAST_COURSES_SYNC_AT, now)
        logger.info("コース一覧を更新（新規 %d 件）", len(new_course_ids))

    items = await client.fetch_planner_items(days_back=PLANNER_DAYS_BACK)
    # コース一覧で新しく作ったコースも「初回取得」として扱う
    result = apply_planner_items(db, items, now, new_course_ids=new_course_ids)

    # 新規と、Canvas 側で更新されたものだけ詳細を取る
    targets = set(result.created)
    for item in items:
        row = db.get(Assignment, item.assignment_id)
        if row is not None and _needs_detail(row, item):
            targets.add(item.assignment_id)
    await fetch_details(db, client, items, targets, result)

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
            return result
