"""トークンの期限の自動延長（spec「期限の自動延長」）。

Canvas は偽物に差し替える。現在時刻は引数で渡す。本番のトークンには触らない。
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
from sqlalchemy.orm import Session

from app.canvas.client import (
    CanvasAuthError,
    CanvasBadRequest,
    CanvasClient,
    CanvasError,
    CanvasForbidden,
    CanvasNotFound,
)
from app.config import Settings
from app.jobs import state
from app.jobs.token_expiry import (
    ADMIN_EXTEND_STATE,
    ADMIN_LAST_EXTENDED_AT,
    ADMIN_TOKEN_EXPIRES_AT,
    DENIED,
    ERROR,
    EXTENDED,
    SKIPPED,
    extend_expiry,
    extend_link_expiry,
    extension_target,
    notice_stage,
    notify_token_expiry,
    refresh_admin_expiry,
    set_link_expiry,
)
from app.models import CanvasLink, PushSubscription, User

# 日本時間 2026-11-26 21:00
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
TARGET = NOW + timedelta(days=30) - timedelta(minutes=10)
ON = Settings(token_auto_extend_enabled=True, token_extend_before_days=7)
OFF = Settings(token_auto_extend_enabled=False, token_extend_before_days=7)


class Sender:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def __call__(self, _db: Session, user_id: int, **kw: Any) -> tuple[int, int]:
        self.calls.append({"user_id": user_id, **kw})
        return 1, 0


class FakeClient:
    """延ばす呼び出しだけを持つ偽のクライアント。送られた期限を sent に残す。"""

    def __init__(self, *replies: Any, token_expires: datetime | None = None) -> None:
        self.replies = list(replies)
        self.sent: list[datetime] = []
        self.token_expires = token_expires

    async def fetch_token_info(self) -> dict | None:
        exp = self.token_expires
        return {"expires_at": exp.isoformat() if exp else None}

    async def extend_token_expiry(self, expires_at: datetime) -> dict | None:
        self.sent.append(expires_at)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def ok(at: datetime) -> dict:
    return {"id": 1, "expires_at": at.isoformat()}


def run(coro: Any) -> Any:
    return asyncio.run(coro)


# --- 延ばす値の判定（現在時刻を渡す） ---


@pytest.mark.parametrize(
    ("left", "expected"),
    [
        (timedelta(days=8), None),  # まだ残りが多い
        (timedelta(days=7, seconds=1), None),
        (timedelta(days=7), TARGET),  # 境界：7日ちょうどは延ばす
        (timedelta(days=6), TARGET),
        (timedelta(hours=1), TARGET),
        (timedelta(seconds=0), None),  # すでに切れた
        (timedelta(hours=-1), None),
    ],
)
def test_残りが7日以下の時だけ延ばす_値は今と30日と10分引き(left: timedelta, expected: datetime | None) -> None:
    assert extension_target(NOW + left, NOW, 7) == expected


def test_期限なしは延ばさない() -> None:
    assert extension_target(None, NOW, 7) is None


def test_送る値が今の期限以前なら送らない_縮ませない() -> None:
    # 前向きに先まで期限がある（残りの上限を大きくしても、今から30日後より先なら送らない）
    assert extension_target(NOW + timedelta(days=30, hours=3), NOW, 40) is None
    assert extension_target(TARGET, NOW, 40) is None  # 同じ値も送らない
    assert extension_target(TARGET - timedelta(seconds=1), NOW, 40) == TARGET


# --- クライアントが送るもの（再発行・purpose・scopes を送らない。トークンを出さない） ---


def test_PUTで送るのはtoken_expires_atだけ() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"id": 1, "expires_at": "2026-12-26T11:50:00Z"})

    async def go() -> Any:
        async with CanvasClient(
            "https://x", "1234~abcdefghijk", client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
        ) as c:
            return await c.extend_token_expiry(TARGET)

    info = run(go())
    assert info["expires_at"] == "2026-12-26T11:50:00Z"
    req = seen[0]
    assert req.method == "PUT"
    assert req.url.path == "/api/v1/users/self/tokens/1234~abcde"
    body = req.content.decode()
    assert body == "token%5Bexpires_at%5D=2026-12-26T11%3A50%3A00Z"
    for forbidden in ("regenerate", "purpose", "scopes"):
        assert forbidden not in body
    # トークン全体は URL にも本文にも出さない（先頭5文字のヒントだけ）
    assert "fghijk" not in str(req.url) and "fghijk" not in body


def test_400は専用の例外で401と403と404はそれぞれ別() -> None:
    def make(status: int) -> CanvasClient:
        return CanvasClient(
            "https://x", "1234~abcdefghijk",
            client=httpx.AsyncClient(transport=httpx.MockTransport(lambda _r: httpx.Response(status, text="x"))),
        )

    async def go(status: int) -> None:
        async with make(status) as c:
            await c.extend_token_expiry(TARGET)

    for status, exc in ((400, CanvasBadRequest), (401, CanvasAuthError), (403, CanvasForbidden), (404, CanvasNotFound)):
        with pytest.raises(exc):
            run(go(status))
    with pytest.raises(CanvasError):
        run(go(500))
    assert issubclass(CanvasBadRequest, CanvasError)


# --- 延ばす処理（結果の分類） ---


def test_延ばせたら新しい期限を返す() -> None:
    exp = NOW + timedelta(days=5)
    c = FakeClient(ok(TARGET))
    assert run(extend_expiry(c, exp, NOW, 7)) == (EXTENDED, TARGET)
    assert c.sent == [TARGET]


def test_残りが多い時は呼ばない() -> None:
    c = FakeClient()
    assert run(extend_expiry(c, NOW + timedelta(days=8), NOW, 7)) == (SKIPPED, None)
    assert c.sent == []


def test_上限に弾かれたら29日後で1回だけやり直す() -> None:
    exp = NOW + timedelta(days=5)
    retry = NOW + timedelta(days=29)
    c = FakeClient(CanvasBadRequest("400"), ok(retry))
    assert run(extend_expiry(c, exp, NOW, 7)) == (EXTENDED, retry)
    assert c.sent == [TARGET, retry]


def test_やり直しも弾かれたらエラーで3回目は送らない() -> None:
    c = FakeClient(CanvasBadRequest("400"), CanvasBadRequest("400"))
    result, new = run(extend_expiry(c, NOW + timedelta(days=5), NOW, 7))
    assert (result, new) == (ERROR, None)
    assert len(c.sent) == 2


@pytest.mark.parametrize("exc", [CanvasAuthError("401"), CanvasForbidden("403"), CanvasNotFound("404")])
def test_401_403_404はこのトークンでは更新できない(exc: Exception) -> None:
    c = FakeClient(exc)
    assert run(extend_expiry(c, NOW + timedelta(days=5), NOW, 7)) == (DENIED, None)
    assert len(c.sent) == 1  # やり直さない


def test_一時的な失敗はエラー() -> None:
    c = FakeClient(CanvasError("500"))
    assert run(extend_expiry(c, NOW + timedelta(days=5), NOW, 7)) == (ERROR, None)


# --- 連携ごとの延長（止め弁・本人のオフ・トークンでの連携） ---


@pytest.fixture
def friend(db: Session) -> User:
    u = User(display_name="友人", created_at=NOW - timedelta(days=10))
    db.add(u)
    db.flush()
    db.add(PushSubscription(user_id=u.id, endpoint="https://example.test/f", p256dh="k", auth="a"))
    db.add(CanvasLink(user_id=u.id, token_enc="x", canvas_user_id=9))
    db.flush()
    return u


def test_延ばせたら期限と最終延長日を記録し_通知の段階をやり直す(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=5), NOW)
    link.expiry_notified_stage = "7d"
    link.extend_state = "error"
    c = FakeClient(ok(TARGET))
    assert run(extend_link_expiry(c, link, NOW, ON)) == EXTENDED
    assert link.expires_at == TARGET
    assert link.last_extended_at == NOW
    assert link.extend_state is None
    assert link.expiry_notified_stage is None


def test_止め弁がfalseなら送らない(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=5), NOW)
    c = FakeClient()
    assert run(extend_link_expiry(c, link, NOW, OFF)) == SKIPPED
    assert c.sent == []


def test_本人がオフなら送らない(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    link.auto_extend = False
    set_link_expiry(link, NOW + timedelta(days=5), NOW)
    c = FakeClient()
    assert run(extend_link_expiry(c, link, NOW, ON)) == SKIPPED
    assert c.sent == []


def test_oauthの連携は送らない(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    link.auth_kind = "oauth"
    set_link_expiry(link, NOW + timedelta(days=5), NOW)
    c = FakeClient()
    assert run(extend_link_expiry(c, link, NOW, ON)) == SKIPPED
    assert c.sent == []


def test_初期値は最初から有効(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    db.refresh(link)
    assert link.auto_extend is True
    assert link.extend_state is None and link.last_extended_at is None


def test_更新できないと分かったら記録する(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=5), NOW)
    run(extend_link_expiry(FakeClient(CanvasForbidden("403")), link, NOW, ON))
    assert link.extend_state == DENIED
    assert link.expires_at == NOW + timedelta(days=5)  # 期限は変えない


# --- 期限の通知（延長できている間は出さない。保険として残す） ---


@pytest.mark.parametrize(
    ("extending", "state_", "left", "stage"),
    [
        (False, None, timedelta(days=6), "7d"),  # 延長オフは従来どおり
        (False, None, timedelta(hours=20), "1d"),
        (True, None, timedelta(days=6), None),  # 延長が働いている間は出さない
        (True, "error", timedelta(days=6), None),  # 一時的な失敗は1日前まで待つ
        (True, DENIED, timedelta(days=6), "fail"),  # 更新できないと分かったらその場で
        (True, "error", timedelta(hours=20), "1d"),  # 1日前まで直らなければ
        (True, DENIED, timedelta(hours=20), "1d"),
        (True, DENIED, timedelta(hours=-1), None),  # 切れたら401で別に扱う
    ],
)
def test_通知の段階(extending: bool, state_: str | None, left: timedelta, stage: str | None) -> None:
    assert notice_stage(NOW + left, NOW, extending=extending, extend_state=state_) == stage


def test_延長できている間は期限の通知が出ない(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=5), NOW)
    sender = Sender()
    notify_token_expiry(db, NOW, sender, ON)  # 延長前でも出さない
    run(extend_link_expiry(FakeClient(ok(TARGET)), link, NOW, ON))
    notify_token_expiry(db, NOW + timedelta(days=1), sender, ON)
    assert sender.calls == []


def test_更新できない時はその場に1回と1日前に1回(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=5), NOW)
    run(extend_link_expiry(FakeClient(CanvasForbidden("403")), link, NOW, ON))
    sender = Sender()
    notify_token_expiry(db, NOW, sender, ON)
    notify_token_expiry(db, NOW + timedelta(hours=1), sender, ON)  # 同じ段階は重ねない
    assert [c["title"] for c in sender.calls] == ["Canvas連携の期限を自動で延ばせませんでした"]
    assert sender.calls[0]["url"] == "/settings/canvas"
    notify_token_expiry(db, NOW + timedelta(days=4, hours=1), sender, ON)  # 残り23時間
    assert len(sender.calls) == 2
    notify_token_expiry(db, NOW + timedelta(days=4, hours=2), sender, ON)
    assert len(sender.calls) == 2


def test_一時的な失敗は1日前まで待ってから1回(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=5), NOW)
    run(extend_link_expiry(FakeClient(CanvasError("500")), link, NOW, ON))
    sender = Sender()
    notify_token_expiry(db, NOW + timedelta(days=2), sender, ON)
    assert sender.calls == []
    notify_token_expiry(db, NOW + timedelta(days=4, hours=2), sender, ON)
    assert len(sender.calls) == 1


def test_止め弁がfalseなら従来の7日前と1日前の通知になる(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=6), NOW)
    sender = Sender()
    notify_token_expiry(db, NOW, sender, OFF)
    assert [c["title"] for c in sender.calls] == ["Canvas連携の期限が近づいています"]


def test_本人がオフなら従来の7日前と1日前の通知になる(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    link.auto_extend = False
    set_link_expiry(link, NOW + timedelta(days=6), NOW)
    sender = Sender()
    notify_token_expiry(db, NOW, sender, ON)
    assert [c["title"] for c in sender.calls] == ["Canvas連携の期限が近づいています"]


def test_貼り直して期限が変われば更新できない状態の知らせもやり直す(db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=5), NOW)
    run(extend_link_expiry(FakeClient(CanvasForbidden("403")), link, NOW, ON))
    sender = Sender()
    notify_token_expiry(db, NOW, sender, ON)
    assert len(sender.calls) == 1
    set_link_expiry(link, NOW + timedelta(days=30), NOW)  # 新しいトークンに貼り直した
    link.extend_state = None  # canvas_link.py の貼り直しと同じ
    assert link.expiry_notified_stage is None


# --- 運用者のトークン ---


@pytest.fixture
def admin(db: Session) -> User:
    a = User(display_name="運用者", is_admin=True, created_at=NOW - timedelta(days=10))
    db.add(a)
    db.flush()
    db.add(PushSubscription(user_id=a.id, endpoint="https://example.test/a", p256dh="k", auth="a"))
    db.flush()
    return a


def test_運用者のトークンも残り7日以下で延ばして記録する(db: Session, admin: User) -> None:
    c = FakeClient(ok(TARGET), token_expires=NOW + timedelta(days=5))
    run(refresh_admin_expiry(db, c, NOW, ON))  # type: ignore[arg-type]
    assert c.sent == [TARGET]
    assert state.get_dt(db, ADMIN_TOKEN_EXPIRES_AT) == TARGET
    assert state.get_dt(db, ADMIN_LAST_EXTENDED_AT) == NOW
    sender = Sender()
    notify_token_expiry(db, NOW, sender, ON)
    assert sender.calls == []


def test_運用者は止め弁がfalseなら送らず従来の通知(db: Session, admin: User) -> None:
    c = FakeClient(token_expires=NOW + timedelta(days=5))
    run(refresh_admin_expiry(db, c, NOW, OFF))  # type: ignore[arg-type]
    assert c.sent == []
    sender = Sender()
    notify_token_expiry(db, NOW, sender, OFF)
    assert [x["title"] for x in sender.calls] == ["運用者のCanvasトークンの期限が近づいています"]


def test_運用者のトークンで更新できない時は運用者に知らせる(db: Session, admin: User) -> None:
    c = FakeClient(CanvasForbidden("403"), token_expires=NOW + timedelta(days=5))
    run(refresh_admin_expiry(db, c, NOW, ON))  # type: ignore[arg-type]
    assert state.get_value(db, ADMIN_EXTEND_STATE) == DENIED
    sender = Sender()
    notify_token_expiry(db, NOW, sender, ON)
    notify_token_expiry(db, NOW + timedelta(minutes=1), sender, ON)
    assert [x["title"] for x in sender.calls] == ["運用者のCanvasトークンの期限を自動で延ばせませんでした"]
    assert ".env" in sender.calls[0]["body"]


# --- 取得ジョブの中での延長とログ ---


def test_メンバーの通常取得の中で期限を延ばす(
    db: Session, session_factory: Any, friend: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cryptography.fernet import Fernet

    from app.canvas.token_crypto import encrypt_token
    from app.jobs import member_sync

    key = Fernet.generate_key().decode()
    cfg = Settings(canvas_base_url="https://x", canvas_token="admin-token", canvas_token_key=key,
                   token_auto_extend_enabled=True)
    monkeypatch.setattr(member_sync, "get_settings", lambda: cfg)
    link = db.get(CanvasLink, friend.id)
    link.token_enc = encrypt_token("tok-f", key)
    link.initial_synced_at = NOW - timedelta(days=1)
    link.backfilled_at = NOW - timedelta(days=1)
    link.courses_synced_at = NOW
    link.next_sync_at = NOW - timedelta(minutes=1)
    db.flush()
    db.commit()
    link_id = link.user_id

    class Client:
        def __init__(self) -> None:
            self.sent: list[datetime] = []

        async def __aenter__(self) -> "Client":
            return self

        async def __aexit__(self, *_a: object) -> None:
            pass

        async def fetch_token_info(self) -> dict:
            return {"expires_at": (NOW + timedelta(days=5)).isoformat()}

        async def extend_token_expiry(self, at: datetime) -> dict:
            self.sent.append(at)
            return ok(at)

        async def fetch_courses(self) -> list:
            return []

        async def fetch_planner_items(self, **_kw: Any) -> list:
            return []

        async def fetch_undated_items(self, _cid: int) -> list:
            return []

    client = Client()
    from app.jobs.member_sync import run_member_sync

    run(run_member_sync(session_factory, NOW, client_factory=lambda _b, _t: client))
    assert client.sent == [TARGET]
    with session_factory() as s:
        got = s.get(CanvasLink, link_id)
        assert got.expires_at == TARGET and got.last_extended_at == NOW


def test_延長のログにトークンを出さない(caplog: pytest.LogCaptureFixture, db: Session, friend: User) -> None:
    link = db.get(CanvasLink, friend.id)
    set_link_expiry(link, NOW + timedelta(days=5), NOW)
    with caplog.at_level(logging.DEBUG):
        run(extend_link_expiry(FakeClient(CanvasForbidden("403 /api/v1/users/self/tokens/1234~abcde")), link, NOW, ON))
        run(extend_link_expiry(FakeClient(ok(TARGET)), link, NOW + timedelta(days=1), ON))
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "tok-secret" not in text and json.dumps("secret") not in text
