"""席決めゲーム（spec「席決めページ」）。ログイン不要・課題アプリのデータとは無関係。

- 部屋の状態はメモリにだけ置く（DB・Canvas・メンバー情報は使わない）。uvicorn はワーカー1つなので1か所で足りる。
  再起動・デプロイで部屋は消える。
- 各自が空き席の番号を選んで「レディ」を押し、残っている全員がレディになった瞬間に判定する。
  1人だけが選んだ席はその人に確定、2人以上が選んだ席は全員やり直し（次のターン）。
- 時刻は引数で渡せる（テスト用）。
"""
from __future__ import annotations

import hmac
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

MAX_ROOMS = 200
MAX_PLAYERS = 40
MIN_SEATS, MAX_SEATS = 2, 40
NAME_MAX = 12
ROOM_TTL = timedelta(hours=12)
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 見間違えやすい 0/O・1/I を除く
CODE_LEN = 6


class SeatError(Exception):
    """利用者に見せてよい理由つきの失敗（日本語）。"""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Player:
    id: str
    name: str
    token: str
    seat: int | None = None
    pick: int | None = None
    ready: bool = False


@dataclass
class Room:
    code: str
    seats: int
    host_id: str
    created_at: datetime
    updated_at: datetime
    phase: str = "lobby"  # lobby / playing / done
    round: int = 0
    players: dict[str, Player] = field(default_factory=dict)
    last_result: dict | None = None
    history: list[dict] = field(default_factory=list)
    version: int = 0


def judge(picks: dict[str, int]) -> tuple[dict[str, int], dict[int, list[str]]]:
    """1ターンの判定。{人: 選んだ席} → (確定 {人: 席}, かぶり {席: [人...]})。"""
    by_seat: dict[int, list[str]] = {}
    for pid, seat in picks.items():
        by_seat.setdefault(seat, []).append(pid)
    confirmed = {ps[0]: seat for seat, ps in by_seat.items() if len(ps) == 1}
    clashes = {seat: sorted(ps) for seat, ps in by_seat.items() if len(ps) > 1}
    return confirmed, clashes


def clean_name(value) -> str:
    name = " ".join(str(value or "").split())[:NAME_MAX]
    if not name:
        raise SeatError("名前を入れてください")
    return name


