"""通知の判定（spec「通知仕様」）。

現在時刻はすべて引数で渡してテストする。spec の指定どおり、
「停止から復帰した直後」「締切が深夜」「締切が変更された」の3ケースを必ず確認する。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from app.jobs.notify import (
    JST,
    compose_message,
    in_quiet_hours,
    must_send_during_quiet,
    notify_admins,
    notify_once,
    quiet_end_at,
)
from app.jobs import state
from app.models import (
    Assignment,
    Course,
    IosDevice,
    Notification,
    PushSubscription,
    User,
    UserAssignmentState,
    UserCourse,
)


def jst(y: int, m: int, d: int, h: int = 0, minute: int = 0) -> datetime:
    """日本時間で書いて UTC に直す（テストを読みやすくするため）。"""
    return datetime(y, m, d, h, minute, tzinfo=JST).astimezone(timezone.utc)


# 送信を実際には行わず、呼ばれた内容を記録する
class FakeSender:
    def __init__(self, sent_per_user: int = 1) -> None:
        self.calls: list[dict] = []
        self.sent_per_user = sent_per_user

    def __call__(
        self, _db: Session, user_id: int, title: str, body: str, url: str
    ) -> tuple[int, int]:
        self.calls.append({"user_id": user_id, "title": title, "body": body, "url": url})
        return self.sent_per_user, 0


@pytest.fixture
def world(db: Session):
    """コース1つ、登録者1人（コースを選択済み・通知先あり）。"""
    created = jst(2026, 9, 1, 12)
    course = Course(id=1, name="測量学(3Q)", first_synced_at=created, is_active=True)
    user = User(
        display_name="そういち",
        created_at=created,
        quiet_start=0,
        quiet_end=7,
    )
    db.add_all([course, user])
    db.flush()
    db.add(UserCourse(user_id=user.id, course_id=course.id))
    db.add(
        PushSubscription(
            user_id=user.id, endpoint="https://example.test/ep1", p256dh="k", auth="a"
        )
    )
    db.flush()
    return {"db": db, "user": user, "course": course, "created": created}


def add_assignment(
    db: Session,
    assignment_id: str = "assignment:1",
    *,
    title: str = "課題No.1",
    due_at: datetime | None = None,
    first_seen_at: datetime | None = None,
    unlock_at: datetime | None = None,
    course_id: int = 1,
) -> Assignment:
    row = Assignment(
        id=assignment_id,
        course_id=course_id,
        type="assignment",
        title=title,
        due_at=due_at,
        unlock_at=unlock_at,
        # 既定は登録より前に見つかった課題（新着通知の対象外）にして、
        # リマインドのテストが新着と混ざらないようにする
        first_seen_at=first_seen_at or jst(2026, 8, 1, 0),
    )
    db.add(row)
    db.flush()
    return row


# --- 深夜の判定 ---


@pytest.mark.parametrize(
    ("hour", "expected"),
    [(23, False), (0, True), (3, True), (6, True), (7, False), (12, False)],
)
def test_深夜の時間帯かどうか(hour: int, expected: bool) -> None:
    assert in_quiet_hours(jst(2026, 9, 28, hour), 0, 7) is expected


def test_深夜が日をまたぐ設定() -> None:
    # 22時〜6時
    assert in_quiet_hours(jst(2026, 9, 28, 23), 22, 6) is True
    assert in_quiet_hours(jst(2026, 9, 28, 2), 22, 6) is True
    assert in_quiet_hours(jst(2026, 9, 28, 7), 22, 6) is False


def test_開始と終了が同じなら深夜なし() -> None:
    assert in_quiet_hours(jst(2026, 9, 28, 3), 0, 0) is False


def test_深夜が明ける時刻() -> None:
    assert quiet_end_at(jst(2026, 9, 28, 2), 7) == jst(2026, 9, 28, 7)
    # 7時ちょうどを過ぎていれば翌日の7時
    assert quiet_end_at(jst(2026, 9, 28, 8), 7) == jst(2026, 9, 29, 7)


def test_深夜が明ける前に締切なら保留しない() -> None:
    now = jst(2026, 9, 28, 1)
    assert must_send_during_quiet(now, jst(2026, 9, 28, 3), 7) is True  # 3時締切
    assert must_send_during_quiet(now, jst(2026, 9, 28, 12), 7) is False  # 12時締切
    assert must_send_during_quiet(now, None, 7) is False


# --- ルール1：段階の選択 ---


def test_一番締切に近い段階だけ送る(world) -> None:
    db = world["db"]
    due = jst(2026, 9, 29, 12)
    add_assignment(db, due_at=due)

    # 締切の30分前 → 24h・3h・1h すべて送信時刻を過ぎている
    sender = FakeSender()
    result = notify_once(db, due - timedelta(minutes=30), sender)

    assert result.sent_count == 1
    assert sender.calls[0]["title"] == "あと30分で締切"

    rows = {n.kind: n.status for n in db.query(Notification).all()}
    assert rows == {"1h": "sent", "3h": "skipped", "24h": "skipped"}


def test_同じ段階は二度送らない(world) -> None:
    db = world["db"]
    due = jst(2026, 9, 29, 12)
    add_assignment(db, due_at=due)

    sender = FakeSender()
    notify_once(db, due - timedelta(hours=23), sender)  # 24h の段階
    assert len(sender.calls) == 1

    notify_once(db, due - timedelta(hours=22), sender)  # まだ 3h には達していない
    assert len(sender.calls) == 1


def test_段階ごとに1回ずつ送る(world) -> None:
    db = world["db"]
    due = jst(2026, 9, 29, 12)
    add_assignment(db, due_at=due)

    sender = FakeSender()
    notify_once(db, due - timedelta(hours=23), sender)
    notify_once(db, due - timedelta(hours=2, minutes=30), sender)
    notify_once(db, due - timedelta(minutes=30), sender)

    assert [c["title"] for c in sender.calls] == [
        # 送るのが段階の時刻より遅れた分は、実際の残り時間
        "あと23時間で締切",
        "あと2時間30分で締切",
        "あと30分で締切",
    ]


# --- ルール3：締切後は送らない ---


def test_締切を過ぎたら送らず送信済みにする(world) -> None:
    db = world["db"]
    due = jst(2026, 9, 29, 12)
    add_assignment(db, due_at=due)

    sender = FakeSender()
    result = notify_once(db, due + timedelta(minutes=1), sender)

    assert sender.calls == []
    assert result.sent_count == 0
    assert {n.status for n in db.query(Notification).all()} == {"skipped"}


# --- spec 指定ケース1：停止から復帰した直後 ---


def test_停止から復帰した直後でも1人1通にまとまる(world) -> None:
    """3日止まっていて、5件の課題が一気に判定対象になっても通知は1つ。"""
    db = world["db"]
    now = jst(2026, 9, 28, 12)
    for i in range(5):
        add_assignment(
            db,
            f"assignment:{i}",
            title=f"課題{i}",
            due_at=now + timedelta(hours=2 + i),
        )

    sender = FakeSender()
    result = notify_once(db, now, sender)

    assert result.sent_count == 1
    assert len(sender.calls) == 1
    assert sender.calls[0]["title"] == "締切が近い課題が5件あります"
    assert sender.calls[0]["url"] == "/"
    # 本文には締切が近い順に3件まで出す
    assert "・課題0" in sender.calls[0]["body"]
    assert "ほか2件" in sender.calls[0]["body"]
    # 5件すべて記録され、二度目は送られない
    assert db.query(Notification).filter_by(status="sent").count() == 5
    notify_once(db, now + timedelta(minutes=1), sender)
    assert len(sender.calls) == 1


# --- spec 指定ケース2：締切が深夜 ---


def test_深夜は保留し明けたらまとめて送る(world) -> None:
    db = world["db"]
    # 24h前が深夜2時に当たる課題（締切は翌日の深夜2時）
    due = jst(2026, 9, 30, 2)
    add_assignment(db, due_at=due, title="深夜締切の課題")

    sender = FakeSender()
    # 9/29 2:00 = 24h前ちょうど。深夜なので保留される
    result = notify_once(db, jst(2026, 9, 29, 2), sender)
    assert sender.calls == []
    assert result.held == 1
    assert db.query(Notification).filter_by(status="held").count() == 1

    # 7時に明けたらまとめて送る
    result = notify_once(db, jst(2026, 9, 29, 7), sender)
    assert len(sender.calls) == 1
    assert result.sent_count == 1
    assert db.query(Notification).filter_by(status="held").count() == 0


def test_深夜でも締切に間に合わない通知は送る(world) -> None:
    """spec の例：深夜1時締切の課題の24h前通知は保留し、1h前通知は送る。"""
    db = world["db"]
    due = jst(2026, 9, 30, 1)  # 深夜1時締切
    add_assignment(db, due_at=due, title="深夜1時締切")

    sender = FakeSender()
    # 24h前（9/29 1:00）は深夜。明ける7時より後に締切が来るので保留する
    notify_once(db, jst(2026, 9, 29, 1), sender)
    assert sender.calls == []
    assert db.query(Notification).filter_by(kind="24h", status="held").count() == 1

    # 1h前（9/30 0:00）も深夜だが、締切が明ける前なのでそのまま送る
    notify_once(db, jst(2026, 9, 30, 0), sender)
    assert len(sender.calls) == 1
    assert sender.calls[0]["title"] == "あと1時間で締切"


def test_保留中に締切を過ぎたら送らない(world) -> None:
    db = world["db"]
    due = jst(2026, 9, 29, 5)  # 深夜5時締切
    add_assignment(db, due_at=due)

    sender = FakeSender()
    # 24h前（9/28 5:00、深夜）で保留にする
    notify_once(db, jst(2026, 9, 28, 5), sender)
    held = db.query(Notification).filter_by(status="held").all()
    assert len(held) == 1

    # 深夜が明けた時にはもう締切を過ぎている
    notify_once(db, jst(2026, 9, 29, 7), sender)
    assert sender.calls == []
    assert db.query(Notification).filter_by(status="held").count() == 0
    assert db.query(Notification).filter_by(status="skipped").count() >= 1


# --- spec 指定ケース3：締切が変更された ---


def test_締切が変更されたら新しい締切で送り直す(world) -> None:
    db = world["db"]
    due = jst(2026, 9, 29, 12)
    assignment = add_assignment(db, due_at=due)

    sender = FakeSender()
    notify_once(db, due - timedelta(hours=23), sender)  # 24h の通知を送った
    assert len(sender.calls) == 1

    # 締切が1週間延びた
    new_due = jst(2026, 10, 6, 12)
    assignment.due_at = new_due
    db.flush()

    # 古い締切の記録は due_at_snapshot が違うので邪魔しない
    notify_once(db, new_due - timedelta(hours=23), sender)
    assert len(sender.calls) == 2
    snapshots = {n.due_at_snapshot for n in db.query(Notification).filter_by(kind="24h")}
    assert snapshots == {due, new_due}


def test_締切が前倒しされても送る(world) -> None:
    db = world["db"]
    due = jst(2026, 10, 10, 12)
    assignment = add_assignment(db, due_at=due)
    sender = FakeSender()

    now = jst(2026, 9, 28, 12)
    notify_once(db, now, sender)  # まだ 24h 前ではないので何も出ない
    assert sender.calls == []

    assignment.due_at = now + timedelta(hours=2)  # 2時間後に前倒し
    db.flush()
    notify_once(db, now, sender)
    assert len(sender.calls) == 1
    assert sender.calls[0]["title"] == "あと2時間で締切"


# --- 対象の絞り込み ---


def test_提出済みとミュートには送らない(world) -> None:
    db, user = world["db"], world["user"]
    now = jst(2026, 9, 28, 12)
    add_assignment(db, "assignment:1", due_at=now + timedelta(hours=2))
    add_assignment(db, "assignment:2", title="ミュート", due_at=now + timedelta(hours=2))
    db.add(
        UserAssignmentState(user_id=user.id, assignment_id="assignment:1", done_at=now)
    )
    db.add(
        UserAssignmentState(user_id=user.id, assignment_id="assignment:2", muted_at=now)
    )
    db.flush()

    sender = FakeSender()
    notify_once(db, now, sender)
    assert sender.calls == []


def test_選んでいないコースには送らない(db: Session) -> None:
    created = jst(2026, 9, 1, 12)
    db.add(Course(id=2, name="選んでいないコース", first_synced_at=created))
    user = User(display_name="はなこ", created_at=created)
    db.add(user)
    db.flush()
    db.add(PushSubscription(user_id=user.id, endpoint="e", p256dh="k", auth="a"))
    now = jst(2026, 9, 28, 12)
    add_assignment(db, due_at=now + timedelta(hours=2), course_id=2)

    sender = FakeSender()
    notify_once(db, now, sender)
    assert sender.calls == []


def test_削除された課題には送らない(world) -> None:
    db = world["db"]
    now = jst(2026, 9, 28, 12)
    a = add_assignment(db, due_at=now + timedelta(hours=2))
    a.deleted_at = now
    db.flush()

    sender = FakeSender()
    notify_once(db, now, sender)
    assert sender.calls == []


def test_通知を切っている段階は送らない(world) -> None:
    db, user = world["db"], world["user"]
    user.notify_1h = False
    user.notify_3h = False
    db.flush()
    due = jst(2026, 9, 29, 12)
    add_assignment(db, due_at=due)

    sender = FakeSender()
    notify_once(db, due - timedelta(minutes=30), sender)
    # 24h だけが残るので、それが送られる（題名は実際の残り時間）
    assert sender.calls[0]["title"] == "あと30分で締切"


@pytest.mark.parametrize(("seen_after_report", "sent"), [(False, 0), (True, 1)])
def test_端末の通知だけの端末には締切を重ねて送らない(world, seen_after_report: bool, sent: int, monkeypatch) -> None:
    from app.models import UserSession
    monkeypatch.setattr("app.apns_push.is_configured", lambda: True)
    db, user = world["db"], world["user"]
    now = jst(2026, 9, 28, 12)
    reported = now - timedelta(hours=1)
    add_assignment(
        db,
        due_at=now + timedelta(hours=2),
        # 端末の最後の報告より後に見つかった課題は、端末が知らないのでサーバーから送る
        first_seen_at=now if seen_after_report else jst(2026, 8, 1),
    )
    user.notify_new = False
    session = UserSession(user_id=user.id, token_hash="test")
    db.add(session)
    db.flush()
    db.add(
        IosDevice(
            user_id=user.id,
            notif_mode="local_only",
            session_id=session.id,
            apns_token="a" * 64,
            mute_web_push=True,
            local_horizon_at=now + timedelta(days=3),
            local_state_hash="reported",
            last_seen_at=reported,
        )
    )
    db.flush()

    sender = FakeSender()
    result = notify_once(db, now, sender)

    assert len(sender.calls) == sent
    assert result.skipped == 1 - sent


def test_締切なしの課題はリマインドしない(world) -> None:
    db = world["db"]
    now = jst(2026, 9, 28, 12)
    add_assignment(db, due_at=None, first_seen_at=jst(2026, 9, 1, 0))

    sender = FakeSender()
    notify_once(db, now, sender)
    assert sender.calls == []


# --- 新着とロック解除 ---


def test_新しい課題の通知(world) -> None:
    db = world["db"]
    now = jst(2026, 9, 28, 12)
    # 登録より後に見つかった課題
    add_assignment(db, due_at=jst(2026, 10, 20, 12), first_seen_at=jst(2026, 9, 28, 11))

    sender = FakeSender()
    notify_once(db, now, sender)
    assert sender.calls[0]["title"] == "新しい課題"
    assert sender.calls[0]["url"] == "/a/assignment:1"

    # 二度目は送らない
    notify_once(db, now + timedelta(minutes=1), sender)
    assert len(sender.calls) == 1


def test_コースの初回取得分は新着にしない(world) -> None:
    """spec ルール5：first_seen_at が courses.first_synced_at と同じものは出さない。"""
    db, course = world["db"], world["course"]
    add_assignment(db, due_at=jst(2026, 10, 20, 12), first_seen_at=course.first_synced_at)

    sender = FakeSender()
    notify_once(db, jst(2026, 9, 28, 12), sender)
    assert sender.calls == []


def test_登録前からあった課題は新着にしない(world) -> None:
    db, created = world["db"], world["created"]
    add_assignment(
        db, due_at=jst(2026, 10, 20, 12), first_seen_at=created - timedelta(days=1)
    )

    sender = FakeSender()
    notify_once(db, jst(2026, 9, 28, 12), sender)
    assert sender.calls == []


def test_新着通知を切っていれば送らない(world) -> None:
    db, user = world["db"], world["user"]
    user.notify_new = False
    db.flush()
    add_assignment(db, due_at=jst(2026, 10, 20, 12), first_seen_at=jst(2026, 9, 28, 11))

    sender = FakeSender()
    notify_once(db, jst(2026, 9, 28, 12), sender)
    assert sender.calls == []


def test_ロック解除の通知(world) -> None:
    db = world["db"]
    now = jst(2026, 9, 28, 12)
    add_assignment(
        db,
        due_at=jst(2026, 10, 20, 12),
        first_seen_at=jst(2026, 8, 1, 0),  # 新着ではない
        unlock_at=now - timedelta(minutes=5),
    )

    sender = FakeSender()
    notify_once(db, now, sender)
    assert sender.calls[0]["title"] == "課題が公開されました"


def test_公開前のロック解除は送らない(world) -> None:
    db = world["db"]
    now = jst(2026, 9, 28, 12)
    add_assignment(
        db,
        due_at=jst(2026, 10, 20, 12),
        first_seen_at=jst(2026, 8, 1, 0),
        unlock_at=now + timedelta(hours=1),
    )

    sender = FakeSender()
    notify_once(db, now, sender)
    assert sender.calls == []


def test_見つけた時にもう公開されていた課題にはロック解除を送らない(world) -> None:
    """新しいコースの初回取得や連携直後の取得で、古い課題の「公開されました」が飛ばない。"""
    db = world["db"]
    now = jst(2026, 9, 28, 12)
    add_assignment(
        db,
        due_at=jst(2026, 10, 20, 12),
        first_seen_at=now - timedelta(minutes=1),
        unlock_at=now - timedelta(days=3),  # 見つける前から公開されていた
    )
    # 新着も出さない印（連携直後の初回取得）
    db.get(Assignment, "assignment:1").no_new_notice = True
    db.flush()

    sender = FakeSender()
    notify_once(db, now, sender)
    assert sender.calls == []


def test_連携直後の初回取得で見つかった課題は新着にしない(world) -> None:
    db = world["db"]
    now = jst(2026, 9, 28, 12)
    row = add_assignment(db, due_at=jst(2026, 10, 20, 12), first_seen_at=now - timedelta(minutes=1))
    row.no_new_notice = True
    db.flush()
    sender = FakeSender()
    notify_once(db, now, sender)
    assert sender.calls == []


def test_新着とリマインドも1つにまとまる(world) -> None:
    db = world["db"]
    now = jst(2026, 9, 28, 12)
    add_assignment(db, "assignment:1", title="締切が近い", due_at=now + timedelta(hours=2))
    add_assignment(
        db,
        "assignment:2",
        title="新しい課題",
        due_at=jst(2026, 10, 20, 12),
        first_seen_at=now - timedelta(minutes=1),
    )

    sender = FakeSender()
    result = notify_once(db, now, sender)
    assert result.sent_count == 1
    assert sender.calls[0]["title"] == "締切が近い課題が1件、新しい課題が1件あります"


# --- 送信できなかった場合 ---


def test_送信できなければ送信済みにせず次の判定で送り直す(world) -> None:
    """全端末への送信に失敗した時は記録せず、次の判定で送れるようにする。"""
    db = world["db"]
    due = jst(2026, 9, 29, 12)
    add_assignment(db, due_at=due)
    now = due - timedelta(hours=23)

    failing = FakeSender(sent_per_user=0)
    result = notify_once(db, now, failing)
    assert result.sent_count == 0 and result.failed == 1
    assert db.query(Notification).all() == []

    # 次の判定（1分後）で送れた
    sender = FakeSender()
    result = notify_once(db, now + timedelta(minutes=1), sender)
    assert result.sent_count == 1 and len(sender.calls) == 1
    assert {(n.kind, n.status) for n in db.query(Notification).all()} == {("24h", "sent")}


def test_通知の送り先がない人は判定しない_許可した後に届く(db: Session) -> None:
    """登録した直後、「通知を許可する」の前に判定が走ってもリマインドを使い切らない。

    2026-09-29 の本番で、登録から2秒後の判定で24時間前のリマインドが
    送れないまま送信済み扱いになり、届かなかった。
    """
    created = jst(2026, 9, 29, 9, 40)
    db.add(Course(id=1, name="測量学(3Q)", first_synced_at=jst(2026, 9, 1)))
    user = User(display_name="友人", created_at=created)
    db.add(user)
    db.flush()
    db.add(UserCourse(user_id=user.id, course_id=1))
    due = jst(2026, 9, 29, 23, 59)
    add_assignment(db, due_at=due)

    sender = FakeSender()
    notify_once(db, created + timedelta(seconds=2), sender)
    assert sender.calls == []
    assert db.query(Notification).all() == []

    # 通知を許可した（送り先ができた）後の判定で、24時間前のリマインドが届く
    db.add(PushSubscription(user_id=user.id, endpoint="https://example.test/f", p256dh="k", auth="a"))
    db.flush()
    notify_once(db, created + timedelta(minutes=2), sender)
    assert len(sender.calls) == 1
    assert {(n.kind, n.status) for n in db.query(Notification).all()} == {("24h", "sent")}


# --- 文面 ---


def test_1件の文面に締切が入る() -> None:
    from app.jobs.notify import Candidate

    due = jst(2026, 9, 29, 23, 59)
    title, body, url = compose_message(
        [Candidate(1, "assignment:1", "3h", due, "課題No.1", "測量学", due)],
        jst(2026, 9, 29, 20),
    )
    assert title == "あと3時間で締切"
    assert "課題No.1" in body and "測量学" in body and "9/29 23:59" in body
    assert url == "/a/assignment:1"


def test_公開直後で締切が近い課題は1件にまとめて1回だけ書く() -> None:
    """新着と24時間前が同時に出ても、同じ課題が2行・2件にならない（第8回授業内演習で実際に起きた）。"""
    from app.jobs.notify import Candidate

    due = jst(2026, 10, 20, 23, 59)
    now = jst(2026, 10, 20, 11, 11)
    title, body, url = compose_message(
        [
            Candidate(1, "assignment:8", "new", None, "第０８回授業内演習", "構造力学", due),
            Candidate(1, "assignment:8", "24h", due, "第０８回授業内演習", "構造力学", due),
        ],
        now,
    )
    assert title == "新しい課題（あと12時間48分で締切）"
    assert body.count("第０８回授業内演習") == 1 and "10/20 23:59" in body
    assert url == "/a/assignment:8"


def test_締切を過ぎて見つかった課題は本文の後ろに置く() -> None:
    from app.jobs.notify import Candidate

    now = jst(2026, 10, 20, 11, 11)
    past, soon = jst(2026, 10, 1, 23, 59), jst(2026, 10, 21, 9, 0)
    _, body, _ = compose_message(
        [
            Candidate(1, "assignment:1", "new", None, "過ぎた課題", "測量学", past),
            Candidate(1, "assignment:2", "24h", soon, "これからの課題", "測量学", soon),
        ],
        now,
    )
    assert body.index("これからの課題") < body.index("過ぎた課題")


def test_複数の課題でも同じ課題は1件として数える() -> None:
    from app.jobs.notify import Candidate

    due = jst(2026, 10, 20, 23, 59)
    now = jst(2026, 10, 20, 11, 11)
    other = jst(2026, 10, 25, 23, 59)
    title, body, _ = compose_message(
        [
            Candidate(1, "assignment:8", "new", None, "第０８回授業内演習", "構造力学", due),
            Candidate(1, "assignment:8", "24h", due, "第０８回授業内演習", "構造力学", due),
            Candidate(1, "assignment:9", "new", None, "課題Ｎｏ．９", "構造力学", other),
        ],
        now,
    )
    # 課題は2件（8回と課題9）。8回が「締切が近い」と「新しい」で2回数えられない
    assert title == "締切が近い課題が1件、新しい課題が1件あります"
    assert body.count("第０８回授業内演習") == 1 and body.count("課題Ｎｏ．９") == 1


# --- 運用者への警告 ---


def test_失敗が続いたら運用者に警告する(db: Session) -> None:
    admin = User(display_name="運用者", is_admin=True, created_at=jst(2026, 9, 1))
    member = User(display_name="メンバー", created_at=jst(2026, 9, 1))
    db.add_all([admin, member])
    db.flush()

    now = jst(2026, 9, 28, 12)
    for _ in range(state.FAIL_WARN_THRESHOLD):
        state.record_failure(db, now, 60, "500")

    calls: list[int] = []

    def sender(_db, user_id, **_kw):  # noqa: ANN001, ANN202
        calls.append(user_id)
        return 1, 0

    assert notify_admins(db, now, sender) == 1
    assert calls == [admin.id]

    # 1時間以内は繰り返さない
    assert notify_admins(db, now + timedelta(minutes=30), sender) == 0
    assert notify_admins(db, now + timedelta(hours=2), sender) == 1


def test_トークンが無効になったら警告する(db: Session) -> None:
    admin = User(display_name="運用者", is_admin=True, created_at=jst(2026, 9, 1))
    db.add(admin)
    db.flush()
    state.mark_token_invalid(db, True)

    calls: list[dict] = []

    def sender(_db, user_id, **kw):  # noqa: ANN001, ANN202
        calls.append(kw)
        return 1, 0

    assert notify_admins(db, jst(2026, 9, 28, 12), sender) == 1
    assert "トークンが無効" in calls[0]["body"]


def test_正常なら警告しない(db: Session) -> None:
    db.add(User(display_name="運用者", is_admin=True, created_at=jst(2026, 9, 1)))
    db.flush()
    assert notify_admins(db, jst(2026, 9, 28, 12), lambda *a, **k: (1, 0)) == 0


# --- 保留中に提出済み・ミュートにした課題（2026-10-01 本番で見つけた） ---


def _held_24h_at_midnight(world) -> tuple:
    """深夜0時に「24時間前」を保留した状態を作る（締切は翌日の深夜0時前）。"""
    db = world["db"]
    due = jst(2026, 10, 1, 23, 59)
    a = add_assignment(db, due_at=due)
    midnight = jst(2026, 10, 1, 0, 0)
    sender = FakeSender()
    notify_once(db, midnight, sender)
    assert sender.calls == []
    assert [(n.kind, n.status) for n in db.query(Notification).all()] == [("24h", "held")]
    return db, a, sender


@pytest.mark.parametrize("change", ["done", "muted", "unselected"])
def test_保留中に提出済みやミュートにした課題は朝に送らない(world, change: str) -> None:
    db, a, sender = _held_24h_at_midnight(world)
    user = world["user"]
    if change == "unselected":
        db.query(UserCourse).filter_by(user_id=user.id, course_id=1).delete()
    else:
        db.add(UserAssignmentState(user_id=user.id, assignment_id=a.id,
                                   done_at=jst(2026, 10, 1, 6) if change == "done" else None,
                                   muted_at=jst(2026, 10, 1, 6) if change == "muted" else None))
    db.flush()
    notify_once(db, jst(2026, 10, 1, 7, 0), sender)
    assert sender.calls == []
    assert [n.status for n in db.query(Notification).all()] == ["skipped"]


def test_保留中に何もしていなければ朝に送る(world) -> None:
    db, _a, sender = _held_24h_at_midnight(world)
    notify_once(db, jst(2026, 10, 1, 7, 0), sender)
    assert len(sender.calls) == 1
    assert [n.status for n in db.query(Notification).all()] == ["sent"]


def test_送り先がなくなった人の保留は締切を過ぎたら残さない(world) -> None:
    db, _a, sender = _held_24h_at_midnight(world)
    db.query(PushSubscription).filter_by(user_id=world["user"].id).delete()
    db.flush()
    notify_once(db, jst(2026, 10, 1, 7, 0), sender)
    assert [n.status for n in db.query(Notification).all()] == ["held"]  # 締切前はそのまま
    notify_once(db, jst(2026, 10, 2, 0, 1), sender)
    assert [n.status for n in db.query(Notification).all()] == ["skipped"]
    assert sender.calls == []
