"""運用者の管理画面の「要対応」と、メンバーごとの端末・取得の状態（spec「機能要件（MVP）」の管理画面）。"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .apns_push import push_target_filter
from .config import Settings
from .jobs import portal_sync, state
from .jobs import timetable_sync as ts
from .models import (
    Assignment,
    CanvasLink,
    IosDevice,
    MaterialBackup,
    PushSubscription,
    QuizAutoAttempt,
    ScheduledSubmission,
    User,
    UserSession,
)

FAILS_TO_REPORT = 3
EXPIRY_WARN = timedelta(days=3)
QUIZ_RECENT = timedelta(days=7)
QUIZ_STUCK = timedelta(minutes=10)
# 毎日1回（4:30）なので、少しの遅れは許して26時間
BACKUP_STALE = timedelta(hours=26)


def device_kind(user_agent: str | None, is_ios: bool) -> str:
    if is_ios:
        return "iOSアプリ"
    ua = user_agent or ""
    for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"),
                      ("Windows", "Windows"), ("Macintosh", "Mac・iPad")):
        if key in ua:
            return f"Web（{name}）"
    return "Web"


def devices_by_user(db: Session) -> dict[int, list[dict]]:
    """ログイン中の端末を、種類ごとに最後に使った日時でまとめる。"""
    versions = dict(db.execute(
        select(IosDevice.session_id, IosDevice.app_version).where(IosDevice.session_id.is_not(None))
    ).all())
    found: dict[int, dict[str, dict]] = {}
    for row in db.execute(select(UserSession)).scalars():
        kind = device_kind(row.user_agent, row.is_ios)
        seen = row.last_seen_at or row.created_at
        kinds = found.setdefault(row.user_id, {})
        if kind not in kinds or seen > kinds[kind]["last_seen_at"]:
            kinds[kind] = {"kind": kind, "last_seen_at": seen, "app_version": versions.get(row.id)}
    return {
        uid: sorted(kinds.values(), key=lambda d: d["last_seen_at"], reverse=True)
        for uid, kinds in found.items()
    }


def scheduled_rows(db: Session) -> list[dict]:
    rows = db.execute(
        select(ScheduledSubmission, User.display_name, Assignment.title)
        .join(User, User.id == ScheduledSubmission.user_id)
        .join(Assignment, Assignment.id == ScheduledSubmission.assignment_id)
        .where(ScheduledSubmission.status != "cancelled")
        .order_by(ScheduledSubmission.submit_at.desc())
    ).all()
    return [
        {"user_id": r.user_id, "display_name": name, "title": title, "submit_at": r.submit_at,
         "status": r.status, "error": r.last_error}
        for r, name, title in rows
    ]


def quiz_problem_rows(db: Session, now: datetime) -> list[dict]:
    """直近7日で、止まった・結果が確認できない小テストの自動提出。"""
    rows = db.execute(
        select(QuizAutoAttempt, User.display_name, Assignment.title)
        .join(User, User.id == QuizAutoAttempt.user_id)
        .join(Assignment, Assignment.id == QuizAutoAttempt.assignment_id)
        .where(QuizAutoAttempt.created_at >= now - QUIZ_RECENT)
        .order_by(QuizAutoAttempt.created_at.desc())
    ).all()
    return [
        {"user_id": r.user_id, "display_name": name, "title": title, "created_at": r.created_at,
         "status": r.status}
        for r, name, title in rows
        if r.status in ("stopped", "unknown")
        or (r.status in ("starting", "verifying") and r.created_at < now - QUIZ_STUCK)
    ]


def push_target_counts(db: Session) -> dict[int, int]:
    counts = dict(db.execute(
        select(PushSubscription.user_id, func.count()).group_by(PushSubscription.user_id)
    ).all())
    for uid, count in db.execute(
        select(IosDevice.user_id, func.count()).where(push_target_filter()).group_by(IosDevice.user_id)
    ).all():
        counts[uid] = counts.get(uid, 0) + count
    return counts


def user_problems(db: Session, now: datetime) -> dict[int, list[str]]:
    """人ごとの要対応。同じ判定を一覧と状況の両方で使う。"""
    links = {row.user_id: row for row in db.execute(select(CanvasLink)).scalars()}
    push = push_target_counts(db)
    failed = {r["user_id"] for r in scheduled_rows(db) if r["status"] == "failed"}
    quiz = {r["user_id"] for r in quiz_problem_rows(db, now)}
    result: dict[int, list[str]] = {}
    for user in db.execute(select(User)).scalars():
        problems: list[str] = []
        link = links.get(user.id)
        if link is None:
            if not user.is_admin:
                problems.append("Canvas未連携")
        elif link.status == "invalid":
            problems.append("Canvas連携が切れています")
        else:
            if link.fail_count >= FAILS_TO_REPORT:
                problems.append(f"課題の取得に{link.fail_count}回続けて失敗")
            if link.expires_at is not None and link.expires_at - now <= EXPIRY_WARN:
                problems.append("Canvasの期限がもうすぐ切れます")
        if not push.get(user.id):
            problems.append("通知オフ")
        elif state.get_value(db, f"{state.PUSH_FAILED_PREFIX}{user.id}"):
            problems.append("直近の通知を送れませんでした")
        if user.id in failed:
            problems.append("予約提出に失敗")
        if user.id in quiz:
            problems.append("小テストの自動提出を確認")
        result[user.id] = problems
    return result


def system_status(db: Session, settings: Settings, now: datetime) -> dict:
    backup_at = state.get_dt(db, state.BACKUP_LAST_OK_AT)
    used = db.execute(select(func.coalesce(func.sum(MaterialBackup.size), 0))).scalar_one()
    limit = settings.material_backup_max_mb * 1024 * 1024
    problems: list[str] = []
    if state.is_token_invalid(db):
        problems.append("運用者のCanvasトークンが無効です")
    fails = state.get_int(db, state.FAIL_COUNT)
    if fails >= FAILS_TO_REPORT:
        problems.append(f"課題の取得に{fails}回続けて失敗しています")
    for name, auth_key, fail_key in (
        ("学部時間割の取り込み", ts.AUTH_INVALID, ts.FAIL_COUNT),
        ("大学ポータルの取り込み", portal_sync.AUTH_INVALID, portal_sync.FAIL_COUNT),
    ):
        if state.get_value(db, auth_key) not in (None, "", "0"):
            problems.append(f"{name}がログインできず止まっています")
        elif state.get_int(db, fail_key) >= FAILS_TO_REPORT:
            problems.append(f"{name}が失敗し続けています")
    if backup_at is None:
        problems.append("バックアップがGitHubに届いた記録がまだありません")
    elif now - backup_at > BACKUP_STALE:
        problems.append("バックアップが1日以上届いていません")
    if limit and used >= limit * 0.9:
        problems.append("授業資料の保存が上限に近づいています")
    return {
        "problems": problems,
        "backup_last_ok_at": backup_at,
        "backup_full_ok_at": state.get_dt(db, state.BACKUP_FULL_OK_AT),
        "materials_bytes": int(used),
        "materials_max_bytes": limit,
    }