class SeatStore:
    def __init__(self):
        self.rooms: dict[str, Room] = {}
        self.lock = threading.Lock()

    # ---- 内部 ----
    def _now(self, now):
        return now or datetime.now(timezone.utc)

    def _sweep(self, now):
        for code in [c for c, r in self.rooms.items() if now - r.updated_at > ROOM_TTL]:
            del self.rooms[code]

    def _room(self, code, now) -> Room:
        self._sweep(now)
        room = self.rooms.get(str(code or "").upper())
        if room is None:
            raise SeatError("部屋が見つかりません。期限切れか、URLが違う可能性があります", 404)
        return room

    @staticmethod
    def _me(room: Room, token) -> Player:
        for p in room.players.values():
            if token and hmac.compare_digest(p.token, str(token)):
                return p
        raise SeatError("この部屋の参加者として確認できません。もう一度参加してください", 403)

    @staticmethod
    def _touch(room: Room, now):
        room.updated_at = now
        room.version += 1

    @staticmethod
    def _free(room: Room) -> list[int]:
        taken = {p.seat for p in room.players.values() if p.seat is not None}
        return [s for s in range(1, room.seats + 1) if s not in taken]

    @staticmethod
    def _remaining(room: Room) -> list[Player]:
        return [p for p in room.players.values() if p.seat is None]

    def _new_player(self, room: Room, name) -> Player:
        if len(room.players) >= min(MAX_PLAYERS, room.seats):
            raise SeatError("満席です（席の数まで参加できます）", 409)
        pid = secrets.token_hex(4)
        while pid in room.players:
            pid = secrets.token_hex(4)
        player = Player(id=pid, name=clean_name(name), token=secrets.token_urlsafe(18))
        room.players[pid] = player
        return player

    def _maybe_judge(self, room: Room, now):
        rest = self._remaining(room)
        if room.phase != "playing" or not rest or not all(p.ready and p.pick is not None for p in rest):
            return
        picks = {p.id: p.pick for p in rest}
        confirmed, clashes = judge(picks)
        for pid, seat in confirmed.items():
            room.players[pid].seat = seat
        room.last_result = {"round": room.round, "picks": picks, "confirmed": confirmed,
                            "clashes": {str(k): v for k, v in clashes.items()}}
        room.history.append({"round": room.round, "confirmed": len(confirmed), "clashes": len(clashes)})
        for p in room.players.values():
            p.pick, p.ready = None, False
        rest = self._remaining(room)
        free = self._free(room)
        if not rest:
            room.phase = "done"
        elif len(rest) == 1 and len(free) == 1:
            # 最後の1人は残りの1席に決まる
            rest[0].seat = free[0]
            room.last_result["confirmed"][rest[0].id] = free[0]
            room.phase = "done"
        else:
            room.round += 1

    # ---- 操作 ----
    def create(self, seats, name, *, now=None) -> tuple[Room, Player]:
        now = self._now(now)
        if type(seats) is not int or not MIN_SEATS <= seats <= MAX_SEATS:
            raise SeatError(f"席の数は{MIN_SEATS}〜{MAX_SEATS}にしてください")
        with self.lock:
            self._sweep(now)
            if len(self.rooms) >= MAX_ROOMS:
                raise SeatError("いま部屋が多すぎます。しばらくしてから作ってください", 503)
            code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
            while code in self.rooms:
                code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
            room = Room(code=code, seats=seats, host_id="", created_at=now, updated_at=now)
            host = self._new_player(room, name)
            room.host_id = host.id
            self.rooms[code] = room
            return room, host

    def join(self, code, name, *, now=None) -> tuple[Room, Player]:
        now = self._now(now)
        with self.lock:
            room = self._room(code, now)
            if room.phase != "lobby":
                raise SeatError("もう始まっているので参加できません", 409)
            player = self._new_player(room, name)
            self._touch(room, now)
            return room, player

    def start(self, code, token, *, now=None) -> Room:
        now = self._now(now)
        with self.lock:
            room = self._room(code, now)
            me = self._me(room, token)
            if me.id != room.host_id:
                raise SeatError("開始できるのは部屋を作った人だけです", 403)
            if room.phase != "lobby":
                raise SeatError("もう始まっています", 409)
            if len(room.players) < 2:
                raise SeatError("2人以上そろってから開始してください")
            room.phase, room.round = "playing", 1
            self._touch(room, now)
            return room

    def pick(self, code, token, seat, ready, *, now=None) -> Room:
        now = self._now(now)
        with self.lock:
            room = self._room(code, now)
            me = self._me(room, token)
            if room.phase != "playing":
                raise SeatError("いまは選べません", 409)
            if me.seat is not None:
                raise SeatError("あなたの席はもう決まっています", 409)
            if seat is not None and (type(seat) is not int or seat not in self._free(room)):
                raise SeatError("その席は選べません（もう決まった席か、範囲外です）")
            me.pick = seat
            me.ready = bool(ready) and seat is not None
            self._maybe_judge(room, now)
            self._touch(room, now)
            return room

    def kick(self, code, token, player_id, *, now=None) -> Room:
        now = self._now(now)
        with self.lock:
            room = self._room(code, now)
            me = self._me(room, token)
            if me.id != room.host_id:
                raise SeatError("外せるのは部屋を作った人だけです", 403)
            target = room.players.get(str(player_id))
            if target is None or target.id == room.host_id:
                raise SeatError("その人は外せません")
            if target.seat is not None:
                raise SeatError("席が決まった人は外せません")
            del room.players[target.id]
            self._maybe_judge(room, now)
            self._touch(room, now)
            return room

    def reset(self, code, token, *, now=None) -> Room:
        now = self._now(now)
        with self.lock:
            room = self._room(code, now)
            me = self._me(room, token)
            if me.id != room.host_id:
                raise SeatError("やり直せるのは部屋を作った人だけです", 403)
            for p in room.players.values():
                p.seat, p.pick, p.ready = None, None, False
            room.phase, room.round, room.last_result, room.history = "lobby", 0, None, []
            self._touch(room, now)
            return room

    def view(self, code, token, *, now=None) -> dict:
        now = self._now(now)
        with self.lock:
            room = self._room(code, now)
            me = self._me(room, token)
            names = {p.id: p.name for p in room.players.values()}
            last = None
            if room.last_result:
                r = room.last_result
                last = {"round": r["round"],
                        "picks": [{"name": names.get(pid, "（外れた人）"), "seat": s} for pid, s in sorted(r["picks"].items(), key=lambda x: (x[1], names.get(x[0], "")))],
                        "confirmed": [{"name": names.get(pid, "（外れた人）"), "seat": s} for pid, s in sorted(r["confirmed"].items(), key=lambda x: x[1])],
                        "clashes": [{"seat": int(s), "names": [names.get(pid, "（外れた人）") for pid in ps]} for s, ps in sorted(r["clashes"].items(), key=lambda x: int(x[0]))]}
            return {
                "code": room.code, "seats": room.seats, "phase": room.phase, "round": room.round, "version": room.version,
                "free": self._free(room),
                "players": [{"id": p.id, "name": p.name, "seat": p.seat, "ready": p.ready,
                             "host": p.id == room.host_id, "me": p.id == me.id} for p in room.players.values()],
                "me": {"id": me.id, "host": me.id == room.host_id, "seat": me.seat, "pick": me.pick, "ready": me.ready},
                "last_result": last, "history": room.history,
            }


store = SeatStore()
