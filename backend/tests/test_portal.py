"""大学ポータルの取り込み：画面の読み取り・ログインと巡回・DB への反映・通知・時間割とカレンダーへの重ね合わせ・API。"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.jobs import portal_sync as ps
from app.jobs import state
from app.jobs.portal_notify import notify_portal_notices, warn_portal_problem
from app.models import PortalClassNotice, PortalMessage, User
from app.portal import parse
from app.portal.client import PortalAuthError, PortalClient, PortalError
from tests import portal_html as H
from tests.test_timetable_week import _reset, client, course, r, setup  # noqa: F401  (fixture の再利用)

NOW = datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc)  # 12/11 9:00 JST


# ---------------------------------------------------------------------------
# 画面の読み取り
# ---------------------------------------------------------------------------


def test_list_rows_and_count() -> None:
    rows, total = parse.parse_kkir_list(H.kkir_list([H.ROW_CANCEL, H.ROW_CHANGE], 1, 133))
    assert total == 133
    assert [(x.index, x.kind, x.course_name, x.slot_text) for x in rows] == [
        (0, "cancel", "デザイン工学", "月4"),
        (1, "change", "制御工学Ⅰ", "火3"),
    ]
    assert rows[1].is_range and not rows[0].is_range
    assert rows[0].posted_at == datetime(2026, 12, 10, 0, 16, tzinfo=timezone.utc)
    assert rows[0].key != rows[1].key and len(rows[0].key) == 64


def test_empty_list_and_error_page() -> None:
    assert parse.parse_kkir_list(H.kkir_list([], 0, 0)) == ([], 0)
    with pytest.raises(parse.PortalLayoutError):
        parse.parse_kkir_list(H.ERROR_PAGE)


def test_change_detail_becomes_room_change_over_a_range() -> None:
    rows, _ = parse.parse_kkir_list(H.kkir_list([H.ROW_CHANGE], 1, 1))
    d = parse.parse_kkir_detail(H.DETAIL_CHANGE)
    assert d.code == "1212023" and d.risyunen == 2026
    n = parse.build_notice(rows[0], d, 2026)
    assert n.kind == "change" and n.weekday == "火" and n.period_no == 3
    assert n.dates == [date(2026, 12, 15), date(2027, 1, 19)] and n.is_range
    assert n.rooms_before == "37号館505"
    assert n.new_rooms == "37号館505 または 37号館602"
    assert n.new_slot_text == "" and n.new_teachers == ""


def test_cancel_and_makeup_details() -> None:
    rows, _ = parse.parse_kkir_list(H.kkir_list([H.ROW_CANCEL, H.ROW_CHANGE, H.ROW_MAKEUP], 1, 3))
    c = parse.build_notice(rows[0], parse.parse_kkir_detail(H.DETAIL_CANCEL), 2026)
    assert (c.kind, c.reason, c.makeup_info, c.dates, c.is_range) == ("cancel", "公務", "あり", [date(2026, 12, 14)], False)
    m = parse.build_notice(rows[2], parse.parse_kkir_detail(H.DETAIL_MAKEUP), 2026)
    assert (m.kind, m.new_period, m.new_rooms, m.dates) == ("makeup", 5, "教室なし", [date(2026, 12, 22)])
    assert "オンデマンド" in m.remark and m.sender == "実籾校舎事務課"


def test_form_fields_keep_timestamp_and_skip_buttons() -> None:
    fields = parse.form_fields(H.kkir_list([], 0, 0, ts="777"), "prtlkkir")
    assert ("timestamp", "777") in fields
    assert ("value(keijijyoken)", "1") in fields
    assert all(k != "dummy" for k, _ in fields)
    out = parse.replace_fields(fields, drop=("value(keijijyoken)",), set_={"buttonName": "x"}, add=[("a", "b")])
    assert ("buttonName", "x") in out and ("a", "b") in out and all(k != "value(keijijyoken)" for k, _ in out)


def test_message_list_and_detail() -> None:
    html = H.message_list(
        [
            H.message_row(0, 80868, "冬季休暇中の諸注意について", "お知らせ", "学生課", "2026/12/11 15:41"),
            H.message_row(1, 80001, "呼び出し", "学生呼出", "学生課", "2026/12/10 10:00", "2026/12/10 11:00"),
        ],
        162,
    )
    rows, total = parse.parse_message_list(html)
    assert total == 162 and [(x.msg_id, x.kind, x.read) for x in rows] == [(80868, "お知らせ", False), (80001, "学生呼出", True)]
    d = parse.parse_message_detail(
        H.message_detail("冬季休暇中の諸注意について", "一行目<br>二行目<br><br><br>三行目", [("諸注意", "807"), ("連絡の流れ", "155")], 6983)
    )
    assert d.title == "冬季休暇中の諸注意について" and d.sender == "学生課" and d.kind == "お知らせ"
    assert d.body == "一行目\n二行目\n\n三行目"
    assert d.urls == ["https://example.com/x"]
    assert [(a.name, a.session_file_id) for a in d.attachments] == [("諸注意", "807"), ("連絡の流れ", "155")]
    assert d.recipients_students == 6983 and d.recipients_staff == 600
    assert d.posted_to == datetime(2027, 3, 11, 6, 41, tzinfo=timezone.utc)


def test_attachment_filename_is_utf8_read_as_latin1() -> None:
    raw = "R8 冬季休暇.pdf".encode("utf-8").decode("latin-1")
    assert parse.attachment_filename(f'attachment; filename="{raw}"') == "R8 冬季休暇.pdf"
    assert parse.attachment_filename(None) is None


def test_academic_date_and_slot() -> None:
    assert parse.academic_date("1/19 (火)", 2026) == date(2027, 1, 19)
    assert parse.academic_date("12/15 (火)", 2026) == date(2026, 12, 15)
    assert parse.parse_slot("火３") == ("火", 3) and parse.parse_slot("他他") == (None, None)
    assert parse.room_display("37803") == "37号館803" and parse.room_display("04104") == "4号館104"
    assert parse.room_display("39-302教室") == "39号館302" and parse.room_display("教室なし【機械】") == "教室なし"


# ---------------------------------------------------------------------------
# ログインと巡回（擬似のポータル）
# ---------------------------------------------------------------------------


class FakePortal:
    """ポータルの振る舞いを真似る。送られた値を記録し、合図（timestamp）が古ければエラー画面を返す。"""

    def __init__(self, *, password_ok: bool = True, pages: list[list[str]] | None = None, total: int | None = None):
        self.password_ok = password_ok
        self.logged_in = False
        self.pages = pages if pages is not None else [[H.ROW_CANCEL, H.ROW_CHANGE]]
        self.total = total if total is not None else sum(len(p) for p in self.pages)
        self.page = 0
        self.log: list[tuple[str, str, dict[str, list[str]]]] = []
        self.expect_ts: str | None = None
        self.msg_rows = [
            H.message_row(0, 80868, "冬季休暇中の諸注意について", "お知らせ", "学生課", "2026/12/11 15:41"),
            H.message_row(1, 80001, "呼び出し", "学生呼出", "学生課", "2026/12/10 10:00"),
            H.message_row(2, 70000, "古いお知らせ", "お知らせ", "教務課", "2026/09/01 10:00"),
        ]
        self.details = {"0": DETAIL_FOR_ROW0, "1": H.DETAIL_CHANGE, "2": H.DETAIL_MAKEUP}
        self.msg_titles = {"0": "冬季休暇中の諸注意について", "1": "呼び出し", "2": "古いお知らせ"}

    def _list(self, ts: str) -> str:
        self.expect_ts = ts
        rows = self.pages[self.page]
        return H.kkir_list(rows, self.page * 10 + 1, self.total, ts=ts)

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.rsplit("/", 1)[-1]
        q = dict(request.url.params)
        form: dict[str, list[str]] = {}
        if request.method == "POST":
            for k, v in parse_qsl(request.content.decode(), keep_blank_values=True):
                form.setdefault(k, []).append(v)
        self.log.append((request.method, path, form or {k: [v] for k, v in q.items()}))

        def html(text: str) -> httpx.Response:
            return httpx.Response(200, text=text, headers={"content-type": "text/html; charset=UTF-8"})

        if path == "top.do":
            return html(H.TOP_LOGGED_IN if self.logged_in else H.LOGIN_PAGE)
        if path == "login.do":
            assert form["buttonName"] == ["login"] and form["userId"] == ["uid"]
            if self.password_ok and form["password"] == ["pw"]:
                self.logged_in = True
                return html(H.TOP_LOGGED_IN)
            return html(H.LOGIN_PAGE)
        if path == "logout.do":
            self.logged_in = False
            return html(H.LOGIN_PAGE)
        if not self.logged_in:
            return html(H.LOGIN_PAGE)
        if path == "prtlkkir.do":
            if request.method == "GET" and q.get("clearAccessData"):
                self.page = 0
                return html(self._list("t0"))
            if request.method == "GET" and q.get("buttonName") == "selectMessg":
                idx = q["messgIndex"]
                return html(self.details.get(str(int(idx) + self.page * 10), H.DETAIL_CANCEL))
            if request.method == "GET" and q.get("buttonName") == "backJikanList":
                return html(self._list(f"b{self.page}"))
            if form.get("timestamp") != [self.expect_ts]:
                return html(H.ERROR_PAGE)
            if form.get("buttonName") == ["searchMessgList"]:
                assert "value(keijijyoken)" not in form  # 学部全体で検索する
                assert sorted(form["values(msgsyucds)"]) == ["11", "12", "13"]
                self.page = 0
                return html(self._list("s0"))
            if "sortMessgList" in form:
                self.page = int(form["value(pageCount)"][-1]) - 1
                return html(self._list(f"p{self.page}"))
        if path == "wbasmgjr.do":
            if request.method == "GET":
                return html(H.message_list(self.msg_rows, 3, ts="m0"))
            if form.get("buttonName") == ["selectDetail"]:
                assert form["timestamp"] in (["m1"], ["m2"])
                title = self.msg_titles[form["value(selectDetailIndex)"][-1]]
                return html(H.message_detail(title, "本文", [("諸注意", "807")], 6983, ts="d1"))
            if form.get("buttonName") == ["changeStateList"]:
                assert form["timestamp"] == ["d1"]
                return html(H.message_list(self.msg_rows, 3, ts="m2"))
            if "changeStateList" in form:
                assert form["value(maxCount)"] == ["100"]
                return html(H.message_list(self.msg_rows, 3, ts="m1"))
        if path == "filedownload.do":
            # 本物のポータルは UTF-8 のファイル名をそのまま（バイト列で）送ってくる
            return httpx.Response(
                200,
                content=b"%PDF-1.4 test",
                headers=[
                    (b"content-type", b"application/octet-stream"),
                    (b"content-disposition", 'attachment; filename="R8 冬季休暇.pdf"'.encode("utf-8")),
                ],
            )
        return httpx.Response(404)


DETAIL_FOR_ROW0 = H.DETAIL_CANCEL


def make_client(fake: FakePortal, password: str = "pw") -> PortalClient:
    return PortalClient("https://portal.example/Campusweb/", "uid", password, interval=0, transport=httpx.MockTransport(fake.handler))


def test_login_and_whole_faculty_list_with_details_over_pages() -> None:
    rows2 = [H.kkir_row(0, "補講", "歴史学", "木２", ["鈴木 三郎"], "対象日 ： 12/22 (火)", "2026/12/10 14:00")]
    fake = FakePortal(pages=[[H.ROW_CANCEL, H.ROW_CHANGE], rows2], total=3)
    fake.details["10"] = H.DETAIL_MAKEUP  # 2 ページ目の 0 番
    with make_client(fake) as c:
        c.login()
        rows, details, total = c.kkir_all(lambda r: True)
    assert total == 3 and [x.course_name for x in rows] == ["デザイン工学", "制御工学Ⅰ", "歴史学"]
    assert {d.code for d in details.values()} == {"1213027", "1212023", "1101087"}
    assert fake.log[-1][1] == "logout.do"
    # 読むだけ：申請・登録・削除などの画面には行かない
    assert all(p in {"top.do", "login.do", "logout.do", "prtlkkir.do"} for _m, p, _f in fake.log)


def test_wrong_password_is_auth_error() -> None:
    fake = FakePortal()
    with pytest.raises(PortalAuthError), make_client(fake, password="bad") as c:
        c.login()


def test_messages_open_only_wanted_details_and_save_files() -> None:
    fake = FakePortal()
    with make_client(fake) as c:
        c.login()
        rows, details = c.messages(lambda r: r.kind == "お知らせ" and r.msg_id == 80868, 10)
    assert [r.msg_id for r in rows] == [80868, 80001, 70000]
    detail, files = details[80868]
    assert detail.recipients_students == 6983
    assert files[0] is not None and files[0].filename == "R8 冬季休暇.pdf" and files[0].content.startswith(b"%PDF")
    posted = [f.get("buttonName", [""])[0] for m, p, f in fake.log if p == "wbasmgjr.do" and m == "POST"]
    assert "changeMessageState" not in posted and "deleteMessg" not in posted


# ---------------------------------------------------------------------------
# DB への反映と取り込みの実行
# ---------------------------------------------------------------------------


@pytest.fixture
def portal_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    from app.config import get_settings

    monkeypatch.setenv("PORTAL_USER_ID", "uid")
    monkeypatch.setenv("PORTAL_PASSWORD", "pw")
    monkeypatch.setenv("MATERIALS_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def run(session_factory, fake: FakePortal, now: datetime = NOW, force: bool = False) -> ps.PortalOutcome:
    return ps.run_portal_job(session_factory, now=now, force=force, client_factory=lambda: make_client(fake))


def test_sync_stores_notices_and_messages(db: Session, session_factory, portal_env: Path) -> None:
    fake = FakePortal(pages=[[H.ROW_CANCEL, H.ROW_CHANGE, H.ROW_MAKEUP]])
    out = run(session_factory, fake)
    assert out.status == "ok", out.message
    notices = {n.kind: n for n in db.execute(select(PortalClassNotice)).scalars()}
    assert notices["change"].code == "1212023" and notices["change"].date_to == date(2027, 1, 19)
    assert notices["cancel"].reason == "公務" and notices["makeup"].new_period == 5
    msgs = {m.msg_id: m for m in db.execute(select(PortalMessage)).scalars()}
    assert set(msgs) == {80868, 70000}  # 学生呼出は保存しない
    assert msgs[80868].detail_ok and msgs[80868].recipients_students == 6983
    assert msgs[70000].detail_ok  # 古いお知らせも本文を開く
    att = json.loads(msgs[80868].attachments_json)[0]
    assert att["filename"] == "R8 冬季休暇.pdf" and (portal_env / "portal" / att["file"]).read_bytes().startswith(b"%PDF")
    summary = json.loads(state.get_value(db, ps.LAST_SUMMARY) or "{}")
    assert summary["notices_new"] == 3 and summary["message_details"] == 2


def test_second_sync_opens_no_known_details_and_marks_gone(db: Session, session_factory, portal_env: Path) -> None:
    run(session_factory, FakePortal(pages=[[H.ROW_CANCEL, H.ROW_CHANGE]]))
    fake = FakePortal(pages=[[H.kkir_row(0, "時間割変更", "制御工学Ⅰ", "火３", ["佐藤 次郎"], "対象日 ： 12/15 (火) ～ 1/19 (火) <br> 変更内容 ： 教室", "2026/12/07 20:16")]])
    fake.details = {"0": H.DETAIL_CHANGE}
    out = run(session_factory, fake, now=NOW + timedelta(hours=8))
    assert out.status == "ok"
    opened = [f for m, p, f in fake.log if p == "prtlkkir.do" and f.get("buttonName") == ["selectMessg"]]
    assert opened == []  # 知っている掲示の詳細は開かない
    gone = {n.kind: n.gone_at for n in db.execute(select(PortalClassNotice)).scalars()}
    assert gone["cancel"] is not None and gone["change"] is None


def test_schedule_is_7_and_17_jst(db: Session) -> None:
    times = [(7, 0), (17, 0)]
    assert ps.is_due(db, NOW, times)  # 一度も取っていない
    state.set_dt(db, ps.LAST_CHECK_AT, datetime(2026, 12, 10, 22, 0, tzinfo=timezone.utc))  # 12/11 7:00 JST
    assert not ps.is_due(db, datetime(2026, 12, 11, 7, 59, tzinfo=timezone.utc), times)  # 16:59 JST
    assert ps.is_due(db, datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc), times)  # 17:00 JST
    state.set_value(db, ps.AUTH_INVALID, "1")
    assert not ps.is_due(db, datetime(2026, 12, 11, 8, 0, tzinfo=timezone.utc), times)


def test_failure_retries_once_then_waits_and_auth_error_stops(db: Session, session_factory, portal_env: Path) -> None:
    class Broken(FakePortal):
        def handler(self, request: httpx.Request) -> httpx.Response:
            if request.url.path.endswith("prtlkkir.do"):
                return httpx.Response(503)
            return super().handler(request)

    out = run(session_factory, Broken())
    assert out.status == "failed"
    assert state.get_dt(db, ps.NEXT_RETRY_AT) == NOW + timedelta(minutes=30)
    out = run(session_factory, Broken(), now=NOW + timedelta(minutes=30))
    assert out.status == "failed" and state.get_value(db, ps.NEXT_RETRY_AT) is None
    assert run(session_factory, Broken(), now=NOW + timedelta(minutes=40)).status == "not_due"

    out = run(session_factory, FakePortal(password_ok=False), force=True)
    assert out.status == "auth_invalid" and state.get_value(db, ps.AUTH_INVALID) == "1"
    assert run(session_factory, FakePortal(), now=NOW + timedelta(days=1)).status == "not_due"
    # 運用者の「今すぐ取得」で再開できる
    assert run(session_factory, FakePortal(), now=NOW + timedelta(days=1), force=True).status == "ok"


def test_disabled_without_credentials(session_factory, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setenv("PORTAL_USER_ID", "")
    get_settings.cache_clear()
    try:
        assert ps.run_portal_job(session_factory, now=NOW).status == "disabled"
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# 授業に重ねる・通知・API
# ---------------------------------------------------------------------------


def _timetable(client: TestClient, db: Session) -> int:
    return setup(
        client, db,
        [
            r("1213027", 1, "デザイン工学", "月４", "39301"),
            r("1212023", 1, "制御工学Ⅰ", "火３", "37505"),
            r("1101087", 1, "歴史学", "木２", "52302"),
        ],
        [
            course(11, "デザイン工学(4Q)", "nu085-1-2026-1213027", quarter=4, term_half="後"),
            course(12, "制御工学Ⅰ(4Q)", "nu085-1-2026-1212023", quarter=4, term_half="後"),
            course(13, "歴史学(4Q)", "nu085-1-2026-1101087", quarter=4, term_half="後"),
        ],
    )


def _store_notices(db: Session) -> None:
    rows, _ = parse.parse_kkir_list(H.kkir_list([H.ROW_CANCEL, H.ROW_CHANGE, H.ROW_MAKEUP], 1, 3))
    details = {
        rows[0].key: parse.parse_kkir_detail(H.DETAIL_CANCEL),
        rows[1].key: parse.parse_kkir_detail(H.DETAIL_CHANGE),
        rows[2].key: parse.parse_kkir_detail(H.DETAIL_MAKEUP),
    }
    ps.apply_kkir(db, rows, details, 3, NOW, ps.SyncSummary())


def test_calendar_shows_cancel_room_change_and_makeup(client: TestClient, db: Session) -> None:
    _timetable(client, db)
    _store_notices(db)
    res = client.get("/api/calendar", params={"start": "2026-12-14", "end": "2026-12-22"})
    days = {d["date"]: d for d in res.json()}
    mon = days["2026-12-14"]["classes"][0]
    assert (mon["name"], mon["status"], mon["note"]) == ("デザイン工学(4Q)", "cancelled", "休講（公務）")
    tue = days["2026-12-15"]["classes"][0]
    assert (tue["rooms"], tue["room_changed"], tue["certain"]) == ("37号館505 または 37号館602", True, False)
    makeup = [c for c in days["2026-12-22"]["classes"] if c["status"] == "makeup"]
    assert [(c["name"], c["period_no"], c["start"], c["rooms"]) for c in makeup] == [("歴史学(4Q)", 5, "17:15", "教室なし")]
    # 前の週の火曜は変更の前なので元の教室
    early = client.get("/api/calendar", params={"start": "2026-12-08", "end": "2026-12-08"}).json()[0]
    assert early["classes"][0]["rooms"] == "37号館505" and not early["classes"][0]["room_changed"]


def test_timetable_cells_use_the_new_room_and_notes(client: TestClient, db: Session) -> None:
    from app.api.timetable import annotate_with_portal, my_courses, quarter_cells

    uid = _timetable(client, db)
    _store_notices(db)
    built = quarter_cells(db, my_courses(db, db.get(User, uid)), 4, 2026)
    annotate_with_portal(db, built, 4, datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc))  # 12/12（土）
    tue = built.cells[1][2][0][0]
    assert tue.rooms == "37号館505 または 37号館602" and tue.room_changed and tue.notes == ["教室変更 12/15(火)〜1/19(火)"]
    mon = built.cells[0][3][0][0]
    assert mon.notes == ["12/14(月) 休講"] and not mon.room_changed


def test_my_class_notices_api(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.portal.today_jst", lambda _now: date(2026, 12, 12))
    _timetable(client, db)
    _store_notices(db)
    res = client.get("/api/portal/class-notices")
    assert res.status_code == 200
    texts = [x["text"] for x in res.json()]
    assert texts[0] == "休講：デザイン工学(4Q) 12/14(月) 月4限"
    assert "教室変更：制御工学Ⅰ(4Q) 12/15(火)〜1/19(火) 火3限 → 37号館505 または 37号館602" in texts


def test_notify_once_per_person_and_close_past(client: TestClient, db: Session) -> None:
    uid = _timetable(client, db)
    _store_notices(db)
    sent: list[tuple[int, str, str]] = []

    def sender(_db, user_id, **kw):
        sent.append((user_id, kw["title"], kw["body"]))
        return 1, 0

    res = notify_portal_notices(db, NOW, sender=sender)
    assert res.sent_users == 1 and len(sent) == 1
    uid_sent, title, body = sent[0]
    assert uid_sent == uid and title == "休講・補講・教室変更"
    assert "休講：デザイン工学(4Q)" in body and "補講：歴史学(4Q)" in body
    assert notify_portal_notices(db, NOW, sender=sender).sent_users == 0  # 2 回は送らない


def test_notify_skips_past_dates_and_quiet_hours(client: TestClient, db: Session) -> None:
    uid = _timetable(client, db)
    _store_notices(db)
    later = datetime(2026, 12, 15, 0, 0, tzinfo=timezone.utc)  # 休講の 12/14 は過ぎている
    for n in db.execute(select(PortalClassNotice)).scalars():
        n.first_seen_at = later
    user = db.get(User, uid)
    user.quiet_start, user.quiet_end = 8, 10  # 9:00 JST は深夜の扱い
    sent: list = []
    res = notify_portal_notices(db, later, sender=lambda *_a, **kw: (sent.append(kw), (1, 0))[1])
    assert res.deferred_users == 1 and sent == []
    cancel = db.execute(select(PortalClassNotice).where(PortalClassNotice.kind == "cancel")).scalar_one()
    assert cancel.notified_at is not None  # 過ぎたものは閉じる
    user.quiet_start, user.quiet_end = 0, 7
    res = notify_portal_notices(db, later, sender=lambda *_a, **kw: (sent.append(kw), (1, 0))[1])
    assert res.sent_users == 1 and "休講" not in sent[0]["body"]


def test_warn_admin_when_login_fails(db: Session) -> None:
    db.add(User(display_name="運用者", is_admin=True))
    db.flush()
    state.set_value(db, ps.AUTH_INVALID, "1")
    sent: list = []
    assert warn_portal_problem(db, NOW, sender=lambda *_a, **kw: (sent.append(kw), (1, 0))[1]) == 1
    assert "ログインできません" in sent[0]["body"]
    assert warn_portal_problem(db, NOW + timedelta(hours=1), sender=lambda *_a, **kw: (1, 0)) == 0


def _messages(db: Session, tmp: Path) -> tuple[PortalMessage, PortalMessage]:
    (tmp / "portal").mkdir(parents=True, exist_ok=True)
    (tmp / "portal" / "1_0.pdf").write_bytes(b"%PDF-1.4")
    wide = PortalMessage(
        msg_id=1, title="全体あて", sender="学生課", received_at=NOW, body="本文", detail_ok=True,
        recipients_students=6983, first_seen_at=NOW,
        attachments_json=json.dumps([{"name": "諸注意", "file": "1_0.pdf", "filename": "諸注意.pdf", "size": 8}]),
    )
    few = PortalMessage(
        msg_id=2, title="少人数あて", sender="学生課", received_at=NOW, body="本人向け", detail_ok=True,
        recipients_students=12, first_seen_at=NOW,
    )
    db.add_all([wide, few])
    db.flush()
    return wide, few


def test_messages_api_hides_small_audience_from_members(client: TestClient, db: Session, portal_env: Path) -> None:
    uid = _timetable(client, db)
    wide, few = _messages(db, portal_env)
    db.get(User, uid).is_admin = False
    db.flush()
    lst = client.get("/api/portal/messages").json()
    assert [m["title"] for m in lst] == ["全体あて"] and lst[0]["has_attachments"] and "visible" not in lst[0] or lst[0]["visible"] is None
    assert client.get(f"/api/portal/messages/{few.id}").status_code == 404
    detail = client.get(f"/api/portal/messages/{wide.id}").json()
    assert detail["body"] == "本文" and detail["attachments"][0]["available"]
    f = client.get(f"/api/portal/messages/{wide.id}/files/0")
    assert f.status_code == 200 and f.content == b"%PDF-1.4" and f.headers["content-type"] == "application/pdf"
    assert client.get(f"/api/portal/messages/{wide.id}/files/5").status_code == 404
    assert client.put(f"/api/admin/portal/messages/{few.id}/visibility", json={"visibility": "show"}).status_code == 403


def test_admin_sees_all_and_can_show_or_hide(client: TestClient, db: Session, portal_env: Path) -> None:
    uid = _timetable(client, db)
    wide, few = _messages(db, portal_env)
    assert db.get(User, uid).is_admin  # 最初に登録した人は運用者
    lst = client.get("/api/portal/messages").json()
    assert {m["title"]: m["visible"] for m in lst} == {"全体あて": True, "少人数あて": False}
    assert client.put(f"/api/admin/portal/messages/{few.id}/visibility", json={"visibility": "show"}).status_code == 204
    assert client.put(f"/api/admin/portal/messages/{wide.id}/visibility", json={"visibility": "hide"}).status_code == 204
    lst = client.get("/api/portal/messages").json()
    assert {m["title"]: m["visible"] for m in lst} == {"全体あて": False, "少人数あて": True}
    st = client.get("/api/admin/portal/status").json()
    assert st["enabled"] and st["messages_total"] == 2 and st["messages_visible"] == 1


def test_portal_api_requires_login(client: TestClient) -> None:
    assert client.get("/api/portal/messages").status_code == 401
    assert client.get("/api/portal/class-notices").status_code == 401


def test_client_raises_on_error_page() -> None:
    fake = FakePortal()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("prtlkkir.do"):
            return httpx.Response(200, text=H.ERROR_PAGE)
        return fake.handler(request)

    c = PortalClient("https://portal.example/Campusweb/", "uid", "pw", interval=0, transport=httpx.MockTransport(handler))
    c.login()
    with pytest.raises(PortalError):
        c.kkir_all(lambda r: True)


def test_portal_tls_allows_the_old_cipher_and_keeps_verification() -> None:
    from app.portal.client import portal_ssl_context

    ctx = portal_ssl_context()
    assert "AES256-SHA" in {c["name"] for c in ctx.get_ciphers()}
    assert ctx.verify_mode.name == "CERT_REQUIRED" and ctx.check_hostname


def test_old_messages_also_get_their_body(db: Session) -> None:
    want = ps.want_message_detail(db, NOW)
    old = parse.MessageRow(index=0, msg_id=1, kind="お知らせ", title="昔のお知らせ", sender="学生課",
                           received_at=NOW - timedelta(days=200), read=False)
    assert want(old)
    assert not want(parse.MessageRow(index=1, msg_id=2, kind="伝言", title="x", sender="y", received_at=NOW, read=False))


@pytest.mark.parametrize(("name", "data", "media"), [
    ("攻撃.html", b"<script>alert(1)</script>", None),
    ("図.svg", b'<svg onload="alert(1)"/>', None),
    ("偽装.pdf", b"<script>alert(1)</script>", None),
    ("写真.JPG", b"\xff\xd8\xff", "image/jpeg"),
    ("図.png", b"\x89PNG\r\n\x1a\n", "image/png"),
    ("資料.pdf", b"%PDF-1.4", "application/pdf"),
])
def test_添付の表示制限(client, db, portal_env, name, data, media):
    _timetable(client, db)
    wide, _ = _messages(db, portal_env)
    (portal_env / "portal" / name).write_bytes(data)
    wide.attachments_json = json.dumps([{"filename": name, "file": name}])
    db.flush()
    res = client.get(f"/api/portal/messages/{wide.id}/files/0")
    assert res.status_code == 200 and res.content == data
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["content-type"] == (media or "application/octet-stream")
    assert res.headers["content-disposition"].startswith("inline;" if media else "attachment;")
