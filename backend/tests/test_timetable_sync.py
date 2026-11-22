"""学部時間割の取り込み（jobs/timetable_sync.py と google_sheets.py）。Google には触らない。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.google_sheets import GoogleAuthError, GoogleError, SheetData, SheetsClient, year_from_title
from app.jobs import state
from app.jobs import timetable_sync as ts
from app.models import TimetableChange, TimetableRow

HEADER = [
    "学科", "講義コード", "時間割連番", "授業名", "時間割担当教員", "開講期間",
    "曜日時限", "設置\n学年", "キャンパス", "使用教室", "コース・\n履修制限", "更新日",
]
T0 = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)  # 日本時間 12:00


def row(code: str, seq: int, name: str, rooms: str, *, slot: str = "月３", period: str = "4Q",
        teachers: str = "先生") -> list[str]:
    return ["土木", code, str(seq), name, teachers, period, slot, "２年", "津田沼", rooms, "", ""]


def sheet(*rows: list[str], title: str = "令和８年度時間割_学部") -> SheetData:
    return SheetData(spreadsheet_title=title, sheet_title="学部", values=[HEADER, *rows])


def many(n: int, rooms: str = "39301") -> list[list[str]]:
    return [row(f"12{i:05d}", 1, f"科目{i}", rooms) for i in range(n)]


def run(db: Session, data: SheetData, now: datetime = T0, **kw) -> ts.SyncOutcome:
    return ts.sync_timetable(db, lambda: data, now, **kw)


def changes(db: Session) -> list[TimetableChange]:
    return list(db.execute(select(TimetableChange).order_by(TimetableChange.id)).scalars())


# ---- 初回・差分 ---------------------------------------------------------------


def test_first_import_creates_rows_without_changes(db: Session) -> None:
    out = run(db, sheet(row("1232026", 1, "水理学及び演習Ⅱ", "39302"), row("1232026", 2, "水理学及び演習Ⅱ", "39302", slot="月４")))
    assert out.status == "ok" and out.result.first_import
    rows = db.execute(select(TimetableRow)).scalars().all()
    assert {(r.code, r.seq) for r in rows} == {("1232026", 1), ("1232026", 2)}
    assert rows[0].year == 2026 and rows[0].rooms_kind == "single" and rows[0].weekday == "月"
    assert changes(db) == []  # 初回は「全部が追加」にしない


def test_room_change_is_recorded_with_readable_text(db: Session) -> None:
    run(db, sheet(row("1232026", 1, "水理学及び演習Ⅱ", "39302")))
    out = run(db, sheet(row("1232026", 1, "水理学及び演習Ⅱ", "39308")), T0 + timedelta(days=1))
    assert out.status == "ok" and out.result.changed == 1
    (c,) = changes(db)
    assert (c.code, c.field, c.old_value, c.new_value) == ("1232026", "rooms", "39号館302", "39号館308")
    assert c.notified_at is None
    assert db.execute(select(TimetableRow)).scalar_one().rooms_json.count("39308") == 1


def test_slot_period_teacher_changes(db: Session) -> None:
    run(db, sheet(row("1232026", 1, "水理学", "39302")))
    run(db, sheet(row("1232026", 1, "水理学", "39302", slot="火２", period="3Q", teachers="別の先生")), T0 + timedelta(days=1))
    assert sorted(c.field for c in changes(db)) == ["period", "slot", "teachers"]


def test_added_and_removed_rows(db: Session) -> None:
    run(db, sheet(row("1232026", 1, "水理学", "39302"), row("1232027", 1, "測量", "39301")))
    out = run(db, sheet(row("1232026", 1, "水理学", "39302"), row("1232099", 1, "新科目", "39305")), T0 + timedelta(days=1))
    assert (out.result.added, out.result.removed) == (1, 1)
    by_field = {c.field: c for c in changes(db)}
    assert by_field["added"].code == "1232099" and "新科目" in by_field["added"].new_value
    assert by_field["removed"].code == "1232027" and "測量" in by_field["removed"].old_value
    gone = db.execute(select(TimetableRow).where(TimetableRow.code == "1232027")).scalar_one()
    assert gone.is_active is False  # 消さずに残す


def test_removed_row_coming_back_is_an_addition(db: Session) -> None:
    run(db, sheet(row("1232026", 1, "水理学", "39302"), row("1232027", 1, "測量", "39301")))
    run(db, sheet(row("1232026", 1, "水理学", "39302")), T0 + timedelta(days=1))
    run(db, sheet(row("1232026", 1, "水理学", "39302"), row("1232027", 1, "測量", "39301")), T0 + timedelta(days=2))
    assert [c.field for c in changes(db)] == ["removed", "added"]
    assert db.execute(select(TimetableRow).where(TimetableRow.code == "1232027")).scalar_one().is_active


def test_unchanged_sheet_does_nothing(db: Session) -> None:
    data = sheet(row("1232026", 1, "水理学", "39302"))
    run(db, data)
    out = run(db, data, T0 + timedelta(days=1))
    assert out.status == "unchanged"
    assert state.get_dt(db, ts.LAST_OK_AT) == T0 + timedelta(days=1)  # 確認はしたので成功時刻は進む
    assert changes(db) == []


def test_only_update_label_change_is_not_a_change(db: Session) -> None:
    r = row("1232026", 1, "水理学", "39302")
    run(db, sheet(r))
    r2 = list(r)
    r2[11] = "11/1"
    out = run(db, sheet(r2), T0 + timedelta(days=1))
    assert out.status == "ok" and changes(db) == []  # 更新日の表示だけでは通知しない


def test_duplicate_code_and_seq_are_kept_apart(db: Session) -> None:
    run(db, sheet(row("1244017", 1, "ランドサーベイ", "2400A 39501", slot="月１"), row("1244017", 1, "ランドサーベイ", "2400A 39402", slot="月２")))
    assert db.execute(select(TimetableRow)).scalars().all().__len__() == 2


# ---- 安全装置 ------------------------------------------------------------------


def test_shrunk_sheet_is_refused(db: Session) -> None:
    run(db, sheet(*many(200)))
    out = run(db, sheet(*many(50)), T0 + timedelta(days=1))
    assert out.status == "failed" and "減った" in out.message
    assert db.execute(select(TimetableRow).where(TimetableRow.is_active.is_(False))).first() is None
    assert state.get_int(db, ts.FAIL_COUNT) == 1


def test_mass_change_is_applied_but_not_notified(db: Session) -> None:
    run(db, sheet(*many(200, "39301")))
    out = run(db, sheet(*many(200, "39302")), T0 + timedelta(days=1))
    assert out.status == "ok" and out.result.suspicious
    cs = changes(db)
    assert len(cs) == 200 and all(c.notified_at is not None for c in cs)  # 通知判定の対象外


def test_small_change_in_large_sheet_is_notifiable(db: Session) -> None:
    run(db, sheet(*many(200, "39301")))
    changed = many(200, "39301")
    changed[0][9] = "39305"
    out = run(db, sheet(*changed), T0 + timedelta(days=1))
    assert not out.result.suspicious
    (c,) = changes(db)
    assert c.notified_at is None


def test_broken_sheet_fails_without_touching_rows(db: Session) -> None:
    run(db, sheet(row("1232026", 1, "水理学", "39302")))
    bad = SheetData("令和８年度時間割_学部", "学部", [["学科", "講義コード"], ["土木", "1232026"]])
    out = run(db, bad, T0 + timedelta(days=1))
    assert out.status == "failed" and "使用教室" in out.message
    assert db.execute(select(TimetableRow)).scalar_one().rooms_kind == "single"


def test_year_comes_from_title_and_unreadable_title_fails(db: Session) -> None:
    out = run(db, sheet(row("1232026", 1, "水理学", "39302"), title="令和９年度時間割_学部"))
    assert out.result.year == 2027
    out = run(db, sheet(row("1232026", 1, "水理学", "39302"), title="時間割"), T0 + timedelta(days=1))
    assert out.status == "failed" and "年度" in out.message
    out = run(db, sheet(row("1232026", 1, "水理学", "39302"), title="時間割"), T0 + timedelta(days=2), fallback_year=2026)
    assert out.status == "ok"


@pytest.mark.parametrize(("title", "year"), [("令和８年度時間割_学部", 2026), ("令和7年度 時間割", 2025), ("2026年度時間割", 2026), ("時間割", None)])
def test_year_from_title(title: str, year: int | None) -> None:
    assert year_from_title(title) == year


# ---- いつ取るか・失敗時 ---------------------------------------------------------


def test_is_due_never_succeeded(db: Session) -> None:
    assert ts.is_due(db, T0 - timedelta(hours=5), 12, 0)  # 初回は時刻を待たずに取る


def test_is_due_daily_at_noon_jst(db: Session) -> None:
    run(db, sheet(row("1232026", 1, "水理学", "39302")), T0)  # 11/22 12:00 JST に成功
    assert not ts.is_due(db, T0 + timedelta(hours=10), 12, 0)  # 同じ日のうちは取らない
    next_morning = T0 + timedelta(hours=20)  # 11/23 07:00 JST
    assert not ts.is_due(db, next_morning, 12, 0)  # 時刻の前
    assert ts.is_due(db, T0 + timedelta(days=1), 12, 0)  # 11/23 12:00 JST
    assert ts.is_due(db, T0 + timedelta(days=1, minutes=40), 12, 0)  # 少し遅れても取る


def test_failure_backs_off_and_resets(db: Session) -> None:
    def boom() -> SheetData:
        raise GoogleError("Sheets API HTTP 503")

    out = ts.sync_timetable(db, boom, T0)
    assert out.status == "failed"
    assert not ts.is_due(db, T0 + timedelta(minutes=10), 12, 0)  # 再試行待ち
    assert ts.is_due(db, T0 + timedelta(minutes=31), 12, 0)  # 30 分後
    ts.sync_timetable(db, boom, T0 + timedelta(minutes=31))
    assert state.get_int(db, ts.FAIL_COUNT) == 2
    assert state.get_dt(db, ts.NEXT_RETRY_AT) == T0 + timedelta(minutes=31 + 60)  # 2 倍
    for i in range(10):  # 何度失敗しても 6 時間を超えない
        ts.sync_timetable(db, boom, T0 + timedelta(hours=10 + i))
    assert state.get_dt(db, ts.NEXT_RETRY_AT) - (T0 + timedelta(hours=19)) == timedelta(hours=6)
    run(db, sheet(row("1232026", 1, "水理学", "39302")), T0 + timedelta(days=1))
    assert state.get_int(db, ts.FAIL_COUNT) == 0 and state.get_value(db, ts.LAST_ERROR) is None


def test_auth_failure_stops_until_reauthorized(db: Session) -> None:
    def revoked() -> SheetData:
        raise GoogleAuthError("更新トークンが使えない（invalid_grant）")

    out = ts.sync_timetable(db, revoked, T0)
    assert out.status == "auth_invalid"
    assert not ts.is_due(db, T0 + timedelta(days=3), 12, 0)  # 再認可するまで取らない（毎回失敗して叩かない）


def test_run_job_does_nothing_when_not_due_and_commits_when_due(session_factory) -> None:
    data = sheet(row("1232026", 1, "水理学", "39302"))
    first = ts.run_timetable_job(session_factory, T0, fetch=lambda: data)
    assert first is not None and first.status == "ok"
    assert ts.run_timetable_job(session_factory, T0 + timedelta(hours=1), fetch=lambda: data) is None
    forced = ts.run_timetable_job(session_factory, T0 + timedelta(hours=1), fetch=lambda: data, force=True)
    assert forced is not None and forced.status == "ok"  # force は時刻とハッシュを飛ばして解析し直す
    with session_factory() as db:
        assert db.execute(select(TimetableRow)).scalars().all().__len__() == 1


# ---- Google のクライアント -------------------------------------------------------


def _client(handler) -> SheetsClient:
    return SheetsClient("cid", "secret", "refresh", http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_client_fetches_values_and_reuses_access_token() -> None:
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(f"{req.method} {req.url.host}{req.url.path}")
        if req.url.host == "oauth2.googleapis.com":
            assert b"refresh_token=refresh" in req.content
            return httpx.Response(200, json={"access_token": "AT", "expires_in": 3600})
        assert req.headers["Authorization"] == "Bearer AT"
        if "/values/" in req.url.path:
            assert req.url.params["valueRenderOption"] == "FORMATTED_VALUE"
            return httpx.Response(200, json={"values": [["学科"], ["土木"]]})
        return httpx.Response(200, json={"properties": {"title": "令和８年度時間割_学部"}, "sheets": [{"properties": {"sheetId": 123, "title": "学部"}}]})

    c = _client(handler)
    data = c.fetch("SHEETID", "123")
    assert (data.spreadsheet_title, data.sheet_title, data.values) == ("令和８年度時間割_学部", "学部", [["学科"], ["土木"]])
    assert sum(1 for x in calls if "oauth2" in x) == 1  # アクセストークンは 1 回だけ作る


def test_client_unknown_gid_and_first_sheet_default() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "AT", "expires_in": 3600})
        if "/values/" in req.url.path:
            return httpx.Response(200, json={})
        return httpx.Response(200, json={"properties": {"title": "t"}, "sheets": [{"properties": {"sheetId": 1, "title": "a"}}]})

    c = _client(handler)
    with pytest.raises(GoogleError, match="gid=999"):
        c.fetch("S", "999")
    assert c.fetch("S", "").values == []  # 値が空でも落ちない


@pytest.mark.parametrize(
    ("status", "body", "exc"),
    [(400, {"error": "invalid_grant"}, GoogleAuthError), (500, {}, GoogleError)],
)
def test_client_token_errors(status: int, body: dict, exc: type[Exception]) -> None:
    c = _client(lambda req: httpx.Response(status, json=body))
    with pytest.raises(exc) as info:
        c.fetch("S")
    assert "refresh" not in str(info.value)  # トークンの値をメッセージに入れない


def test_client_api_errors() -> None:
    def make(status: int):
        def handler(req: httpx.Request) -> httpx.Response:
            if req.url.host == "oauth2.googleapis.com":
                return httpx.Response(200, json={"access_token": "AT", "expires_in": 3600})
            return httpx.Response(status, json={})

        return handler

    with pytest.raises(GoogleAuthError):
        _client(make(403)).fetch("S")
    with pytest.raises(GoogleError, match="429"):
        _client(make(429)).fetch("S")


def test_client_network_error_is_google_error() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(GoogleError, match="接続できない"):
        _client(handler).fetch("S")
