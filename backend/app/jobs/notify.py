"""通知の判定ジョブ（spec「通知仕様」）。

1分ごとに DB だけを見て判定する。Canvas への問い合わせはしない。

判定のルール:
  1. 段階の選択：1つの課題で送信時刻を過ぎた段階が複数あれば、一番締切に近い段階だけを
     送り、残りは送信済み（skipped）にする
  2. まとめ送信：1回の判定で同じ人に複数の通知が出たら、1つの通知にまとめる
  3. 締切後は送らない：締切を過ぎた課題のリマインドは送らず、送信済みにする
  4. 深夜：通知を保留（held）し、終了時刻に1つにまとめて送る。ただし保留すると締切に
     間に合わなくなる通知（その夜の深夜時間帯が終わる前に締切が来るもの）は保留しない
  5. 新しいコースの初回取得：そのコースの課題は新着扱いにしない
  6. 二重送信の防止：人×課題×種類×締切のスナップショットで記録する

Canvas と連携している人（と運用者）には、さらに次の2つを送る：
  - 出したつもり（mismatch）：手で提出済みにしたのに Canvas では未提出の課題を、締切3時間前に
  - 採点・コメント・再提出の依頼（feedback_events）：取得で「なし→あり」に変わったもの

現在時刻はすべて引数で渡す（テストで時刻をずらすため）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..apns_push import push_target_filter
from ..config import get_settings
from ..models import (
    Assignment,
    AssignmentSource,
    CanvasLink,
    FeedbackEvent,
    Course,
    IosDevice,
    Notification,
    PushSubscription,
    User,
    UserAssignmentState,
    UserCourse,
)
from .sync import ADMIN_SOURCE, admin_user_id, user_source
from ..push import MAX_TTL_SEC, TAG_ADMIN, TAG_FEEDBACK, TAG_LINK, TAG_REMINDER, send_to_user
from . import state

logger = logging.getLogger(__name__)

JST = timezone(timedelta(hours=9))


def jst_text(dt: datetime) -> str:
    """日本時間の「9/29 23:59」形式（%-m は Windows で使えないので自前で組む）。"""
    local = dt.astimezone(JST)
    return f"{local.month}/{local.day} {local:%H:%M}"

Kind = Literal["new", "unlock", "24h", "3h", "1h", "admin", "mismatch", "graded", "feedback", "redo"]

# feedback_events から作る通知。notifications には記録せず、出来事の notified_at で管理する
EVENT_KINDS = frozenset({"graded", "feedback", "redo"})
EVENT_LABEL = {
    "graded": "採点結果が公開されました",
    "feedback": "先生からコメントが届きました",
    "redo": "再提出を求められています",
}
# これより古い出来事は送らない（通知を許可する前にたまった分が一度に届かないように）
EVENT_MAX_AGE = timedelta(days=7)
# 「出したつもり」を知らせる、締切の何時間前か
MISMATCH_HOURS = 3
# Canvas で提出状況が分かる提出方法。紙・外部ツール・Googleフォームなどは対象外
TRACKABLE_TYPES = frozenset({
    "online_upload", "online_text_entry", "online_url", "media_recording",
    "student_annotation", "online_quiz",
})

# 締切の何時間前に送る段階か。締切に近い順に並べる（段階の選択で先頭を優先）
STAGES: tuple[tuple[Kind, int], ...] = (("1h", 1), ("3h", 3), ("24h", 24))

STAGE_ENABLED_FIELD: dict[Kind, str] = {
    "1h": "notify_1h",
    "3h": "notify_3h",
    "24h": "notify_24h",
}

STAGE_LABEL: dict[Kind, str] = {"1h": "1時間", "3h": "3時間", "24h": "24時間"}


@dataclass(frozen=True)
class Candidate:
    """これから送る（または保留する）通知1件。"""

    user_id: int
    assignment_id: str
    kind: Kind
    due_at_snapshot: datetime | None
    title: str
    course_name: str
    due_at: datetime | None


@dataclass
class NotifyResult:
    sent_users: list[int]
    sent_count: int = 0
    skipped: int = 0
    held: int = 0
    removed_subscriptions: int = 0
    # 全端末への送信に失敗した人数。記録せず、次の判定で送り直す
    failed: int = 0
    # 判定の途中で例外が出て飛ばした人数・処理の数（/healthz で異常を知らせる）
    errors: int = 0

    def summary(self) -> str:
        return (
            f"送信{self.sent_count}人 保留{self.held} 送信済み扱い{self.skipped} "
            f"送信失敗{self.failed}人 例外{self.errors} 無効な通知先の削除{self.removed_subscriptions}"
        )


# --- 深夜の判定 ---


def in_quiet_hours(now: datetime, quiet_start: int, quiet_end: int) -> bool:
    """日本時間で深夜の時間帯かどうか。開始と終了が同じなら深夜なしとする。"""
    if quiet_start == quiet_end:
        return False
    hour = now.astimezone(JST).hour
    if quiet_start < quiet_end:
        return quiet_start <= hour < quiet_end
    return hour >= quiet_start or hour < quiet_end  # 日をまたぐ場合


def quiet_end_at(now: datetime, quiet_end: int) -> datetime:
    """今の深夜時間帯が終わる時刻（日本時間の quiet_end 時）を UTC で返す。"""
    local = now.astimezone(JST)
    end = local.replace(hour=quiet_end, minute=0, second=0, microsecond=0)
    if end <= local:
        end += timedelta(days=1)
    return end.astimezone(timezone.utc)


def must_send_during_quiet(
    now: datetime, due_at: datetime | None, quiet_end: int
) -> bool:
    """保留すると締切に間に合わなくなる通知か。

    深夜が明ける前に締切が来る課題のリマインドは、保留せずにそのまま送る。
    """
    if due_at is None:
        return False
    return due_at <= quiet_end_at(now, quiet_end)


# --- 候補の収集 ---


def _already(db: Session, user_id: int, assignment_id: str | None, kind: str,
             due_at_snapshot: datetime | None) -> Notification | None:
    """同じ通知の記録があれば返す（二重送信の防止）。"""
    stmt = select(Notification).where(
        Notification.user_id == user_id,
        Notification.assignment_id.is_(assignment_id) if assignment_id is None
        else Notification.assignment_id == assignment_id,
        Notification.kind == kind,
    )
    if due_at_snapshot is None:
        stmt = stmt.where(Notification.due_at_snapshot.is_(None))
    else:
        stmt = stmt.where(Notification.due_at_snapshot == due_at_snapshot)
    return db.execute(stmt).scalars().first()


def _record(
    db: Session,
    candidate: Candidate,
    status: str,
    now: datetime,
    *,
    sent: bool = False,
) -> Notification:
    row = _already(db, candidate.user_id, candidate.assignment_id, candidate.kind,
                   candidate.due_at_snapshot)
    if row is None:
        row = Notification(
            user_id=candidate.user_id,
            assignment_id=candidate.assignment_id,
            kind=candidate.kind,
            due_at_snapshot=candidate.due_at_snapshot,
            status=status,
            created_at=now,
        )
        db.add(row)
    else:
        row.status = status
    if sent:
        row.sent_at = now
    db.flush()
    return row


def _visible_assignments(db: Session, user: User) -> list[tuple[Assignment, Course]]:
    """その人が通知の対象にしている課題（選んだコース・未提出・ミュートなし）。"""
    rows = db.execute(
        select(Assignment, Course)
        .join(Course, Course.id == Assignment.course_id)
        .join(UserCourse, UserCourse.course_id == Assignment.course_id)
        .outerjoin(
            UserAssignmentState,
            (UserAssignmentState.assignment_id == Assignment.id)
            & (UserAssignmentState.user_id == user.id),
        )
        .where(
            UserCourse.user_id == user.id,
            Assignment.deleted_at.is_(None),
            Course.is_hidden.is_(False),
            UserAssignmentState.done_at.is_(None),
            UserAssignmentState.muted_at.is_(None),
        )
    ).all()
    return [(a, c) for a, c in rows]


def _source_keys(db: Session, user: User) -> list[str]:
    """その人の提出状況を持っている取得元。運用者は .env のトークン、ほかは連携しているトークン。"""
    keys: list[str] = []
    if user.is_admin and admin_user_id(db) == user.id:
        keys.append(ADMIN_SOURCE)
    link = db.get(CanvasLink, user.id)
    if link is not None and link.status == "ok":
        keys.append(user_source(user.id))
    return keys


def _trackable(assignment: Assignment) -> bool:
    try:
        types = json.loads(assignment.submission_types or "[]")
    except ValueError:
        return False
    return isinstance(types, list) and bool(TRACKABLE_TYPES.intersection(types))


def canvas_unsubmitted(db: Session, user: User, assignment: Assignment, state: UserAssignmentState | None) -> bool:
    """手で提出済みにしたのに、Canvas では未提出のままか（「出したつもり」）。

    本人の提出状況が分かる取得元があり、そのどれにも提出済みとして見えていない時だけ真。
    """
    if state is None or state.done_at is None or state.done_source != "manual":
        return False
    if not _trackable(assignment):
        return False
    keys = _source_keys(db, user)
    if not keys:
        return False
    rows = db.execute(
        select(AssignmentSource.submitted).where(
            AssignmentSource.assignment_id == assignment.id, AssignmentSource.source.in_(keys)
        )
    ).scalars().all()
    return bool(rows) and not any(rows)


def collect_mismatch(db: Session, user: User, now: datetime) -> list[Candidate]:
    """出したつもりの課題を、締切の3時間前から締切までの間に1回だけ知らせる。"""
    if not _source_keys(db, user):
        return []
    rows = db.execute(
        select(Assignment, Course, UserAssignmentState)
        .join(Course, Course.id == Assignment.course_id)
        .join(
            UserAssignmentState,
            (UserAssignmentState.assignment_id == Assignment.id)
            & (UserAssignmentState.user_id == user.id),
        )
        .where(
            Assignment.deleted_at.is_(None),
            Assignment.due_at.is_not(None),
            Assignment.due_at > now,
            Assignment.due_at <= now + timedelta(hours=MISMATCH_HOURS),
            UserAssignmentState.done_source == "manual",
            UserAssignmentState.done_at.is_not(None),
            UserAssignmentState.muted_at.is_(None),
        )
    ).all()
    out: list[Candidate] = []
    for assignment, course, ua_state in rows:
        if not canvas_unsubmitted(db, user, assignment, ua_state):
            continue
        if _already(db, user.id, assignment.id, "mismatch", assignment.due_at) is not None:
            continue
        out.append(
            Candidate(user.id, assignment.id, "mismatch", assignment.due_at, assignment.title,
                      course.display_name or course.name, assignment.due_at)
        )
    return out


def collect_events(db: Session, user: User, now: datetime) -> tuple[list[Candidate], list[FeedbackEvent]]:
    """まだ送っていない採点・コメント・再提出の依頼。古いもの・通知オフの人の分は送らずに済ませる。"""
    events = db.execute(
        select(FeedbackEvent).where(
            FeedbackEvent.user_id == user.id, FeedbackEvent.notified_at.is_(None)
        ).order_by(FeedbackEvent.id)
    ).scalars().all()
    candidates: list[Candidate] = []
    pending: list[FeedbackEvent] = []
    for ev in events:
        assignment = db.get(Assignment, ev.assignment_id)
        if (
            not user.notify_feedback
            or assignment is None
            or assignment.deleted_at is not None
            or now - ev.created_at > EVENT_MAX_AGE
        ):
            ev.notified_at = now  # 送らずに済ませる
            continue
        course = db.get(Course, assignment.course_id)
        candidates.append(
            Candidate(user.id, assignment.id, ev.kind, None, assignment.title,  # type: ignore[arg-type]
                      (course.display_name or course.name) if course else "", assignment.due_at)
        )
        pending.append(ev)
    return candidates, pending


def collect_for_user(db: Session, user: User, now: datetime) -> list[Candidate]:
    """その人に今出すべき通知の候補を作る。記録済みのものは除く。

    締切を過ぎた段階や、より手前の段階は skipped として記録する（ルール1・3）。
    """
    candidates: list[Candidate] = []

    for assignment, course in _visible_assignments(db, user):
        course_name = course.display_name or course.name

        # 新しい課題（ルール5：コースの初回取得分は出さない）
        if (
            user.notify_new
            and assignment.first_seen_at != course.first_synced_at
            and not assignment.no_new_notice
        ):
            # 自分が登録する前からあった課題は「新着」ではない
            if assignment.first_seen_at > user.created_at:
                if _already(db, user.id, assignment.id, "new", None) is None:
                    candidates.append(
                        Candidate(user.id, assignment.id, "new", None, assignment.title,
                                  course_name, assignment.due_at)
                    )

        # ロック解除
        if (
            user.notify_new
            and assignment.unlock_at is not None
            and assignment.unlock_at <= now
            and assignment.unlock_at > user.created_at
            # 見つけた時にもう公開されていた課題は「新着」で足りる。ロックされていた状態を
            # 見たことがある課題だけ「ロック解除」を送る
            and assignment.unlock_at > assignment.first_seen_at
            and _already(db, user.id, assignment.id, "unlock", None) is None
        ):
            candidates.append(
                Candidate(user.id, assignment.id, "unlock", None, assignment.title,
                          course_name, assignment.due_at)
            )

        if assignment.due_at is None:
            continue  # 締切なしの課題はリマインドしない

        # 締切リマインド。締切に近い段階から見て、最初の1つだけ送る（ルール1）
        chosen: Candidate | None = None
        for kind, hours in STAGES:
            if not getattr(user, STAGE_ENABLED_FIELD[kind]):
                continue
            send_at = assignment.due_at - timedelta(hours=hours)
            if now < send_at:
                continue  # まだ送る時刻ではない
            if _already(db, user.id, assignment.id, kind, assignment.due_at) is not None:
                continue  # 送信済み

            cand = Candidate(user.id, assignment.id, kind, assignment.due_at,
                             assignment.title, course_name, assignment.due_at)
            if assignment.due_at <= now:
                # ルール3：締切を過ぎたリマインドは送らず、送信済みにする
                _record(db, cand, "skipped", now)
            elif chosen is None:
                chosen = cand
            else:
                # ルール1：より手前の段階は送らずに送信済みにする
                _record(db, cand, "skipped", now)

        if chosen is not None:
            candidates.append(chosen)

    return candidates


# --- 文面 ---


# 同じ課題の候補が複数ある時に、代表にする順（先ほど見つけた新着でも、締切が近ければ締切を前に出す）
_PRIMARY_ORDER = ("mismatch", "1h", "3h", "24h", "unlock", "new", "graded", "feedback", "redo")


def _merge_same_assignment(candidates: list[Candidate]) -> list[tuple[Candidate, list[Candidate]]]:
    """同じ課題の候補を1つにまとめる。戻り値は（代表, その課題の全候補）の並び。

    公開されたばかりで締切が近い課題は、「新着」と「24時間前」が同時に出る。そのまま並べると
    同じ課題が2件として数えられ、本文にも2回出てしまう。
    """
    groups: dict[str, list[Candidate]] = {}
    for c in candidates:
        groups.setdefault(c.assignment_id, []).append(c)
    merged: list[tuple[Candidate, list[Candidate]]] = []
    for group in groups.values():
        group.sort(key=lambda c: _PRIMARY_ORDER.index(c.kind) if c.kind in _PRIMARY_ORDER else 99)
        merged.append((group[0], group))
    return merged


def _remaining_label(kind: str, due_at: datetime | None, now: datetime) -> str:
    """題名の「あと○○」。段階の時刻どおりに送る時は段階の名前、遅れて送る時は実際の残り時間。"""
    hours = dict(STAGES)[kind]  # type: ignore[index]
    if due_at is None or due_at - now >= timedelta(hours=hours, minutes=-5):
        return STAGE_LABEL[kind]  # type: ignore[index]
    minutes = max(1, int((due_at - now).total_seconds() // 60))
    h, m = divmod(minutes, 60)
    if h == 0:
        return f"{m}分"
    return f"{h}時間{m}分" if m else f"{h}時間"


def compose_message(candidates: list[Candidate], now: datetime) -> tuple[str, str, str]:
    """(タイトル, 本文, 開くURL) を作る。複数なら1つにまとめる（ルール2）。"""
    merged = _merge_same_assignment(candidates)
    if len(merged) == 1 and len(candidates) > 1:
        # 1つの課題について複数（新着＋締切など）。1件の通知として、両方の意味を1つの文にまとめる
        primary, group = merged[0]
        kinds = {c.kind for c in group}
        due_text = jst_text(primary.due_at) if primary.due_at else ""
        reminder = next((c for c in group if c.kind in ("1h", "3h", "24h")), None)
        if reminder is not None and kinds & {"new", "unlock"}:
            head = "新しい課題" if "new" in kinds else "課題が公開されました"
            return (
                f"{head}（あと{_remaining_label(reminder.kind, reminder.due_at, now)}で締切）",
                f"{primary.title}（{primary.course_name}）{due_text} まで",
                f"/a/{primary.assignment_id}",
            )
    candidates = [primary for primary, _ in merged]
    if len(candidates) == 1:
        c = candidates[0]
        url = f"/a/{c.assignment_id}"
        if c.kind == "new":
            return "新しい課題", f"{c.title}（{c.course_name}）", url
        if c.kind == "unlock":
            return "課題が公開されました", f"{c.title}（{c.course_name}）", url
        if c.kind in EVENT_KINDS:
            return EVENT_LABEL[c.kind], f"{c.title}（{c.course_name}）", url
        if c.kind == "mismatch":
            due_text = jst_text(c.due_at) if c.due_at else ""
            return (
                "Canvasでは未提出です",
                f"{c.title}（{c.course_name}）は提出済みにしていますが、Canvasでは未提出のままです。"
                f"{due_text} まで",
                url,
            )
        due_text = jst_text(c.due_at) if c.due_at else ""
        return (
            f"あと{_remaining_label(c.kind, c.due_at, now)}で締切",
            f"{c.title}（{c.course_name}）{due_text} まで",
            url,
        )

    reminders = [c for c in candidates if c.kind in ("1h", "3h", "24h")]
    news = [c for c in candidates if c.kind == "new"]
    unlocks = [c for c in candidates if c.kind == "unlock"]
    mismatches = [c for c in candidates if c.kind == "mismatch"]
    events = [c for c in candidates if c.kind in EVENT_KINDS]

    parts: list[str] = []
    if mismatches:
        parts.append(f"Canvasでは未提出の課題が{len(mismatches)}件")
    if reminders:
        parts.append(f"締切が近い課題が{len(reminders)}件")
    if news:
        parts.append(f"新しい課題が{len(news)}件")
    if unlocks:
        parts.append(f"公開された課題が{len(unlocks)}件")
    if events:
        parts.append(f"採点・コメントなどが{len(events)}件")
    title = "、".join(parts) + "あります"

    # 締切が近い順に並べて、先頭3件を本文に出す。締切を過ぎたもの（遅れて見つかった課題など）は、
    # これからの締切より後ろに置く
    ordered = sorted(
        candidates,
        key=lambda c: (
            c.due_at is not None and c.due_at <= now,
            c.due_at is None,
            c.due_at or datetime.max.replace(tzinfo=timezone.utc),
        ),
    )
    lines = []
    for c in ordered[:3]:
        due_text = jst_text(c.due_at) if c.due_at else "締切なし"
        lines.append(f"・{c.title}（{due_text}）")
    if len(ordered) > 3:
        lines.append(f"ほか{len(ordered) - 3}件")
    return title, "\n".join(lines), "/"


# 段階ごとの、次の段階までの残り時間（この時刻を過ぎたら、次の通知が代わりに出る）
_NEXT_STAGE = {"24h": timedelta(hours=3), "3h": timedelta(hours=1), "1h": timedelta(0)}


def message_ttl(candidates: list[Candidate], now: datetime) -> int:
    """通知サービスに預けておく秒数。端末がオフラインでも、役に立つ間は後から届くようにする。

    締切のリマインドは次の段階か締切まで、それ以外は締切まで（締切なし・過ぎたものは1日）。
    まとめた通知は一番長いものに合わせる。
    """
    longest = 0.0
    for c in candidates:
        if c.due_at is None or c.due_at <= now:
            left = float(MAX_TTL_SEC)
        else:
            left = (c.due_at - _NEXT_STAGE.get(c.kind, timedelta(0)) - now).total_seconds()
        longest = max(longest, left)
    return int(min(max(longest, 60), MAX_TTL_SEC))


# --- 判定の本体 ---


def _held_candidates(db: Session, user: User, now: datetime) -> list[Candidate]:
    """保留していた通知を Candidate に戻す。"""
    rows = db.execute(
        select(Notification).where(
            Notification.user_id == user.id, Notification.status == "held"
        )
    ).scalars().all()

    result: list[Candidate] = []
    for row in rows:
        assignment = db.get(Assignment, row.assignment_id) if row.assignment_id else None
        if assignment is None or assignment.deleted_at is not None:
            row.status = "skipped"
            continue
        # 保留している間に締切を過ぎたら送らない（ルール3）
        if row.kind in ("1h", "3h", "24h", "mismatch") and assignment.due_at and assignment.due_at <= now:
            row.status = "skipped"
            continue
        state = db.get(UserAssignmentState, {"user_id": user.id, "assignment_id": assignment.id})
        # 出したつもり：保留している間に Canvas で提出していたら送らない
        if row.kind == "mismatch":
            if not canvas_unsubmitted(db, user, assignment, state):
                row.status = "skipped"
                continue
        # 保留している間に提出済み・ミュートにした、またはコースを外した課題は送らない
        # （深夜0時に保留した「24時間前」を、朝6時に提出した後の7時に送ってしまわないように）
        elif row.kind in ("new", "unlock", "1h", "3h", "24h"):
            done_or_muted = state is not None and (state.done_at is not None or state.muted_at is not None)
            selected = db.get(UserCourse, {"user_id": user.id, "course_id": assignment.course_id})
            if done_or_muted or selected is None:
                row.status = "skipped"
                continue
        course = db.get(Course, assignment.course_id)
        result.append(
            Candidate(
                user.id,
                assignment.id,
                row.kind,  # type: ignore[arg-type]
                row.due_at_snapshot,
                assignment.title,
                (course.display_name or course.name) if course else "",
                assignment.due_at,
            )
        )
    return result


def _expire_stale_held(db: Session, now: datetime) -> None:
    """締切を過ぎた保留を送信済み扱い（skipped）にする。送り先がない人の分も含めて。"""
    rows = db.execute(
        select(Notification)
        .join(Assignment, Assignment.id == Notification.assignment_id)
        .where(
            Notification.status == "held",
            Assignment.due_at.is_not(None),
            Assignment.due_at <= now,
        )
    ).scalars().all()
    for row in rows:
        row.status = "skipped"


def notify_once(
    db: Session,
    now: datetime,
    sender: Callable[[Session, int, str, str, str], tuple[int, int]] | None = None,
) -> NotifyResult:
    """1回分の判定。sender を差し替えるとテストで送信を止められる。

    1人の判定で例外が出ても、その人の分だけ取り消して次の人へ進む。送り終えた人の記録は
    その場で確定する（後の人の失敗で記録が消え、同じ通知が毎分届くのを防ぐ）。
    """
    result = NotifyResult(sent_users=[])

    # 送り先がなくなった人の保留は送られないまま残るので、締切を過ぎたものは送信済み扱いにする
    _expire_stale_held(db, now)
    db.commit()

    user_ids = db.execute(select(User.id).order_by(User.id)).scalars().all()
    # 通知の送り先がまだない人（登録した直後で「通知を許可する」の前など）は判定しない。
    # 判定すると送れないまま候補を使い切ってしまい、許可した後に届かなくなる
    web_targets = set(db.execute(select(PushSubscription.user_id).distinct()).scalars())
    ios_rows = db.execute(
        select(IosDevice).where(
            push_target_filter(),
        )
    ).scalars().all()
    ios_by_user: dict[int, list[IosDevice]] = {}
    for dev in ios_rows:
        ios_by_user.setdefault(dev.user_id, []).append(dev)
    with_targets = web_targets | set(ios_by_user.keys())
    for user_id in user_ids:
        if user_id not in with_targets:
            continue
        try:
            user = db.get(User, user_id)
            if user is None:
                continue
            _notify_user(db, user, now, sender, result, user_id in web_targets, ios_by_user.get(user_id, []))
            db.commit()
        except Exception:  # noqa: BLE001 - 1人の失敗でほかの人の通知を止めない
            db.rollback()
            result.errors += 1
            logger.exception("通知判定に失敗（この人だけ飛ばす）: user_id=%s", user_id)
    return result


def _is_urgent(c: Candidate, now: datetime) -> bool:
    """集中モード中も出してほしい通知（締切まで1時間以内と「Canvasでは未提出」）。"""
    if c.kind in ("1h", "mismatch"):
        return True
    return c.kind in ("3h", "24h") and c.due_at is not None and c.due_at - now <= timedelta(hours=1)


def _covered_by_devices(
    db: Session, user: User, now: datetime, candidates: list[Candidate], devices: list[IosDevice]
) -> list[Candidate]:
    """すべての端末が自分の予約で知らせる締切のリマインド。

    hybrid は端末の状態がサーバーと一致している時、端末の通知だけ（local_only）は予約できている時。
    local_only の端末がまだ知らない課題（最後の報告より後に見つかったもの）は、サーバーから送る。
    """
    if not all(
        d.notif_mode in ("hybrid", "local_only")
        and d.local_horizon_at is not None
        and d.local_horizon_at >= now
        and d.local_state_hash
        for d in devices
    ):
        return []
    hybrid = [d for d in devices if d.notif_mode == "hybrid"]
    if hybrid:
        current_hash = compute_pending_state_hash(db, user.id)
        if not all(d.local_state_hash == current_hash for d in hybrid):
            return []
    min_horizon = min(d.local_horizon_at for d in devices if d.local_horizon_at is not None)

    covered: list[Candidate] = []
    for c in candidates:
        if c.kind not in ("24h", "3h", "1h") or c.due_at is None or c.due_at > min_horizon:
            continue
        assignment = db.get(Assignment, c.assignment_id)
        if assignment is None:
            continue
        if all(
            d.last_seen_at is not None and assignment.first_seen_at <= d.last_seen_at
            for d in devices
            if d.notif_mode == "local_only"
        ):
            covered.append(c)
    return covered


def _notify_user(
    db: Session,
    user: User,
    now: datetime,
    sender: Callable[[Session, int, str, str, str], tuple[int, int]] | None,
    result: NotifyResult,
    has_web: bool,
    user_ios: list[IosDevice],
) -> None:
    """1人分の判定と送信。"""
    quiet = in_quiet_hours(now, user.quiet_start, user.quiet_end)
    fresh = collect_for_user(db, user, now) + collect_mismatch(db, user, now)
    # 採点などの出来事は深夜は送らず、出来事のまま残して明けてから送る
    event_cands, events = ([], []) if quiet else collect_events(db, user, now)

    to_send: list[Candidate] = []
    if quiet:
        # ルール4：保留する。ただし締切に間に合わなくなるものはそのまま送る
        for c in fresh:
            if must_send_during_quiet(now, c.due_at, user.quiet_end):
                to_send.append(c)
            else:
                _record(db, c, "held", now)
                result.held += 1
    else:
        # 深夜が明けたので、保留していた分もまとめて送る
        to_send = _held_candidates(db, user, now) + fresh
    to_send += event_cands

    if not to_send:
        return

    # iOS の端末が締切を自分で知らせる分は、締切段階 (24h/3h/1h) のサーバー送信を抑止し、
    # 新着・採点などの突発通知だけを送る
    if user_ios and (not has_web or any(d.mute_web_push for d in user_ios)):
        remaining: list[Candidate] = []
        covered = _covered_by_devices(db, user, now, to_send, user_ios)
        for c in to_send:
            if c in covered:
                _record(db, c, "sent", now, sent=True)
                result.skipped += 1
            else:
                remaining.append(c)
        to_send = remaining
        if not to_send:
            return

    title, body, url = compose_message(to_send, now)
    if sender is not None:
        sent, removed = sender(db, user.id, title, body, url)
    else:
        # 採点などだけの通知は別の種類にして、後から来た締切のリマインドで消えないようにする
        only_events = all(c.kind in EVENT_KINDS for c in to_send)
        sent, removed = send_to_user(
            db, user.id, title=title, body=body, url=url,
            tag=TAG_FEEDBACK if only_events else TAG_REMINDER,
            ttl=message_ttl(to_send, now),
            due_at=to_send[0].due_at if len(to_send) == 1 and to_send[0].kind in _NEXT_STAGE else None,
            urgent=any(_is_urgent(c, now) for c in to_send),
        )
    result.removed_subscriptions += removed

    if sent == 0:
        # 1台にも届かなかった。送信済みにせず、次の判定で送り直す
        # （保留していた分は held のまま残る。締切を過ぎれば通常のルールで送信済みになる）
        result.failed += 1
        return
    for c in to_send:
        if c.kind not in EVENT_KINDS:
            _record(db, c, "sent", now, sent=True)
    for ev in events:
        ev.notified_at = now
    result.sent_count += 1
    result.sent_users.append(user.id)


def notify_admins(db: Session, now: datetime, sender: Callable[..., tuple[int, int]] | None = None) -> int:
    """取得が続けて失敗している時とトークンが無効な時に、運用者へ警告を送る。

    同じ内容を何度も送らないよう、sync_state に最後に警告した時刻を残す。
    """
    fails = state.get_int(db, state.FAIL_COUNT)
    token_invalid = state.is_token_invalid(db)
    if not token_invalid and fails < state.FAIL_WARN_THRESHOLD:
        return 0

    last_warned = state.get_dt(db, state.ADMIN_WARNED_AT)
    if last_warned is not None and (now - last_warned) < timedelta(hours=1):
        return 0

    title = "Canvas の取得が止まっています"
    body = (
        "トークンが無効です。.env を差し替えてください。"
        if token_invalid
        else f"取得の失敗が{fails}回続いています。"
    )

    def default_sender(db_: Session, user_id: int, **kw: Any) -> tuple[int, int]:
        return send_to_user(db_, user_id, tag=TAG_ADMIN, **kw)

    send = sender or default_sender
    admins = db.execute(select(User).where(User.is_admin.is_(True))).scalars().all()
    count = 0
    for admin in admins:
        sent, _removed = send(db, admin.id, title=title, body=body, url="/admin")
        db.add(
            Notification(
                user_id=admin.id,
                assignment_id=None,
                kind="admin",
                due_at_snapshot=None,
                status="sent" if sent else "skipped",
                created_at=now,
                sent_at=now if sent else None,
            )
        )
        count += sent
    state.set_dt(db, state.ADMIN_WARNED_AT, now)
    db.flush()
    return count


def notify_invalid_links(
    db: Session, now: datetime, sender: Callable[..., tuple[int, int]] | None = None
) -> int:
    """Canvas 連携が切れた人に、本人にだけ1回知らせる（spec「通知仕様」）。

    深夜の時間帯は送らず、明けてから送る。
    """
    def default_sender(db_: Session, user_id: int, **kw: Any) -> tuple[int, int]:
        return send_to_user(db_, user_id, tag=TAG_LINK, **kw)

    send = sender or default_sender
    count = 0
    links = db.execute(
        select(CanvasLink).where(
            CanvasLink.status == "invalid", CanvasLink.invalid_notified_at.is_(None)
        )
    ).scalars().all()
    for link in links:
        user = db.get(User, link.user_id)
        if user is None or in_quiet_hours(now, user.quiet_start, user.quiet_end):
            continue
        sent, _removed = send(
            db,
            user.id,
            title="Canvas連携が切れました",
            body="トークンの期限切れか削除が原因です。設定画面からもう一度連携してください。",
            url="/settings/canvas",
        )
        link.invalid_notified_at = now
        count += sent
    db.flush()
    return count


# 通知判定は同時に2つ走らせない。1分ごとの定期判定と、取得の直後の判定が重なると、
# 両方が同じ候補を集めて二重に送ってしまう
_NOTIFY_LOCK = threading.Lock()


def run_notify_job(session_factory: Any, now: datetime | None = None) -> NotifyResult | None:
    """スケジューラから1分ごとに呼ばれる入口。取得の直後にも呼ばれる。"""
    get_settings()  # .env の読み込みを起動時に済ませておく

    with _NOTIFY_LOCK:
        # 錠を待った後の時刻で判定する
        now = now or datetime.now(timezone.utc)
        from .timetable_notify import notify_timetable_changes
        from .token_expiry import notify_token_expiry

        with session_factory() as db:
            result = notify_once(db, now)

        # 種類ごとに分けて実行する。1つが失敗しても、残りの通知は出す
        for step in (notify_admins, notify_invalid_links, notify_token_expiry, notify_timetable_changes):
            try:
                with session_factory() as db:
                    step(db, now)
                    db.commit()
            except Exception:  # noqa: BLE001
                result.errors += 1
                logger.exception("通知の処理に失敗（この種類だけ飛ばす）: %s", step.__name__)
        if result.sent_count or result.held or result.skipped or result.failed or result.errors:
            logger.info("通知判定: %s", result.summary())
        return result


def compute_pending_state_hash(db: Session, user_id: int) -> str:
    """そのユーザーの選択コース内の未提出・非ミュート課題集合から決定論的ハッシュ（先頭16文字）を返す。"""
    rows = db.execute(
        select(Assignment.id, Assignment.due_at)
        .join(Course, Course.id == Assignment.course_id)
        .join(UserCourse, UserCourse.course_id == Assignment.course_id)
        .outerjoin(
            UserAssignmentState,
            (UserAssignmentState.assignment_id == Assignment.id)
            & (UserAssignmentState.user_id == user_id),
        )
        .where(
            UserCourse.user_id == user_id,
            Assignment.deleted_at.is_(None),
            Course.is_hidden.is_(False),
            UserAssignmentState.done_at.is_(None),
            UserAssignmentState.muted_at.is_(None),
        )
    ).all()
    tokens = sorted(
        f"{aid}:{due.astimezone(timezone.utc).isoformat() if due is not None else ''}"
        for aid, due in rows
    )
    return hashlib.sha256("\n".join(tokens).encode("utf-8")).hexdigest()[:16]


def has_push_targets(db: Session) -> bool:
    """通知先が1つもなければ判定を省ける（開発時のログを静かにする）。"""
    if db.execute(select(PushSubscription).limit(1)).scalars().first() is not None:
        return True
    return (
        db.execute(
            select(IosDevice)
            .where(
                push_target_filter(),
            )
            .limit(1)
        )
        .scalars()
        .first()
        is not None
    )
