"""席決めゲーム（spec「席決めページ」）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import seat_game
from app.seat_game import SeatError, SeatStore, judge

NOW = datetime(2026, 12, 11, 10, tzinfo=timezone.utc)


def test_judge_confirms_unique_picks_and_collects_clashes():
    confirmed, clashes = judge({"a": 1, "b": 2, "c": 2, "d": 5, "e": 2})
    assert confirmed == {"a": 1, "d": 5}
    assert clashes == {2: ["b", "c", "e"]}
    assert judge({}) == ({}, {})


def make(n=3, seats=None):
    s = SeatStore()
    room, host = s.create(seats or n, "幹事", now=NOW)
    others = [s.join(room.code, f"人{i}", now=NOW)[1] for i in range(n - 1)]
    return s, room, [host, *others]


def test_round_waits_for_everyone_then_judges_and_hides_picks_until_then():
    s, room, (a, b, c) = make(3)
    s.start(room.code, a.token, now=NOW)
    s.pick(room.code, a.token, 1, True, now=NOW)
    s.pick(room.code, b.token, 1, True, now=NOW)
    v = s.view(room.code, c.token, now=NOW)
    assert v["round"] == 1 and v["last_result"] is None
    assert [p["ready"] for p in v["players"]] == [True, True, False]
    assert "pick" not in v["players"][0]  # 他人の選んだ番号はレディ前に見えない
    s.pick(room.code, c.token, 3, True, now=NOW)
    v = s.view(room.code, c.token, now=NOW)
    assert v["round"] == 2 and v["me"]["seat"] == 3
    clash = v["last_result"]["clashes"]
    assert len(clash) == 1 and clash[0]["seat"] == 1 and set(clash[0]["names"]) == {"幹事", "人0"}
    assert {p["name"] for p in v["last_result"]["picks"]} == {"幹事", "人0", "人1"}
    assert v["free"] == [1, 2]
    # 残りの2人だけで次のターン。かぶらなければ全員決定
    s.pick(room.code, a.token, 2, True, now=NOW)
    s.pick(room.code, b.token, 1, True, now=NOW)
    v = s.view(room.code, a.token, now=NOW)
    assert v["phase"] == "done"
    assert sorted((p["name"], p["seat"]) for p in v["players"]) == [("人0", 1), ("人1", 3), ("幹事", 2)]


def test_last_person_gets_the_last_seat_automatically():
    s, room, (a, b, c) = make(3)
    s.start(room.code, a.token, now=NOW)
    for p, seat in ((a, 1), (b, 2), (c, 2)):
        s.pick(room.code, p.token, seat, True, now=NOW)
    s.pick(room.code, b.token, 2, True, now=NOW)
    s.pick(room.code, c.token, 3, True, now=NOW)
    assert s.view(room.code, a.token, now=NOW)["phase"] == "done"
    # 3人とも 1 を選んで全員かぶり → 2人以上残れば次のターン
    s2, room2, ps = make(3)
    s2.start(room2.code, ps[0].token, now=NOW)
    for p in ps:
        s2.pick(room2.code, p.token, 1, True, now=NOW)
    v = s2.view(room2.code, ps[0].token, now=NOW)
    assert v["round"] == 2 and v["free"] == [1, 2, 3] and v["phase"] == "playing"


def test_extra_seats_and_one_remaining_player_with_several_free_seats_keeps_playing():
    s, room, (a, b) = make(2, seats=4)
    s.start(room.code, a.token, now=NOW)
    s.pick(room.code, a.token, 1, True, now=NOW)
    s.pick(room.code, b.token, 1, True, now=NOW)
    s.pick(room.code, a.token, 2, True, now=NOW)
    s.pick(room.code, b.token, 3, True, now=NOW)
    v = s.view(room.code, a.token, now=NOW)
    assert v["phase"] == "done" and v["free"] == [1, 4]


def test_cancel_ready_and_invalid_picks():
    s, room, (a, b) = make(2)
    s.start(room.code, a.token, now=NOW)
    s.pick(room.code, a.token, 1, True, now=NOW)
    s.pick(room.code, a.token, 1, False, now=NOW)  # レディの取り消し
    s.pick(room.code, b.token, 2, True, now=NOW)
    assert s.view(room.code, a.token, now=NOW)["round"] == 1
    with pytest.raises(SeatError):
        s.pick(room.code, a.token, 9, True, now=NOW)
    with pytest.raises(SeatError):
        s.pick(room.code, a.token, "1", True, now=NOW)
    s.pick(room.code, a.token, None, True, now=NOW)  # 番号なしではレディにならない
    assert s.view(room.code, a.token, now=NOW)["me"]["ready"] is False


def test_permissions_capacity_and_joining_rules():
    s, room, (a, b) = make(2)
    with pytest.raises(SeatError):
        s.join(room.code, "3人目", now=NOW)  # 席の数まで
    with pytest.raises(SeatError):
        s.start(room.code, b.token, now=NOW)  # 開始は作った人だけ
    with pytest.raises(SeatError):
        s.view(room.code, "wrong", now=NOW)
    with pytest.raises(SeatError):
        s.create(1, "x", now=NOW)
    with pytest.raises(SeatError):
        s.create(13, "   ", now=NOW)
    s.start(room.code, a.token, now=NOW)
    with pytest.raises(SeatError):
        s.join(room.code, "遅刻", now=NOW)


def test_host_can_remove_a_stalled_player_and_the_round_then_judges():
    s, room, (a, b, c) = make(3)
    s.start(room.code, a.token, now=NOW)
    s.pick(room.code, a.token, 1, True, now=NOW)
    s.pick(room.code, b.token, 2, True, now=NOW)
    with pytest.raises(SeatError):
        s.kick(room.code, b.token, c.id, now=NOW)
    s.kick(room.code, a.token, c.id, now=NOW)
    v = s.view(room.code, a.token, now=NOW)
    assert v["phase"] == "done" and len(v["players"]) == 2


def test_reset_and_expiry():
    s, room, (a, b) = make(2)
    s.start(room.code, a.token, now=NOW)
    s.reset(room.code, a.token, now=NOW)
    assert s.view(room.code, b.token, now=NOW)["phase"] == "lobby"
    with pytest.raises(SeatError) as e:
        s.view(room.code, a.token, now=NOW + seat_game.ROOM_TTL + timedelta(minutes=1))
    assert e.value.status == 404


def test_room_limit(monkeypatch):
    monkeypatch.setattr(seat_game, "MAX_ROOMS", 2)
    s = SeatStore()
    s.create(3, "a", now=NOW)
    s.create(3, "b", now=NOW)
    with pytest.raises(SeatError):
        s.create(3, "c", now=NOW)


def test_api_flow_without_login(monkeypatch):
    from app.main import app
    from app.api import seat as seat_api
    monkeypatch.setattr(seat_api, "store", SeatStore())
    seat_api.seat_limiter.reset()
    client = TestClient(app)
    if True:
        r = client.post("/api/seat/rooms", json={"seats": 2, "name": "幹事"})
        assert r.status_code == 200
        code, host = r.json()["code"], r.json()["token"]
        guest = client.post(f"/api/seat/rooms/{code.lower()}/join", json={"name": "<b>友</b>"}).json()["token"]
        h = {"X-Seat-Token": host}
        assert client.post(f"/api/seat/rooms/{code}/start", headers={"X-Seat-Token": guest}).status_code == 403
        assert client.post(f"/api/seat/rooms/{code}/start", headers=h).json()["phase"] == "playing"
        client.post(f"/api/seat/rooms/{code}/pick", headers=h, json={"seat": 1, "ready": True})
        v = client.post(f"/api/seat/rooms/{code}/pick", headers={"X-Seat-Token": guest}, json={"seat": 2, "ready": True}).json()
        assert v["phase"] == "done"
        got = client.get(f"/api/seat/rooms/{code}", headers=h)
        assert got.headers["cache-control"] == "no-store"
        assert client.get(f"/api/seat/rooms/{code}").status_code == 403
        assert client.get("/api/seat/rooms/NOPE99", headers=h).status_code == 404


def test_api_rate_limits_room_creation(monkeypatch):
    from app.main import app
    from app.api import seat as seat_api
    from app.security import RateLimiter
    monkeypatch.setattr(seat_api, "store", SeatStore())
    monkeypatch.setattr(seat_api, "seat_limiter", RateLimiter(max_calls=2, window_sec=60))
    client = TestClient(app)
    codes = [client.post("/api/seat/rooms", json={"seats": 3, "name": "a"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
