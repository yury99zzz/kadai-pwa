"""今のQのコースに自動でチェックを入れる（spec「学期（Q）の判別と自動チェック」）。

自動チェックは「きっかけ」ごとに1回だけ行う。常に今のQのコースを入れ直すのではないので、
本人が手で外したコースに勝手にチェックが戻ることはない。きっかけは次の4つ：

  - 登録した時
  - Q が切り替わった時（sync_state に最後に処理した Q を記録して比べる）
  - コースが新しく見つかった時、または年度・学期・Qが初めて分かった時
  - Canvas と連携した時（連携の API から呼ぶ）

外すことはしない。終わったQのコースもチェックは残す。
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .jobs import state
from .models import CanvasLink, CanvasLinkCourse, Course, User, UserCourse
from .terms import CurrentQuarter, course_term, current_quarter_from_db, is_in_quarter

logger = logging.getLogger(__name__)

# 最後に自動チェックを行った Q（"2026-3" の形）
AUTO_SELECT_QUARTER = "auto_select_quarter"


def own_course_ids(db: Session, user: User) -> set[int]:
    """その人が受講しているとみなすコース。

    連携している人は、その人の Canvas のコース一覧。連携していない人は、運用者の
    Canvas に出ているコース（同じ学科の友人なら大半が同じ）。
    """
    if db.get(CanvasLink, user.id) is not None:
        rows = db.execute(
            select(CanvasLinkCourse.course_id).where(CanvasLinkCourse.user_id == user.id)
        ).scalars()
        return set(rows)
    rows = db.execute(select(Course.id).where(Course.admin_enrolled.is_(True))).scalars()
    return set(rows)


def current_quarter_course_ids(db: Session, cur: CurrentQuarter) -> set[int]:
    """表示中のコースのうち、今のQの授業のもの。"""
    courses = db.execute(
        select(Course).where(Course.is_hidden.is_(False), Course.is_active.is_(True))
    ).scalars()
    return {c.id for c in courses if is_in_quarter(course_term(c), cur)}


def auto_select_for_user(
    db: Session,
    user: User,
    cur: CurrentQuarter | None,
    *,
    only: Iterable[int] | None = None,
) -> list[int]:
    """その人に今のQのコースを追加する。追加したコースのIDを返す。"""
    if cur is None:
        return []
    targets = current_quarter_course_ids(db, cur) & own_course_ids(db, user)
    if only is not None:
        targets &= set(only)
    selected = set(
        db.execute(select(UserCourse.course_id).where(UserCourse.user_id == user.id)).scalars()
    )
    added = sorted(targets - selected)
    for course_id in added:
        db.add(UserCourse(user_id=user.id, course_id=course_id))
    db.flush()
    return added


def auto_select_for_all(
    db: Session, cur: CurrentQuarter | None, *, only: Iterable[int] | None = None
) -> int:
    """全員に今のQのコースを追加する。追加した件数を返す。"""
    if cur is None:
        return 0
    only_set = set(only) if only is not None else None
    total = 0
    for user in db.execute(select(User)).scalars():
        total += len(auto_select_for_user(db, user, cur, only=only_set))
    return total


def run_auto_selection(
    db: Session, now: datetime, *, changed_course_ids: Iterable[int] = ()
) -> int:
    """取得のたびに呼ぶ。Q の切り替わりと、新しく分かったコースを処理する。"""
    cur = current_quarter_from_db(db, now)
    if cur is None:
        return 0

    added = 0
    if state.get_value(db, AUTO_SELECT_QUARTER) != cur.key:
        added += auto_select_for_all(db, cur)
        state.set_value(db, AUTO_SELECT_QUARTER, cur.key)
        logger.info("Q が %s になったので自動チェック（%d件追加）", cur.key, added)
    else:
        changed = set(changed_course_ids)
        if changed:
            added += auto_select_for_all(db, cur, only=changed)
            if added:
                logger.info("新しく分かったコースを自動チェック（%d件追加）", added)
    return added
