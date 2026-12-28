"""Canvas クライアント（spec「Canvas連携仕様」）。HTTP は httpx のモックで差し替える。"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from app.canvas.client import (
    CanvasAuthError,
    CanvasForbidden,
    CanvasNotFound,
    CanvasClient,
    CanvasError,
    CanvasRateLimited,
    make_assignment_id,
    next_link,
    parse_dt,
)


def _client(handler: httpx.MockTransport) -> CanvasClient:
    return CanvasClient(
        "https://nu.instructure.com",
        "dummy-token",
        client=httpx.AsyncClient(transport=handler),
    )


def test_next_link() -> None:
    header = (
        '<https://x/api/v1/planner/items?page=1>; rel="current",'
        '<https://x/api/v1/planner/items?page=2>; rel="next",'
        '<https://x/api/v1/planner/items?page=1>; rel="first"'
    )
    assert next_link(header) == "https://x/api/v1/planner/items?page=2"
    assert next_link(None) is None
    assert next_link('<https://x?page=1>; rel="last"') is None


def test_parse_dt() -> None:
    assert parse_dt("2026-09-28T14:59:59Z") == datetime(2026, 9, 28, 14, 59, 59, tzinfo=timezone.utc)
    assert parse_dt(None) is None
    assert parse_dt("こわれた値") is None


def test_make_assignment_id() -> None:
    # quiz と assignment で Canvas のIDが衝突しても別物になる
    assert make_assignment_id("assignment", 100) != make_assignment_id("quiz", 100)
    assert make_assignment_id("quiz", 51648) == "quiz:51648"


def _planner_entry(**over: object) -> dict:
    entry = {
        "plannable_type": "assignment",
        "plannable_id": 162549,
        "course_id": 108166,
        "html_url": "/courses/108166/assignments/162549",
        "plannable_date": "2026-09-28T14:59:59Z",
        "submissions": {"submitted": False},
        "plannable": {
            "id": 162549,
            "title": "課題No.1",
            "due_at": "2026-09-28T14:59:59Z",
            "updated_at": "2026-09-01T00:00:00Z",
        },
    }
    entry.update(over)
    return entry


def test_planner_の取得と項目の整形() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Authorization"] == "Bearer dummy-token"
        return httpx.Response(200, json=[_planner_entry()])

    async def run() -> None:
        async with _client(httpx.MockTransport(handler)) as client:
            items = await client.fetch_planner_items()
        assert len(items) == 1
        item = items[0]
        assert item.assignment_id == "assignment:162549"
        assert item.course_id == 108166
        assert item.title == "課題No.1"
        assert item.due_at == datetime(2026, 9, 28, 14, 59, 59, tzinfo=timezone.utc)
        # 相対パスが絶対URLになっている
        assert item.html_url == "https://nu.instructure.com/courses/108166/assignments/162549"
        assert item.submitted is False

    asyncio.run(run())


def test_締切のない種類は捨てる() -> None:
    entries = [
        _planner_entry(),
        # announcement は due_at を持たないので対象外
        _planner_entry(plannable_type="announcement", plannable_id=90174),
        # course_id がないものも捨てる
        _planner_entry(course_id=None, plannable_id=1),
    ]

    async def run() -> None:
        async with _client(
            httpx.MockTransport(lambda _r: httpx.Response(200, json=entries))
        ) as client:
            items = await client.fetch_planner_items()
        assert [i.assignment_id for i in items] == ["assignment:162549"]

    asyncio.run(run())


def test_ページ送りを追う() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "page=2" in str(request.url):
            return httpx.Response(200, json=[_planner_entry(plannable_id=2)])
        return httpx.Response(
            200,
            json=[_planner_entry(plannable_id=1)],
            headers={"Link": '<https://nu.instructure.com/api/v1/planner/items?page=2>; rel="next"'},
        )

    async def run() -> None:
        async with _client(httpx.MockTransport(handler)) as client:
            items = await client.fetch_planner_items()
        assert [i.canvas_id for i in items] == [1, 2]
        assert len(calls) == 2

    asyncio.run(run())


def test_通常の同時通信は10本まで() -> None:
    """通常取得は10本まで。残り1枠は優先操作用。"""
    in_flight = 0
    max_in_flight = 0

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        return httpx.Response(200, json=[])

    async def run() -> None:
        async with _client(httpx.MockTransport(handler)) as client:
            await asyncio.gather(*(client.fetch_planner_items() for _ in range(15)))
        assert max_in_flight == 10

    asyncio.run(run())


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (401, "Unauthorized", CanvasAuthError),
        (401, '{"errors":[{"message":"Invalid access token."}]}', CanvasAuthError),
        # 権限がない時も Canvas は 401 を返す。トークン無効と取り違えない
        (401, '{"status":"unauthorized","errors":[{"message":"user not authorized to perform that action"}]}', CanvasForbidden),
        (401, '{"status":"unauthorized","message":"Cannot view questions due to quiz settings"}', CanvasForbidden),
        (429, "Too Many Requests", CanvasRateLimited),
        (403, "403 Forbidden (Rate Limit Exceeded)", CanvasRateLimited),
        (403, "権限がない", CanvasError),
        (404, '{"errors":[{"message":"The specified resource does not exist."}]}', CanvasNotFound),
        (500, "Internal Server Error", CanvasError),
    ],
)
def test_エラーの種類を見分ける(status: int, body: str, expected: type[Exception]) -> None:
    async def run() -> None:
        async with _client(
            httpx.MockTransport(lambda _r: httpx.Response(status, text=body))
        ) as client:
            with pytest.raises(expected):
                await client.fetch_planner_items()

    asyncio.run(run())


@pytest.mark.parametrize("classic", [True, False])
def test_小テストの条件一覧のページ送り(classic: bool) -> None:
    calls = []

    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.params.get("page") == "2":
            return httpx.Response(200, json=[{"id": 2}])
        link = f'<https://nu.instructure.com{request.url.path}?page=2>; rel="next"'
        return httpx.Response(200, headers={"Link": link}, json=[{"id": 1}])

    client = _client(httpx.MockTransport(handle))
    assignments, quizzes = asyncio.run(client.fetch_quiz_conditions(10, classic))
    assert assignments == [{"id": 1}, {"id": 2}]
    assert quizzes == (assignments if classic else [])
    assert calls == ["/api/v1/courses/10/assignments"] * 2 + ["/api/v1/courses/10/quizzes"] * (2 if classic else 0)


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500])
def test_quiz_list_failure(status):
    def handle(request):
        if request.url.path.endswith("/assignments"):
            return httpx.Response(200, json=[{"id": 1}])
        return httpx.Response(status, text="disabled")

    client = _client(httpx.MockTransport(handle))
    if status in (401, 429):
        with pytest.raises(CanvasAuthError if status == 401 else CanvasRateLimited):
            asyncio.run(client.fetch_quiz_conditions(10, True))
    else:
        assert asyncio.run(client.fetch_quiz_conditions(10, True)) == ([{"id": 1}], [])
