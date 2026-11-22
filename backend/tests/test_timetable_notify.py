"""時間割の変更の通知（jobs/timetable_notify.py）。現在時刻を引数で渡して判定する。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.jobs.timetable_notify import compose, notify_timetable_changes
from app.models import Course, TimetableChange, User, UserCourse

NOON = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)  # 日本時間 12:00（深夜ではない）
NIGHT = datetime(2026, 11, 21, 17, 30, tzinfo=timezone.utc)  # 日本時間 02:30（初期の深夜 0〜7 時）


class Sender:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def __call__(self, _db: Session, user_id: int, **kw: Any) -> tuple[int, int]:
        self.sent.append({"user_id": user_id, **kw})
        return 1, 0


def user(db: Session, name: str, **kw: Any) -> User:
    u = User(display_name=name, **kw)
    db.add(u)
    db.flush()
    return u


def course(db: Session, cid: int, code: str | None, name: str, **kw: Any) -> Course:
    c = Course(id=cid, name=name, course_code=code, **kw)
    db.add(c)
    db.flush()
    return c


def select_course(db: Session, u: User, c: Course) -> None:
    db.add(UserCourse(user_id=u.id, course_id=c.id))
    db.flush()


def change(db: Session, code: str, field: str, old: str | None, new: str | None, at: datetime = NOON, seq: int = 1) -> TimetableChange:
    ch = TimetableChange(year=2026, code=code, seq=seq, nth=0, field=field, old_value=old, new_value=new, detected_at=at)
    db.add(ch)
    db.flush()
    return ch


def test_only_people_who_selected_the_course_are_notified(db: Session) -> None:
    taro, hanako = user(db, "太郎"), user(db, "花子")
    mine = course(db, 1, "nu085-1-2026-1232026", "水理学及び演習Ⅱ(4Q)")
    other = course(db, 2, "nu085-1-2026-1232027", "水理学及び演習Ⅱ(4Q)")  # 別クラス
    select_course(db, taro, mine)
    select_course(db, hanako, other)
    ch = change(db, "1232026", "rooms", "39号館302", "39号館308")
    send = Sender()
    r = notify_timetable_changes(db, NOON, send)
    assert [s["user_id"] for s in send.sent] == [taro.id]  # 同じ名前でもクラス（講義コード）が違う人には送らない
    assert send.sent[0]["title"] == "教室が変わりました"
    assert send.sent[0]["body"] == "水理学及び演習Ⅱ(4Q)の教室：39号館302 → 39号館308"
    assert r.sent_users == 1 and ch.notified_at == NOON


def test_changes_for_one_person_are_merged_into_one_push(db: Session) -> None:
    u = user(db, "太郎")
    a = course(db, 1, "nu085-1-2026-1232026", "水理学")
    b = course(db, 2, "nu085-1-2026-1232024", "土質力学")
    select_course(db, u, a)
    select_course(db, u, b)
    change(db, "1232026", "rooms", "39号館302", "39号館308")
    change(db, "1232024", "slot", "火1", "火2")
    send = Sender()
    notify_timetable_changes(db, NOON, send)
    assert len(send.sent) == 1  # 1 回の判定で 1 人に 1 通
    assert send.sent[0]["title"] == "時間割が変わりました"
    assert "水理学の教室：39号館302 → 39号館308" in send.sent[0]["body"]
    assert "土質力学の曜日・時限：火1 → 火2" in send.sent[0]["body"]


def test_same_change_on_every_seq_is_one_line(db: Session) -> None:
    """連番 1〜4 の全部で教室が変わっても、同じ文は 1 行にまとめる。"""
    u = user(db, "太郎")
    select_course(db, u, course(db, 1, "nu085-1-2026-1232026", "水理学"))
    for seq in (1, 2, 3, 4):
        change(db, "1232026", "rooms", "39号館302", "39号館308", seq=seq)
    send = Sender()
    notify_timetable_changes(db, NOON, send)
    assert send.sent[0]["body"].count("\n") == 0


def test_course_display_name_is_used(db: Session) -> None:
    u = user(db, "太郎")
    select_course(db, u, course(db, 1, "nu085-1-2026-1232026", "水理学及び演習Ⅱ(4Q)", display_name="水理Ⅱ"))
    change(db, "1232026", "rooms", "39号館302", "39号館308")
    send = Sender()
    notify_timetable_changes(db, NOON, send)
    assert send.sent[0]["body"].startswith("水理Ⅱの教室")


def test_quiet_hours_defer_then_send_later(db: Session) -> None:
    sleepy = user(db, "寝ている人")  # 0〜7 時は止める
    awake = user(db, "夜型の人", quiet_start=3, quiet_end=4)
    c = course(db, 1, "nu085-1-2026-1232026", "水理学")
    select_course(db, sleepy, c)
    select_course(db, awake, c)
    ch = change(db, "1232026", "rooms", "39号館302", "39号館308", at=NIGHT)
    send = Sender()
    r = notify_timetable_changes(db, NIGHT, send)
    assert [s["user_id"] for s in send.sent] == [awake.id] and r.deferred_users == 1
    assert ch.notified_at is None  # 寝ている人にまだ送っていないので、残す
    send2 = Sender()
    notify_timetable_changes(db, NIGHT + timedelta(hours=10), send2)  # 朝（日本時間 12:30）
    assert [s["user_id"] for s in send2.sent] == [sleepy.id, awake.id] or {s["user_id"] for s in send2.sent} == {sleepy.id, awake.id}
    assert ch.notified_at is not None


def test_only_room_and_slot_are_notified_others_are_closed(db: Session) -> None:
    u = user(db, "太郎")
    select_course(db, u, course(db, 1, "nu085-1-2026-1232026", "水理学"))
    chs = [
        change(db, "1232026", f, "a", "b") for f in ("teachers", "period", "added", "removed")
    ]
    send = Sender()
    r = notify_timetable_changes(db, NOON, send)
    assert send.sent == [] and r.closed_changes == 4
    assert all(c.notified_at == NOON for c in chs)  # 閉じるので、次の判定でもう一度見ない


def test_stale_change_is_closed_without_notifying(db: Session) -> None:
    u = user(db, "太郎")
    select_course(db, u, course(db, 1, "nu085-1-2026-1232026", "水理学"))
    ch = change(db, "1232026", "rooms", "39号館302", "39号館308", at=NOON - timedelta(days=4))
    send = Sender()
    notify_timetable_changes(db, NOON, send)
    assert send.sent == [] and ch.notified_at == NOON


def test_change_nobody_selected_is_closed(db: Session) -> None:
    course(db, 1, "nu085-1-2026-1232026", "水理学")
    ch = change(db, "1232026", "rooms", "39号館302", "39号館308")
    send = Sender()
    notify_timetable_changes(db, NOON, send)
    assert send.sent == [] and ch.notified_at is not None


def test_already_notified_is_not_sent_again(db: Session) -> None:
    u = user(db, "太郎")
    select_course(db, u, course(db, 1, "nu085-1-2026-1232026", "水理学"))
    change(db, "1232026", "rooms", "39号館302", "39号館308")
    send = Sender()
    notify_timetable_changes(db, NOON, send)
    notify_timetable_changes(db, NOON + timedelta(minutes=1), send)
    assert len(send.sent) == 1


def test_inactive_course_and_course_without_code_are_ignored(db: Session) -> None:
    u = user(db, "太郎")
    select_course(db, u, course(db, 1, "nu085-1-2026-1232026", "水理学", is_active=False))
    select_course(db, u, course(db, 2, None, "コードなし"))
    change(db, "1232026", "rooms", "39号館302", "39号館308")
    send = Sender()
    notify_timetable_changes(db, NOON, send)
    assert send.sent == []


def test_many_lines_are_trimmed() -> None:
    lines = [f"科目{i}の教室：a → b" for i in range(8)]
    title, body = compose(lines, {"rooms"})
    assert title == "教室が変わりました"
    assert body.splitlines()[-1] == "ほか3件" and len(body.splitlines()) == 6


def test_unselected_changes_stay_in_db_for_admin_view(db: Session) -> None:
    """通知を閉じても、変更の記録そのものは残る（運営者が後から見られる）。"""
    change(db, "1232026", "rooms", "39号館302", "39号館308")
    notify_timetable_changes(db, NOON, Sender())
    assert db.execute(select(TimetableChange)).scalars().all().__len__() == 1
