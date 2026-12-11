"""カレンダーの予定（第2段階）：見える範囲・変えられる人・抜ける・通知・コースの休講・シラバスからの目安。"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.jobs.calendar_notify import notify_calendar_invites
from app.main import app
from app.models import CalendarEventMember, SyllabusCourse, User, UserCourse
from app.syllabus_exams import exam_label, exam_lessons, exam_plan, lesson_date
from tests.test_timetable_week import _reset, client, course, r, setup  # noqa: F401  (fixture の再利用)


def _two_users(client: TestClient, db: Session) -> tuple[int, int, TestClient]:
    """太郎（client）と花子（別の TestClient）。2人とも 制御工学Ⅰ(4Q) を選んでいる。"""
    uid = setup(
        client, db,
        [r("1212023", 1, "制御工学Ⅰ", "火３", "37505"), r("1213027", 1, "デザイン工学", "月４", "39301")],
        [
            course(12, "制御工学Ⅰ(4Q)", "nu085-1-2026-1212023", quarter=4, term_half="後"),
            course(11, "デザイン工学(4Q)", "nu085-1-2026-1213027", quarter=4, term_half="後"),
        ],
    )
    other = TestClient(app)
    res = other.post("/api/register", json={"invite_code": "ABC123", "display_name": "花子"})
    assert res.status_code == 201, res.text
    hid = res.json()["id"]
    for uc in db.query(UserCourse).filter(UserCourse.user_id == hid).all():
        db.delete(uc)
    db.add(UserCourse(user_id=hid, course_id=12))
    db.flush()
    return uid, hid, other


def _day(c: TestClient, d: str) -> dict:
    res = c.get("/api/calendar", params={"start": d, "end": d})
    assert res.status_code == 200, res.text
    return res.json()[0]


def test_personal_event_is_only_mine(client: TestClient, db: Session) -> None:
    _uid, _hid, hanako = _two_users(client, db)
    res = client.post(
        "/api/calendar/events",
        json={"kind": "personal", "title": " 歯医者 ", "day": "2026-12-16", "start_time": "18:30", "place": "駅前"},
    )
    assert res.status_code == 201, res.text
    ev = res.json()
    assert (ev["title"], ev["mine"], ev["start_time"], ev["members"], ev["creator_name"]) == ("歯医者", True, "18:30", [], None)
    assert [i["title"] for i in _day(client, "2026-12-16")["items"]] == ["歯医者"]
    assert _day(hanako, "2026-12-16")["items"] == []
    # 他人は変えられない・消せない（見えないので 404）
    assert hanako.delete(f"/api/calendar/events/{ev['id']}").status_code == 404


def test_member_event_reaches_the_chosen_and_they_can_leave(client: TestClient, db: Session) -> None:
    uid, hid, hanako = _two_users(client, db)
    people = client.get("/api/calendar/people").json()
    assert people == [{"id": hid, "display_name": "花子"}]
    ev = client.post(
        "/api/calendar/events",
        json={"kind": "members", "title": "勉強会", "day": "2026-12-17", "member_ids": [hid, uid]},
    ).json()
    item = _day(hanako, "2026-12-17")["items"][0]
    assert (item["title"], item["mine"], item["creator_name"]) == ("勉強会", False, "太郎")
    assert [m["display_name"] for m in item["members"]] == ["花子"]
    # 選ばれた人は変えられない
    body = {"kind": "members", "title": "変更", "day": "2026-12-17", "member_ids": [uid]}
    assert hanako.put(f"/api/calendar/events/{ev['id']}", json=body).status_code == 403
    assert hanako.delete(f"/api/calendar/events/{ev['id']}").status_code == 403
    # 抜ける
    assert hanako.post(f"/api/calendar/events/{ev['id']}/leave").status_code == 204
    assert _day(hanako, "2026-12-17")["items"] == []
    assert _day(client, "2026-12-17")["items"][0]["members"] == []
    # 作った人は抜けられない
    assert client.post(f"/api/calendar/events/{ev['id']}/leave").status_code == 422


def test_member_event_needs_someone_else(client: TestClient, db: Session) -> None:
    uid, _hid, _h = _two_users(client, db)
    res = client.post("/api/calendar/events", json={"kind": "members", "title": "x", "day": "2026-12-17", "member_ids": [uid]})
    assert res.status_code == 422
    res = client.post("/api/calendar/events", json={"kind": "members", "title": "x", "day": "2026-12-17", "member_ids": [9999]})
    assert res.status_code == 422


def test_editing_members_adds_and_removes(client: TestClient, db: Session) -> None:
    _uid, hid, hanako = _two_users(client, db)
    ev = client.post("/api/calendar/events", json={"kind": "personal", "title": "x", "day": "2026-12-17"}).json()
    # 種類は変えられない
    res = client.put(f"/api/calendar/events/{ev['id']}", json={"kind": "members", "title": "x", "day": "2026-12-17", "member_ids": [hid]})
    assert res.status_code == 422
    ev = client.post("/api/calendar/events", json={"kind": "members", "title": "会", "day": "2026-12-17", "member_ids": [hid]}).json()
    res = client.put(
        f"/api/calendar/events/{ev['id']}",
        json={"kind": "members", "title": "会（場所決定）", "day": "2026-12-18", "start_time": "10:00", "end_time": "12:00",
              "place": "図書館", "member_ids": [hid]},
    )
    assert res.status_code == 200, res.text
    assert _day(hanako, "2026-12-18")["items"][0]["place"] == "図書館"


def test_time_validation(client: TestClient, db: Session) -> None:
    _two_users(client, db)
    bad = [
        {"kind": "personal", "title": "x", "day": "2026-12-17", "start_time": "25:00"},
        {"kind": "personal", "title": "x", "day": "2026-12-17", "end_time": "10:00"},
        {"kind": "personal", "title": "x", "day": "2026-12-17", "start_time": "11:00", "end_time": "10:00"},
        {"kind": "personal", "title": "  ", "day": "2026-12-17"},
    ]
    for b in bad:
        assert client.post("/api/calendar/events", json=b).status_code == 422, b


def test_course_event_shows_to_course_members_and_cancel_strikes_the_class(client: TestClient, db: Session) -> None:
    _uid, _hid, hanako = _two_users(client, db)
    # 選んでいないコースには入れられない
    assert hanako.post("/api/calendar/events", json={"kind": "course", "course_id": 11, "tag": "midterm", "day": "2026-12-15"}).status_code == 422
    ev = hanako.post("/api/calendar/events", json={"kind": "course", "course_id": 12, "tag": "cancel", "day": "2026-12-15"}).json()
    assert (ev["title"], ev["course_name"], ev["tag"]) == ("休講", "制御工学Ⅰ(4Q)", "cancel")
    tue = _day(client, "2026-12-15")
    assert tue["items"][0]["mine"] is False and tue["items"][0]["creator_name"] is None
    cls = tue["classes"][0]
    assert (cls["status"], cls["note"]) == ("cancelled", "休講（メンバーが入れた予定）")
    # 次の週はふつう
    assert _day(client, "2026-12-22")["classes"][0]["status"] == "normal"
    # 作った人でない人は消せない（最初に登録した太郎は運用者なので、太郎の予定を花子が消そうとする）
    mine = client.post("/api/calendar/events", json={"kind": "course", "course_id": 12, "tag": "final", "day": "2027-01-19"}).json()
    assert hanako.delete(f"/api/calendar/events/{mine['id']}").status_code == 403
    body = {"kind": "course", "course_id": 12, "tag": "final", "day": "2027-01-20"}
    assert hanako.put(f"/api/calendar/events/{mine['id']}", json=body).status_code == 403


def test_course_event_can_be_removed_by_admin(client: TestClient, db: Session) -> None:
    uid, _hid, hanako = _two_users(client, db)
    ev = hanako.post("/api/calendar/events", json={"kind": "course", "course_id": 12, "tag": "other", "title": "レポート相談会", "day": "2026-12-15"}).json()
    assert db.get(User, uid).is_admin  # 最初に登録した人は運用者
    assert client.delete(f"/api/calendar/events/{ev['id']}").status_code == 204


def test_invite_notification_once_and_respects_setting(client: TestClient, db: Session) -> None:
    uid, hid, hanako = _two_users(client, db)
    client.post("/api/calendar/events", json={"kind": "members", "title": "勉強会", "day": "2026-12-17", "start_time": "09:05", "member_ids": [hid]})
    client.post("/api/calendar/events", json={"kind": "members", "title": "打ち上げ", "day": "2026-12-19", "member_ids": [hid]})
    sent: list[tuple[int, str, str, str]] = []

    def sender(_db, user_id, **kw):
        sent.append((user_id, kw["title"], kw["body"], kw["url"]))
        return 1, 0

    now = datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc)  # 12時（日本時間）
    res = notify_calendar_invites(db, now, sender)
    assert res.sent_users == 1
    assert sent == [(hid, "予定に入れられました", "太郎さん：勉強会（12/17(木) 9:05）\n太郎さん：打ち上げ（12/19(土)）", "/calendar?view=month&d=2026-12-17")]
    assert notify_calendar_invites(db, now, sender).sent_users == 0
    # 設定で切っていれば送らずに閉じる
    db.get(User, hid).notify_calendar = False
    client.post("/api/calendar/events", json={"kind": "members", "title": "また", "day": "2026-12-20", "member_ids": [hid]})
    db.flush()
    assert notify_calendar_invites(db, now, sender).sent_users == 0
    assert all(m.notified_at is not None for m in db.execute(select(CalendarEventMember)).scalars())


def test_invite_waits_for_quiet_hours(client: TestClient, db: Session) -> None:
    _uid, hid, _h = _two_users(client, db)
    client.post("/api/calendar/events", json={"kind": "members", "title": "会", "day": "2026-12-17", "member_ids": [hid]})
    night = datetime(2026, 12, 12, 17, 0, tzinfo=timezone.utc)  # 2時（日本時間）
    res = notify_calendar_invites(db, night, lambda *_a, **_k: (1, 0))
    assert (res.sent_users, res.deferred_users) == (0, 1)
    assert db.execute(select(CalendarEventMember)).scalar_one().notified_at is None


def test_settings_toggle(client: TestClient, db: Session) -> None:
    _two_users(client, db)
    assert client.get("/api/me").json()["notify_calendar"] is True
    assert client.patch("/api/me", json={"notify_calendar": False}).json()["notify_calendar"] is False


# --- シラバスからの目安 ---


def test_exam_label_reads_only_the_lesson_content() -> None:
    assert exam_label("【授業内容】中間試験：UNIT７についてのまとめ。") == "中間試験"
    assert exam_label("講義内容：平常試験（中間）（範囲は第１～６回の内容）および演習問題") == "平常試験（中間）"
    assert exam_label("到達度確認試験①(60分)と解説(40分)") == "到達度確認試験①"
    assert exam_label("【講義内容】全体のまとめと最終試験") == "最終試験"
    # 準備学修の「確認テストに備える」・小テスト・実験の特性試験・解説だけの回は拾わない
    assert exam_label("準備学修：確認テストに備える（120分）\n講義内容：中国の台頭（100分）\n事後学修：確認テストを見直す") is None
    assert exam_label("【授業内容】刑法③ / 小テスト") is None
    assert exam_label("【授業内容】実験２：単相変圧器の特性試験") is None
    assert exam_label("【講義内容】総括（1.平常試験（期末）の解説、2.これまでの授業の振り返り）") is None
    assert exam_lessons(json.dumps([{"no": "第７回", "body": "【授業内容】中間試験"}, {"no": "第8回", "body": "【授業内容】まとめ"}])) == {7: "中間試験"}


def test_exam_plan_keeps_the_written_date() -> None:
    plan = [
        {"no": "第７回", "body": "実施方法：（100分）対面　　12月17日\n授業内容：授業内試験（到達度確認1）［１回-６回の範囲］およびその解説"},
        {"no": "第８回", "body": "実施方法：（100分）対面　　12月14日\n授業内容：遺伝の法則"},
        {"no": "第１４回", "body": "実施方法：（100分）対面　　１月２５日\n授業内容：授業内試験（到達度確認２）"},
        {"no": "第15回", "body": "【授業内容】期末試験"},
    ]
    p = exam_plan(json.dumps(plan, ensure_ascii=False), 2026)
    assert p.total == 15
    assert [(x.no, x.label, x.written) for x in p.lessons] == [
        (7, "授業内試験", date(2026, 12, 17)),
        (14, "授業内試験", date(2027, 1, 25)),
        (15, "期末試験", None),
    ]
    assert lesson_date("【授業内容】期末試験", 2026) is None
    assert lesson_date("2月30日", 2026) is None


def test_calendar_exam_hint_only_on_the_written_day_for_a_twice_a_week_course(client: TestClient, db: Session) -> None:
    """週2回（月1・木1）の授業は、その週の2日とも⑦・⑧になるが、目安はシラバスの実施日（木曜）だけに出す。"""
    setup(
        client, db,
        [r("1105031", 1, "生物環境科学", "月１", "37704"), r("1105031", 2, "生物環境科学", "木１", "37704")],
        [course(21, "生物環境科学(4Q)", "nu085-1-2026-1105031", quarter=4, term_half="後")],
    )
    plan = [{"no": f"第{i}回", "body": "授業内容：講義"} for i in range(1, 15)]
    plan[6]["body"] = "実施方法：（100分）対面　　12月17日\n授業内容：授業内試験（到達度確認1）［１回-６回の範囲］およびその解説"
    plan[7]["body"] = "実施方法：（100分）対面　　12月14日\n授業内容：遺伝の法則"
    db.add(SyllabusCourse(year=2026, code="1105031", name="生物環境科学", plan_json=json.dumps(plan, ensure_ascii=False)))
    db.flush()
    days = client.get("/api/calendar", params={"start": "2026-12-14", "end": "2026-12-17"}).json()
    lessons = {d["date"]: c["lesson"] for d in days for c in d["classes"]}
    assert lessons["2026-12-14"] == lessons["2026-12-17"]  # 月も木も同じ回（⑦・⑧）と数える
    hints = [(d["date"], c["exam_hint"]) for d in days for c in d["classes"] if c["exam_hint"]]
    assert hints == [("2026-12-17", "第7回 授業内試験")]


def test_calendar_shows_syllabus_exam_hint_until_a_member_enters_the_exam(client: TestClient, db: Session) -> None:
    _uid, _hid, hanako = _two_users(client, db)
    plan = [{"no": f"第{i}回", "teacher": "", "body": "【授業内容】演習"} for i in range(1, 15)]
    plan[6]["body"] = "【授業内容】中間試験と解説"
    db.add(SyllabusCourse(year=2026, code="1212023", name="制御工学Ⅰ", plan_json=json.dumps(plan, ensure_ascii=False)))
    db.flush()
    days = client.get("/api/calendar", params={"start": "2026-12-01", "end": "2027-01-31"}).json()
    hints = [(d["date"], c["exam_hint"]) for d in days for c in d["classes"] if c["exam_hint"]]
    assert len(hints) == 1 and hints[0][1] == "第7回 中間試験"
    hint_day = hints[0][0]
    # メンバーが中間テストを入れたら、目安は出さない
    hanako.post("/api/calendar/events", json={"kind": "course", "course_id": 12, "tag": "midterm", "day": hint_day})
    days = client.get("/api/calendar", params={"start": "2026-12-01", "end": "2027-01-31"}).json()
    assert not [c for d in days for c in d["classes"] if c["exam_hint"]]


# --- 試験の目安の確定・日を直す・消す ---


def _biology(client: TestClient, db: Session) -> TestClient:
    """生物環境科学（4Q 月1・木1）を太郎（client）と花子が選んでいる。第7回・第14回が試験。花子の TestClient を返す。"""
    setup(
        client, db,
        [r("1105031", 1, "生物環境科学", "月１", "37704"), r("1105031", 2, "生物環境科学", "木１", "37704")],
        [course(21, "生物環境科学(4Q)", "nu085-1-2026-1105031", quarter=4, term_half="後")],
    )
    plan = [{"no": f"第{i}回", "body": "授業内容：講義"} for i in range(1, 15)]
    plan[6]["body"] = "授業内容：授業内試験（到達度確認1）およびその解説"
    plan[13]["body"] = "授業内容：授業内試験（到達度確認2）およびその解説"
    db.add(SyllabusCourse(year=2026, code="1105031", name="生物環境科学", plan_json=json.dumps(plan, ensure_ascii=False)))
    other = TestClient(app)
    res = other.post("/api/register", json={"invite_code": "ABC123", "display_name": "花子"})
    assert res.status_code == 201, res.text
    hid = res.json()["id"]
    if db.get(UserCourse, (hid, 21)) is None:  # 登録の時に今のQのコースが自動で選ばれることがある
        db.add(UserCourse(user_id=hid, course_id=21))
    db.flush()
    return other


def _hints(c: TestClient) -> dict[int, dict]:
    days = c.get("/api/calendar", params={"start": "2026-11-20", "end": "2027-02-10"}).json()
    return {x["exam_lesson"]: {**x, "date": d["date"]} for d in days for x in d["classes"] if x["exam_hint"]}


def test_exam_hint_has_lesson_and_tag(client: TestClient, db: Session) -> None:
    _biology(client, db)
    h = _hints(client)
    assert set(h) == {7, 14}
    assert h[7]["exam_tag"] == "midterm" and h[14]["exam_tag"] == "final"
    assert h[7]["exam_hint"] == "第7回 授業内試験" and h[7]["period_no"] == 1 and not h[7]["exam_dismissed"]


def test_confirming_a_hint_hides_only_that_lesson(client: TestClient, db: Session) -> None:
    hanako = _biology(client, db)
    day7 = _hints(client)[7]["date"]
    res = client.post(
        "/api/calendar/events",
        json={"kind": "course", "course_id": 21, "tag": "midterm", "day": day7, "start_time": "09:00", "end_time": "10:40", "exam_lesson": 7},
    )
    assert res.status_code == 201, res.text
    assert res.json()["exam_lesson"] == 7
    # 確定した回の目安は、選んでいる全員から消える。期末（第14回）の目安は残る
    assert set(_hints(client)) == {14} and set(_hints(hanako)) == {14}
    # 日を直す：別の日にしても、その回の目安は出ない
    eid = res.json()["id"]
    res = client.put(
        f"/api/calendar/events/{eid}",
        json={"kind": "course", "course_id": 21, "tag": "midterm", "day": "2026-12-21", "exam_lesson": 7},
    )
    assert res.status_code == 200 and res.json()["day"] == "2026-12-21"
    assert set(_hints(client)) == {14}
    # 予定を消すと、目安が戻る
    assert client.delete(f"/api/calendar/events/{eid}").status_code == 204
    assert set(_hints(client)) == {7, 14}


def test_manual_exam_event_hides_only_the_nearest_hint(client: TestClient, db: Session) -> None:
    _biology(client, db)
    # 目安からでなく手で入れた中間テスト：21日以内で一番近い第7回だけ消える
    client.post("/api/calendar/events", json={"kind": "course", "course_id": 21, "tag": "midterm", "day": "2026-12-18"})
    assert set(_hints(client)) == {14}


def test_exam_lesson_is_kept_only_for_midterm_and_final(client: TestClient, db: Session) -> None:
    _biology(client, db)
    res = client.post(
        "/api/calendar/events", json={"kind": "course", "course_id": 21, "tag": "cancel", "day": "2026-12-17", "exam_lesson": 7}
    )
    assert res.status_code == 201 and res.json()["exam_lesson"] is None
    res = client.post("/api/calendar/events", json={"kind": "personal", "title": "勉強", "day": "2026-12-16", "exam_lesson": 7})
    assert res.json()["exam_lesson"] is None


def test_dismissing_a_hint_is_shared_and_can_be_undone(client: TestClient, db: Session) -> None:
    hanako = _biology(client, db)
    assert client.post("/api/calendar/exam-hints/dismiss", json={"course_id": 21, "lesson": 7}).status_code == 204
    # 2回押しても大丈夫
    assert client.post("/api/calendar/exam-hints/dismiss", json={"course_id": 21, "lesson": 7}).status_code == 204
    # 消した目安は、元に戻せるように「消した」として返す。選んでいる全員に効く
    assert _hints(hanako)[7]["exam_dismissed"] is True and _hints(hanako)[14]["exam_dismissed"] is False
    # 誰でも元に戻せる
    assert hanako.delete("/api/calendar/exam-hints/dismiss", params={"course_id": 21, "lesson": 7}).status_code == 204
    assert _hints(client)[7]["exam_dismissed"] is False


def test_dismiss_needs_the_course_selected(client: TestClient, db: Session) -> None:
    _biology(client, db)
    assert client.post("/api/calendar/exam-hints/dismiss", json={"course_id": 999, "lesson": 7}).status_code == 422
    assert client.delete("/api/calendar/exam-hints/dismiss", params={"course_id": 999, "lesson": 7}).status_code == 422
