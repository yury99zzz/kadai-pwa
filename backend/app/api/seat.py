"""席決めページの API（spec「席決めページ」）。ログイン不要。課題アプリのデータには触れない。

各自が自分の名前を選ぶと合言葉を渡す。以後は X-Seat-Token ヘッダで送る（URL には載せない）。
"""
from __future__ import annotations

from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel

from .. import seat_game
from ..seat_game import SeatError
from ..security import RateLimiter, client_ip

router = APIRouter(prefix="/api/seat", tags=["seat"])
# 名前を選ぶ操作の回数制限（IPごと。同じWi-Fiから大勢が参加しても足りる回数）
seat_limiter = RateLimiter(max_calls=20, window_sec=60)


class ClaimBody(BaseModel):
    player_id: int
    takeover: bool = False


class PickBody(BaseModel):
    seat: int | None = None
    ready: bool = False


def _run(fn):
    try:
        return fn()
    except SeatError as e:
        raise HTTPException(status_code=e.status, detail=str(e)) from None


@router.get("/game")
def get_game(response: Response, x_seat_token: str = Header(default="")):
    response.headers["Cache-Control"] = "no-store"
    return seat_game.game.view(x_seat_token)


@router.post("/claim")
def claim(body: ClaimBody, request: Request):
    seat_limiter.check(client_ip(request))
    token = _run(lambda: seat_game.game.claim(body.player_id, body.takeover))
    return {"token": token, "state": seat_game.game.view(token)}


@router.post("/release")
def release(x_seat_token: str = Header(default="")):
    _run(lambda: seat_game.game.release(x_seat_token))
    return seat_game.game.view()


@router.post("/pick")
def pick(body: PickBody, x_seat_token: str = Header(default="")):
    _run(lambda: seat_game.game.pick(x_seat_token, body.seat, body.ready))
    return seat_game.game.view(x_seat_token)


@router.post("/reset")
def reset(x_seat_token: str = Header(default="")):
    _run(lambda: seat_game.game.reset(x_seat_token))
    return seat_game.game.view(x_seat_token)
