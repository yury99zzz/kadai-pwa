"""教室が分かれる授業で、自分の教室を選ぶ。"""

from __future__ import annotations

from sqlalchemy.orm import Session
from fastapi.testclient import TestClient

from test_timetable_week import _reset, client, course, get, r, setup  # noqa: F401  同じ下ごしらえを使う

ROOMS = "53101 53102"
BOTH = "53号館101 または 53号館102"


def _one(client: TestClient) -> dict:
    return next(c for day in get(client, quarter=4)["cells"] for cell in day for c in cell)


def test_選んだ教室が時間割とコース一覧に出て_取り消すと戻る(client: TestClient, db: Session) -> None:
    setup(client, db, [r("1232026", 1, "実験", "月３", ROOMS)], [course(1, "実験(4Q)", "nu085-1-2026-1232026", quarter=4)])
    before = _one(client)
    assert (before["rooms"], before["certain"], before["options"]) == (BOTH, False, ["53号館101", "53号館102"])

    res = client.put("/api/courses/1/room", json={"options": BOTH, "room": "53号館102"})
    assert res.status_code == 204, res.text
    after = _one(client)
    assert (after["rooms"], after["certain"], after["options"]) == ("53号館102", True, ["53号館101", "53号館102"])
    slot = client.get("/api/courses").json()[0]["timetable"][0]
    assert (slot["rooms"], slot["options"]) == ("53号館102", ["53号館101", "53号館102"])

    assert client.put("/api/courses/1/room", json={"options": BOTH, "room": None}).status_code == 204
    assert _one(client)["rooms"] == BOTH


def test_候補にない教室や受講していないコースは選べない(client: TestClient, db: Session) -> None:
    setup(client, db, [r("1232026", 1, "実験", "月３", ROOMS)], [course(1, "実験(4Q)", "nu085-1-2026-1232026", quarter=4)])
    assert client.put("/api/courses/1/room", json={"options": BOTH, "room": "1号館1"}).status_code == 400
    assert client.put("/api/courses/99/room", json={"options": BOTH, "room": "53号館101"}).status_code == 404
