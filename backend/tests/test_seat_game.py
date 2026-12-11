"""席決めゲーム（spec「席決めページ」）。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import seat_game
from app.seat_game import ROSTER, SeatError, SeatGame, judge


def test_judge_confirms_unique_picks_and_collects_clashes():
    confirmed, clashes = judge({0: 1, 1: 2, 2: 2, 3: 5, 4: 2})
    assert confirmed == {0: 1, 3: 5}
    assert clashes == {2: [1, 2, 4]}
    assert judge({}) == ({}, {})


def test_roster_is_the_13_fixed_members():
    g = SeatGame()
    assert len(ROSTER) == 13 and g.seats == 13
    v = g.view()
    assert [p["name"] for p in v["players"]][:3] == ["そういち", "はるき", "きいち"]
    assert v["me"] is None and v["free"] == list(range(1, 14))


def make(names=("あ", "い", "う")):
    g = SeatGame(list(names))
    return g, [g.claim(i) for i in range(len(names))]


def test_waits_for_everyone_including_people_who_have_not_opened_it_yet():
    g = SeatGame(["あ", "い", "う"])
    a, b = g.claim(0), g.claim(1)
    g.pick(a, 1, True)
    g.pick(b, 2, True)
    v = g.view(a)
    assert v["round"] == 1 and v["last_result"] is None  # 「う」がまだ来ていない
    assert [p["joined"] for p in v["players"]] == [True, True, False]
    assert "pick" not in v["players"][1]  # 他人の番号は判定まで見えない
    c = g.claim(2)
    g.pick(c, 3, True)
    assert g.view(c)["phase"] == "done"


def test_clash_then_the_clashed_seat_cannot_be_picked_again():
    g, (a, b, c) = make()
    g.pick(a, 1, True)
    g.pick(b, 1, True)
    g.pick(c, 3, True)
    v = g.view(a)
    assert v["round"] == 2 and v["free"] == [1, 2]
    assert v["last_result"]["clashes"] == [{"seat": 1, "names": ["あ", "い"]}]
    assert v["me"]["allowed"] == [2] and v["me"]["tried"] == [1]
    with pytest.raises(SeatError, match="もう選べません"):
        g.pick(a, 1, False)
    # 2人とも 2 しか選べない → かぶる → 選べる席がなくなったので記録を消して選び直し
    g.pick(a, 2, True)
    g.pick(b, 2, True)
    v = g.view(a)
    assert v["round"] == 3 and v["me"]["tried"] == [] and v["me"]["allowed"] == [1, 2]
    g.pick(a, 1, True)
    g.pick(b, 2, True)
    v = g.view(a)
    assert v["phase"] == "done"
    assert sorted((p["name"], p["seat"]) for p in v["players"]) == [("あ", 1), ("い", 2), ("う", 3)]


def test_tried_seats_are_per_person():
    g, (a, b, c, d) = make(("あ", "い", "う", "え"))
    for t in (a, b, c, d):
        g.pick(t, 1, True)  # 全員 1 でかぶり
    g.pick(a, 2, True)
    g.pick(b, 2, True)
    g.pick(c, 3, True)
    g.pick(d, 4, True)
    v = g.view(a)
    assert v["free"] == [1, 2] and v["me"]["tried"] == []
    assert v["me"]["allowed"] == [1, 2]  # 1 も 2 も試した → 記録を消す
    assert g.view(c)["me"]["seat"] == 3


def test_cancel_ready_and_invalid_picks():
    g, (a, b) = make(("あ", "い"))
    g.pick(a, 1, True)
    g.pick(a, 1, False)  # レディの取り消し
    g.pick(b, 2, True)
    assert g.view(a)["round"] == 1
    with pytest.raises(SeatError):
        g.pick(a, 9, True)
    with pytest.raises(SeatError):
        g.pick(a, "1", True)
    g.pick(a, None, True)  # 番号なしではレディにならない
    assert g.view(a)["me"]["ready"] is False
    with pytest.raises(SeatError) as e:
        g.pick("wrong", 1, True)
    assert e.value.status == 403


def test_names_are_claimed_once_and_can_be_taken_over_or_released():
    g = SeatGame(["あ", "い"])
    t = g.claim(0)
    with pytest.raises(SeatError) as e:
        g.claim(0)
    assert e.value.status == 409
    with pytest.raises(SeatError):
        g.claim(5)
    g.pick(t, 1, False)
    t2 = g.claim(0, takeover=True)  # 端末を変えた本人
    with pytest.raises(SeatError):
        g.pick(t, 1, True)  # 前の端末はもう使えない
    assert g.view(t2)["me"]["pick"] == 1
    g.release(t2)
    assert g.view()["players"][0]["joined"] is False
    g.claim(0)


def test_reset_only_after_done_and_keeps_names():
    g, (a, b) = make(("あ", "い"))
    with pytest.raises(SeatError):
        g.reset(a)
    g.pick(a, 1, True)
    g.pick(b, 2, True)
    assert g.view(a)["phase"] == "done"
    with pytest.raises(SeatError):
        g.release(a)  # 席が決まったあとは外せない
    g.reset(b)
    v = g.view(a)
    assert v["phase"] == "playing" and v["round"] == 1 and v["me"]["seat"] is None
    assert all(p["joined"] for p in v["players"])


def test_api_flow_without_login(monkeypatch):
    from app.api import seat as seat_api
    from app.main import app
    monkeypatch.setattr(seat_game, "game", SeatGame(["あ", "い"]))
    seat_api.seat_limiter.reset()
    client = TestClient(app)
    got = client.get("/api/seat/game")
    assert got.status_code == 200 and got.headers["cache-control"] == "no-store"
    assert got.json()["me"] is None
    ta = client.post("/api/seat/claim", json={"player_id": 0}).json()["token"]
    assert client.post("/api/seat/claim", json={"player_id": 0}).status_code == 409
    tb = client.post("/api/seat/claim", json={"player_id": 1}).json()["token"]
    client.post("/api/seat/pick", headers={"X-Seat-Token": ta}, json={"seat": 1, "ready": True})
    v = client.post("/api/seat/pick", headers={"X-Seat-Token": tb}, json={"seat": 2, "ready": True}).json()
    assert v["phase"] == "done" and v["me"]["seat"] == 2
    assert client.post("/api/seat/pick", json={"seat": 1, "ready": True}).status_code == 403


def test_api_rate_limits_claims(monkeypatch):
    from app.api import seat as seat_api
    from app.main import app
    from app.security import RateLimiter
    monkeypatch.setattr(seat_game, "game", SeatGame(["あ", "い", "う"]))
    monkeypatch.setattr(seat_api, "seat_limiter", RateLimiter(max_calls=2, window_sec=60))
    client = TestClient(app)
    codes = [client.post("/api/seat/claim", json={"player_id": i}).status_code for i in range(3)]
    assert codes == [200, 200, 429]
