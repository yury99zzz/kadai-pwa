"""席決めページの API（spec「席決めページ」）。ログイン不要。課題アプリのデータには触れない。

部屋の合言葉は X-Seat-Key、参加者の合言葉は X-Seat-Token ヘッダで送る（URL・ログに載せない）。
"""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel

from ..config import get_settings
from ..security import RateLimiter, client_ip
from ..seat_game import SeatError, SeatStore

router = APIRouter(prefix="/api/seat", tags=["seat"])
store = SeatStore(path=get_settings().seat_state_file or None)
# 部屋を作る・参加するの回数制限（IPごと。同じWi-Fiから大勢が参加しても足りる回数）
seat_limiter = RateLimiter(max_calls=20, window_sec=60)


class CreateBody(BaseModel):
    size: int
    name: str


class JoinBody(BaseModel):
    name: str
    takeover: bool = False


class PickBody(BaseModel):
    seat: int | None = None
    chip: bool = False
    ready: bool = False


def _run(fn):
    try:
        return fn()
    except SeatError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from None


def _state(code, key, token):
    return _run(lambda: store.view(code, key, token))


@router.post("/rooms")
def create_room(body: CreateBody, request: Request):
    seat_limiter.check(client_ip(request))
    room, me = _run(lambda: store.create(body.size, body.name))
    return {"code": room.code, "key": room.key, "token": me.token, "state": _state(room.code, room.key, me.token)}


@router.post("/rooms/{code}/join")
def join_room(code: str, body: JoinBody, request: Request, x_seat_key: str = Header(default="")):
    seat_limiter.check(client_ip(request))
    me = _run(lambda: store.join(code, x_seat_key, body.name, body.takeover))
    return {"token": me.token, "state": _state(code, x_seat_key, me.token)}


@router.get("/rooms/{code}")
def get_room(code: str, response: Response, x_seat_key: str = Header(default=""), x_seat_token: str = Header(default="")):
    response.headers["Cache-Control"] = "no-store"
    return _state(code, x_seat_key, x_seat_token)


@router.post("/rooms/{code}/leave")
def leave(code: str, x_seat_key: str = Header(default=""), x_seat_token: str = Header(default="")):
    _run(lambda: store.leave(code, x_seat_key, x_seat_token))
    return {"ok": True}


@router.post("/rooms/{code}/start")
def start_now(code: str, x_seat_key: str = Header(default=""), x_seat_token: str = Header(default="")):
    _run(lambda: store.start_now(code, x_seat_key, x_seat_token))
    return _state(code, x_seat_key, x_seat_token)


@router.post("/rooms/{code}/pick")
def pick(code: str, body: PickBody, x_seat_key: str = Header(default=""), x_seat_token: str = Header(default="")):
    _run(lambda: store.pick(code, x_seat_key, x_seat_token, body.seat, body.chip, body.ready))
    return _state(code, x_seat_key, x_seat_token)


@router.post("/rooms/{code}/reset")
def reset(code: str, x_seat_key: str = Header(default=""), x_seat_token: str = Header(default="")):
    _run(lambda: store.reset(code, x_seat_key, x_seat_token))
    return _state(code, x_seat_key, x_seat_token)
