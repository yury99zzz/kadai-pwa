"""席決めページの API（spec「席決めページ」）。ログイン不要。課題アプリのデータには触れない。

参加者の確認は、参加時に渡す合言葉（X-Seat-Token ヘッダ）で行う。URL には載せない。
"""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel

from ..seat_game import SeatError, store
from ..security import RateLimiter, client_ip

router = APIRouter(prefix="/api/seat", tags=["seat"])
# 部屋を作る・参加するの回数制限（IPごと。同じWi-Fiから大勢が参加しても足りる回数）
seat_limiter = RateLimiter(max_calls=20, window_sec=60)


class CreateBody(BaseModel):
    seats: int
    name: str


class JoinBody(BaseModel):
    name: str


class PickBody(BaseModel):
    seat: int | None = None
    ready: bool = False


class KickBody(BaseModel):
    player_id: str


def _run(fn):
    try:
        return fn()
    except SeatError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from None


def _view(code, token, response: Response | None = None):
    if response is not None:
        response.headers["Cache-Control"] = "no-store"
    return _run(lambda: store.view(code, token))


@router.post("/rooms")
def create_room(body: CreateBody, request: Request):
    seat_limiter.check(client_ip(request))
    room, me = _run(lambda: store.create(body.seats, body.name))
    return {"code": room.code, "token": me.token, "state": store.view(room.code, me.token)}


@router.post("/rooms/{code}/join")
def join_room(code: str, body: JoinBody, request: Request):
    seat_limiter.check(client_ip(request))
    room, me = _run(lambda: store.join(code, body.name))
    return {"code": room.code, "token": me.token, "state": store.view(room.code, me.token)}


@router.get("/rooms/{code}")
def get_room(code: str, response: Response, x_seat_token: str = Header(default="")):
    return _view(code, x_seat_token, response)


@router.post("/rooms/{code}/start")
def start(code: str, x_seat_token: str = Header(default="")):
    _run(lambda: store.start(code, x_seat_token))
    return _view(code, x_seat_token)


@router.post("/rooms/{code}/pick")
def pick(code: str, body: PickBody, x_seat_token: str = Header(default="")):
    _run(lambda: store.pick(code, x_seat_token, body.seat, body.ready))
    return _view(code, x_seat_token)


@router.post("/rooms/{code}/kick")
def kick(code: str, body: KickBody, x_seat_token: str = Header(default="")):
    _run(lambda: store.kick(code, x_seat_token, body.player_id))
    return _view(code, x_seat_token)


@router.post("/rooms/{code}/reset")
def reset(code: str, x_seat_token: str = Header(default="")):
    _run(lambda: store.reset(code, x_seat_token))
    return _view(code, x_seat_token)
