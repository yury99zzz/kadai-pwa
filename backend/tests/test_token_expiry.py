"""トークンの期限（spec「トークンの期限」）と、運用者のトークンが使えない時の予備の取得。"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
from sqlalchemy.orm import Session

from app.canvas.client import CanvasClient, token_hint
from app.jobs import member_sync, state
from app.jobs.member_sync import plan_fast_fetch
from app.jobs.token_expiry import (
    ADMIN_EXPIRY_STAGE,
    ADMIN_TOKEN_EXPIRES_AT,
    expiry_stage,
    notify_token_expiry,
    refresh_admin_expiry,
    set_link_expiry,
    should_notify,
)
from app.models import CanvasLink, CanvasLinkCourse, Course, PushSubscription, User
from app.terms import current_quarter_from_db

# 日本時間 2026-09-29 12:00
NOW = datetime(2026, 9, 29, 3, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _延長を切る(monkeypatch: pytest.MonkeyPatch) -> None:
    """このファイルは従来の「期限の7日前と1日前の通知」を確かめる。自動延長は test_token_extend.py。"""
    from app.config import Settings

    monkeypatch.setattr(
        "app.jobs.token_expiry.get_settings",
        lambda: Settings(token_auto_extend_enabled=False),
    )


def test_トークンのヒントはID_先頭5文字() -> None:
    assert token_hint("1234~abcdefghij") == "1234~abcde"
    assert token_hint("abcdefghij") is None
    assert token_hint("12~abc") is None


def test_トークン自身の情報をヒントで聞く() -> None:
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(str(req.url))
        return httpx.Response(200, json={"expires_at": "2026-12-26T15:00:00Z", "purpose": "bot"})

    async def run() -> Any:
        async with CanvasClient("https://x", "1234~abcdefghijk",
                                client=httpx.AsyncClient(transport=httpx.MockTransport(handler))) as c:
            return await c.fetch_token_info()

    info = asyncio.run(run())
    assert info["expires_at"] == "2026-12-26T15:00:00Z"
    # トークン全体は URL に出さない（先頭5文字だけ）
    assert seen == ["https://x/api/v1/users/self/tokens/1234~abcde"] or seen == ["https://x/api/v1/users/self/tokens/1234%7Eabcde"]
    assert "fghijk" not in seen[0]


@pytest.mark.parametrize(
    ("left", "stage"),
    [
        (timedelta(days=30), None),
        (timedelta(days=7, hours=1), None),
        (timedelta(days=6), "7d"),
        (timedelta(hours=20), "1d"),
        (timedelta(hours=-1), None),  # 切れたら 401 で扱う
    ],
)
def test_知らせる段階(left: timedelta, stage: str | None) -> None:
    assert expiry_stage(NOW + left, NOW) == stage
    assert expiry_stage(None, NOW) is None


def test_7日前を知らせた後でも1日前は知らせる() -> None:
    assert should_notify("7d", None)
    assert not should_notify("7d", "7d")
    assert should_notify("1d", "7d")
    assert not should_notify("1d", "1d")
    assert not should_notify("7d", "1d")


class Sender:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, _db: Session, user_id: int, **kw: Any) -> tuple[int, int]:
        self.calls.append({"user_id": user_id, **kw})
        return 1, 0


@pytest.fixture
def friend(db: Session) -> User:
    u = User(display_name="友人", created_at=NOW - timedelta(days=10))
    db.add(u)
    db.flush()
    db.add(PushSubscription(user_id=u.id, endpoint="https://example.test/f", p256dh="k", auth="a"))
    db.add(CanvasLink(user_id=u.id, token_enc="x", canvas_user_id=9))
    db.flush()
    return u


def test_友人の連携の期限が近づいたら7日前と1日前に1回ずつ知らせる(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=6), NOW)
    sender = Sender()
    notify_token_expiry(db, NOW, sender)
    notify_token_expiry(db, NOW + timedelta(hours=1), sender)
    assert [c["title"] for c in sender.calls] == ["Canvas連携の期限が近づいています"]
    assert sender.calls[0]["url"] == "/settings/canvas"
    notify_token_expiry(db, NOW + timedelta(days=5, hours=1), sender)  # 残り23時間
    assert len(sender.calls) == 2


def test_貼り直して期限が変わったら知らせ直す(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=6), NOW)
    sender = Sender()
    notify_token_expiry(db, NOW, sender)
    set_link_expiry(link, NOW + timedelta(days=90), NOW)  # 新しいトークン
    assert link.expiry_notified_stage is None
    notify_token_expiry(db, NOW, sender)
    assert len(sender.calls) == 1  # 90日先なのでまだ知らせない
    notify_token_expiry(db, NOW + timedelta(days=84), sender)
    assert len(sender.calls) == 2


def test_深夜は期限の通知を待つ(db: Session, friend: User) -> None:
    set_link_expiry(db.get(CanvasLink, friend.id), NOW + timedelta(days=3), NOW)
    sender = Sender()
    notify_token_expiry(db, datetime(2026, 9, 29, 17, 0, tzinfo=timezone.utc), sender)  # 日本時間 2:00
    assert sender.calls == []
    notify_token_expiry(db, datetime(2026, 9, 29, 22, 0, tzinfo=timezone.utc), sender)  # 日本時間 7:00
    assert len(sender.calls) == 1


def test_期限なしのトークンは知らせない(db: Session, friend: User) -> None:
    set_link_expiry(db.get(CanvasLink, friend.id), None, NOW)
    sender = Sender()
    notify_token_expiry(db, NOW, sender)
    assert sender.calls == []


def test_運用者のトークンの期限を1日1回読み_近づいたら運用者に知らせる(db: Session) -> None:
    admin = User(display_name="運用者", is_admin=True, created_at=NOW - timedelta(days=10))
    db.add(admin)
    db.flush()
    db.add(PushSubscription(user_id=admin.id, endpoint="https://example.test/a", p256dh="k", auth="a"))
    db.flush()

    calls: list[int] = []

    class C:
        async def fetch_token_info(self) -> dict:
            calls.append(1)
            return {"expires_at": (NOW + timedelta(days=5)).isoformat()}

    asyncio.run(refresh_admin_expiry(db, C(), NOW))  # type: ignore[arg-type]
    asyncio.run(refresh_admin_expiry(db, C(), NOW + timedelta(hours=3)))  # type: ignore[arg-type]
    assert len(calls) == 1  # 1日1回
    assert state.get_dt(db, ADMIN_TOKEN_EXPIRES_AT) == NOW + timedelta(days=5)

    sender = Sender()
    notify_token_expiry(db, NOW, sender)
    notify_token_expiry(db, NOW + timedelta(minutes=1), sender)
    assert [c["title"] for c in sender.calls] == ["運用者のCanvasトークンの期限が近づいています"]
    assert ".env" in sender.calls[0]["body"] and sender.calls[0]["url"] == "/admin"
    assert state.get_value(db, ADMIN_EXPIRY_STAGE) == "7d"


# --- 運用者のトークンが使えない時の予備の取得 ---


def test_運用者のトークンが使えない時は友人のトークンで運用者のコースも取る(db: Session, friend: User) -> None:
    for cid, admin in ((100, True), (200, False)):
        db.add(Course(id=cid, name=f"科目{cid}", first_synced_at=NOW, term_year=2026, term_half="後",
                      quarter=3, admin_enrolled=admin))
    db.flush()
    link = db.get(CanvasLink, friend.id)
    link.initial_synced_at = NOW - timedelta(days=1)
    db.add_all([CanvasLinkCourse(user_id=friend.id, course_id=100), CanvasLinkCourse(user_id=friend.id, course_id=200)])
    db.flush()
    cur = current_quarter_from_db(db, NOW)

    assert plan_fast_fetch(db, NOW, cur) == {friend.id: [200]}
    assert plan_fast_fetch(db, NOW, cur, include_admin_courses=True) == {friend.id: [100, 200]}


def test_run_member_syncは運用者のトークンが無効なら予備に切り替える(
    db: Session, session_factory: Any, friend: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cryptography.fernet import Fernet

    from app.canvas.token_crypto import encrypt_token
    from app.config import Settings

    key = Fernet.generate_key().decode()
    monkeypatch.setattr(member_sync, "get_settings", lambda: Settings(
        canvas_base_url="https://x", canvas_token="admin-token", canvas_token_key=key))
    db.add(Course(id=100, name="運用者の科目", first_synced_at=NOW, term_year=2026, term_half="後",
                  quarter=3, admin_enrolled=True))
    db.flush()
    link = db.get(CanvasLink, friend.id)
    link.token_enc = encrypt_token("tok-f", key)
    link.initial_synced_at = NOW - timedelta(days=1)
    link.next_sync_at = NOW + timedelta(minutes=10)
    link.expiry_checked_at = NOW
    db.add(CanvasLinkCourse(user_id=friend.id, course_id=100))
    db.flush()
    state.mark_token_invalid(db, True)
    db.flush()

    calls: list[tuple[str, str, Any]] = []

    class Client:
        def __init__(self, token: str) -> None:
            self.token = token

        async def __aenter__(self) -> "Client":
            return self

        async def __aexit__(self, *_a: object) -> None:
            pass

        async def fetch_planner_items(self, *, days_back: int = 1, course_ids: list[int] | None = None) -> list:
            calls.append((self.token, "planner", course_ids))
            return []

        async def fetch_undated_items(self, course_id: int) -> list:
            calls.append((self.token, "undated", course_id))
            return []

    asyncio.run(member_sync.run_member_sync(session_factory, NOW, client_factory=lambda _b, t: Client(t)))
    assert ("tok-f", "planner", [100]) in calls
    assert ("tok-f", "undated", 100) in calls
    assert all(c[0] != "admin-token" for c in calls)
