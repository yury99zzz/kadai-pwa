"""席決めゲーム（spec「席決めページ」）。"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import seat_game
from app.seat_game import SeatError, SeatStore, judge, layout

NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)


def test_judge_unique_clash_and_chip():
    assert judge({0: 1, 1: 2, 2: 2, 3: 5}) == ({0: 1, 3: 5}, {2: [1, 2]})
    # かぶった中で強気が1人だけ → その人が取る。残りはやり直し
    assert judge({0: 2, 1: 2, 2: 2}, {1: True}) == ({1: 2}, {2: [0, 2]})
    # 強気が2人以上 → 全員やり直し
    assert judge({0: 2, 1: 2}, {0: True, 1: True}) == ({}, {2: [0, 1]})
    assert judge({0: 3}, {0: True}) == ({0: 3}, {})


def test_layout_two_rows_facing():
    assert layout(13) == (list(range(1, 8)), list(range(8, 14)))
    assert layout(4) == ([1, 2], [3, 4])


def room(n=3, store=None):
    s = store or SeatStore(rng=random.Random(0))
    r, host = s.create(n, "あ", now=NOW)
    toks = [host.token] + [s.join(r.code, r.key, n_, now=NOW).token for n_ in ["い", "う", "え", "お"][: n - 1]]
    return s, r, toks


def pick(s, r, t, seat, chip=False, ready=True):
    s.pick(r.code, r.key, t, seat, chip, ready, now=NOW)


def view(s, r, t=None, now=NOW):
    return s.view(r.code, r.key, t, now=now)


def test_room_needs_the_key_and_starts_when_full():
    s = SeatStore()
    r, a = s.create(3, "あ", now=NOW)
    with pytest.raises(SeatError) as e:
        s.view(r.code, "wrong", now=NOW)
    assert e.value.status == 404
    with pytest.raises(SeatError):
        s.join(r.code, "", "い", now=NOW)
    s.join(r.code, r.key, "い", now=NOW)
    assert view(s, r)["phase"] == "lobby"
    with pytest.raises(SeatError) as e:
        s.join(r.code, r.key, "い", now=NOW)
    assert e.value.status == 409
    s.join(r.code, r.key, "う", now=NOW)
    v = view(s, r, a.token)
    assert v["phase"] == "playing" and v["me"]["name"] == "あ" and v["size"] == 3


def test_start_now_with_fewer_people_and_leave_in_lobby():
    s = SeatStore()
    r, a = s.create(13, "あ", now=NOW)
    b = s.join(r.code, r.key, "い", now=NOW)
    c = s.join(r.code, r.key, "う", now=NOW)
    s.leave(r.code, r.key, c.token, now=NOW)
    s.start_now(r.code, r.key, b.token, now=NOW)
    v = view(s, r, a.token)
    assert v["phase"] == "playing" and v["size"] == 2 and v["free"] == [1, 2]
    with pytest.raises(SeatError):
        s.join(r.code, r.key, "遅刻", now=NOW)


def test_takeover_keeps_state_and_drops_old_device():
    s, r, (a, b) = room(2)
    pick(s, r, a, 1, ready=False)
    new = s.join(r.code, r.key, "あ", takeover=True, now=NOW).token
    assert view(s, r, a)["me"] is None
    assert view(s, r, new)["me"]["pick"] == 1


def test_picks_and_chips_are_hidden_until_judged_then_everything_is_public():
    s, r, (a, b, c) = room(3)
    pick(s, r, a, 1, chip=True)
    v = view(s, r, b)
    assert v["players"][0]["ready"] is True and "pick" not in v["players"][0] and v["players"][0]["chips"] == 1
    pick(s, r, b, 1)
    pick(s, r, c, 1)
    v = view(s, r, b)
    h = v["history"][0]["picks"]
    assert {(p["id"], p["seat"], p["chip"], p["result"]) for p in h} == {(0, 1, True, "win"), (1, 1, False, "lose"), (2, 1, False, "lose")}
    assert v["players"][0]["seat"] == 1 and v["players"][0]["chips"] == 0
    assert v["players"][1]["banned"] == [] and v["round"] == 2  # 空き2つ → 禁止は解ける


def test_two_chips_on_the_same_seat_both_lose_and_are_spent():
    s, r, (a, b, c) = room(3)
    pick(s, r, a, 1, chip=True)
    pick(s, r, b, 1, chip=True)
    pick(s, r, c, 1)
    v = view(s, r, a)
    assert {p["result"] for p in v["history"][0]["picks"]} == {"clash"}
    assert [p["chips"] for p in v["players"]] == [0, 0, 1]
    with pytest.raises(SeatError, match="残っていません"):
        pick(s, r, a, 2, chip=True)


def test_clashed_seat_is_banned_while_two_or_more_choices_remain():
    s, r, toks = room(4)
    pick(s, r, toks[0], 1)
    pick(s, r, toks[1], 1)
    pick(s, r, toks[2], 2)
    pick(s, r, toks[3], 2)
    v = view(s, r, toks[0])
    assert v["free"] == [1, 2, 3, 4] and v["me"]["allowed"] == [2, 3, 4]
    assert v["players"][0]["banned"] == [1] and v["players"][2]["banned"] == [2]  # 他人の禁止も見える
    with pytest.raises(SeatError, match="もう選べません"):
        pick(s, r, toks[0], 1)
    pick(s, r, toks[0], 3)
    pick(s, r, toks[1], 4)
    pick(s, r, toks[2], 1)
    pick(s, r, toks[3], 1)
    # 1 でかぶった2人：空きは 1,2 → 1 を禁止すると選べるのが1つ → 禁止を解く
    v = view(s, r, toks[2])
    assert v["free"] == [1, 2] and v["me"]["allowed"] == [1, 2] and v["players"][2]["banned"] == []


def test_two_people_never_forced_into_a_certain_clash():
    s, r, (a, b) = room(2)
    for _ in range(5):
        pick(s, r, a, 1)
        pick(s, r, b, 1)
        assert view(s, r, a)["me"]["allowed"] == [1, 2]


def test_timer_starts_when_half_are_ready_and_auto_picks():
    s, r, (a, b, c) = room(3)
    pick(s, r, a, 1)
    assert view(s, r)["seconds_left"] is None  # 3人中1人
    pick(s, r, b, 2)
    assert view(s, r)["seconds_left"] == 60
    assert view(s, r, now=NOW + timedelta(seconds=59))["seconds_left"] == 1
    pick(s, r, c, 3, ready=False)  # 選んだがレディを押していない
    v = view(s, r, a, now=NOW + timedelta(seconds=61))
    assert v["phase"] == "done"
    assert {p["id"]: p["auto"] for p in v["history"][0]["picks"]} == {0: False, 1: False, 2: True}
    assert v["players"][2]["seat"] == 3  # 選んでいた番号のまま


def test_timer_picks_an_allowed_seat_for_people_who_chose_nothing():
    s, r, toks = room(4)
    for t in toks:
        pick(s, r, t, 1)  # 全員 1 でかぶり
    pick(s, r, toks[0], 2)
    pick(s, r, toks[1], 3)
    v = view(s, r, toks[2], now=NOW + timedelta(seconds=61))
    picks = {p["id"]: p for p in v["history"][1]["picks"]}
    assert picks[2]["auto"] and picks[2]["seat"] != 1 and picks[3]["seat"] != 1


def test_reset_keeps_previous_result():
    s, r, (a, b) = room(2)
    with pytest.raises(SeatError):
        s.reset(r.code, r.key, a, now=NOW)
    pick(s, r, a, 1, chip=True)
    pick(s, r, b, 2)
    s.reset(r.code, r.key, b, now=NOW)
    v = view(s, r, a)
    assert v["phase"] == "playing" and v["history"] == [] and v["me"]["chips"] == 1
    assert v["prev_final"] == [{"name": "あ", "seat": 1}, {"name": "い", "seat": 2}]


def test_state_survives_restart(tmp_path):
    path = str(tmp_path / "seat.json")
    s, r, (a, b) = room(2, SeatStore(path=path))
    pick(s, r, a, 1, chip=True)
    s2 = SeatStore(path=path)
    v = s2.view(r.code, r.key, a, now=NOW)
    assert v["me"]["pick"] == 1 and v["me"]["chip"] is True and v["players"][1]["ready"] is False
    s2.pick(r.code, r.key, b, 2, False, True, now=NOW)
    assert s2.view(r.code, r.key, a, now=NOW)["phase"] == "done"
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    assert SeatStore(path=str(tmp_path / "broken.json")).rooms == {}


def test_validation_and_expiry(monkeypatch):
    s = SeatStore()
    for size in (1, 41, "3"):
        with pytest.raises(SeatError):
            s.create(size, "あ", now=NOW)
    with pytest.raises(SeatError):
        s.create(3, "   ", now=NOW)
    with pytest.raises(SeatError):
        s.create(3, "あ" * 13, now=NOW)
    r, a = s.create(2, "あ", now=NOW)
    with pytest.raises(SeatError) as e:
        s.view(r.code, r.key, now=NOW + seat_game.ROOM_TTL + timedelta(minutes=1))
    assert e.value.status == 404
    monkeypatch.setattr(seat_game, "MAX_ROOMS", 1)
    s.create(2, "x", now=NOW)
    with pytest.raises(SeatError):
        s.create(2, "y", now=NOW)


def test_random_games_always_finish():
    for seed in range(200):
        rnd = random.Random(seed)
        s, r, toks = room(5, SeatStore(rng=rnd))
        while view(s, r)["phase"] == "playing":
            assert view(s, r)["round"] < 100
            for t in toks:
                me = view(s, r, t)["me"]
                if me["seat"] is None:
                    s.pick(r.code, r.key, t, rnd.choice(me["allowed"]), me["chips"] > 0 and rnd.random() < .3, True, now=NOW)
        assert sorted(p["seat"] for p in view(s, r)["players"]) == [1, 2, 3, 4, 5]


def test_api_flow_without_login(monkeypatch):
    from app.api import seat as seat_api
    from app.main import app
    monkeypatch.setattr(seat_api, "store", SeatStore())
    seat_api.seat_limiter.reset()
    c = TestClient(app)
    d = c.post("/api/seat/rooms", json={"size": 2, "name": "幹事"}).json()
    code, key = d["code"], d["key"]
    assert c.get(f"/api/seat/rooms/{code}", headers={"X-Seat-Key": "x"}).status_code == 404
    k = {"X-Seat-Key": key}
    assert c.post(f"/api/seat/rooms/{code}/join", headers=k, json={"name": "幹事"}).status_code == 409
    g = c.post(f"/api/seat/rooms/{code}/join", headers=k, json={"name": "<b>友</b>"}).json()
    assert g["state"]["phase"] == "playing"
    h = {**k, "X-Seat-Token": d["token"]}
    c.post(f"/api/seat/rooms/{code}/pick", headers=h, json={"seat": 1, "chip": True, "ready": True})
    v = c.post(f"/api/seat/rooms/{code}/pick", headers={**k, "X-Seat-Token": g["token"]}, json={"seat": 2, "ready": True}).json()
    assert v["phase"] == "done"
    got = c.get(f"/api/seat/rooms/{code}", headers=h)
    assert got.headers["cache-control"] == "no-store" and got.json()["me"]["seat"] == 1
    assert c.post(f"/api/seat/rooms/{code}/reset", headers=k).status_code == 403


def test_api_rate_limits_room_creation(monkeypatch):
    from app.api import seat as seat_api
    from app.main import app
    from app.security import RateLimiter
    monkeypatch.setattr(seat_api, "store", SeatStore())
    monkeypatch.setattr(seat_api, "seat_limiter", RateLimiter(max_calls=2, window_sec=60))
    c = TestClient(app)
    assert [c.post("/api/seat/rooms", json={"size": 3, "name": "a"}).status_code for _ in range(3)] == [200, 200, 429]
