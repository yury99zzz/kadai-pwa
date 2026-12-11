"""席決めゲーム（spec「席決めページ」）。ログイン不要・課題アプリのデータとは無関係。

- 部屋を作る人が人数を決めると、合言葉つきの招待URLができる。参加者は名前を入れるだけ。幹事はいない。
  人数がそろったら自動で開始（そろわない時は、参加者の誰でも「今いる人数で始める」）。
- 席は人数と同じ数。席が未定の人は空き席の番号を選んで「レディ」。全員レディで一斉に判定。
  1人だけが選んだ席はその人に決定。かぶった席は、強気チップを使った人が1人だけならその人に決定、
  それ以外はかぶった全員がやり直し。
- かぶった席は、その人はもう選べない。ただし選べる席が2つ未満になる時は禁止を解く（必ずかぶるターンを作らない）。
- 強気チップは1人1枚（CHIPS）。使うかどうかは判定まで見えない。使ったら勝っても負けてもなくなる。
- 情報は全部公開：全ターンの経過・各自の選べない席・チップの残り。今のターンの番号とチップだけは判定まで隠す。
- 残りの半分以上がレディになってから TURN_LIMIT 秒たっても押さない人は、その人の選べる席から自動で選ぶ。
- 状態はメモリに置き、変わるたびにファイルへ保存して起動時に読み戻す（DB は使わない）。時刻は引数で渡せる。
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import random
import secrets
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

log = logging.getLogger(__name__)

MAX_ROOMS = 200
MIN_SIZE, MAX_SIZE = 2, 40
NAME_MAX = 12
ROOM_TTL = timedelta(hours=24)
TURN_LIMIT = timedelta(seconds=60)
CHIPS = 1
CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class SeatError(Exception):
    """利用者に見せてよい理由つきの失敗（日本語）。"""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Player:
    id: int
    name: str
    token: str
    seat: int | None = None
    pick: int | None = None
    chip: bool = False
    ready: bool = False
    chips: int = CHIPS
    auto: bool = False  # このターン、制限時間で自動で選ばれた
    tried: set[int] = field(default_factory=set)


@dataclass
class Room:
    code: str
    key: str
    size: int
    created_at: datetime
    updated_at: datetime
    players: list[Player] = field(default_factory=list)
    phase: str = "lobby"  # lobby / playing / done
    round: int = 1
    history: list[dict] = field(default_factory=list)
    prev_final: list[dict] | None = None
    clock_since: datetime | None = None
    version: int = 0
    next_id: int = 0


def judge(picks: dict, chips: dict | None = None) -> tuple[dict, dict[int, list]]:
    """1ターンの判定。picks {人: 席}, chips {人: 強気を使ったか}
    → (決定 {人: 席}, かぶり {席: [やり直しになった人...]})。"""
    chips = chips or {}
    by_seat: dict[int, list] = {}
    for pid, seat in picks.items():
        by_seat.setdefault(seat, []).append(pid)
    confirmed, clashes = {}, {}
    for seat, ps in by_seat.items():
        if len(ps) == 1:
            confirmed[ps[0]] = seat
            continue
        bettors = [p for p in ps if chips.get(p)]
        if len(bettors) == 1:
            confirmed[bettors[0]] = seat
            clashes[seat] = sorted(p for p in ps if p != bettors[0])
        else:
            clashes[seat] = sorted(ps)
    return confirmed, clashes


def clean_name(name) -> str:
    name = unicodedata.normalize("NFKC", str(name or "")).strip()
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")
    if not name:
        raise SeatError("名前を入れてください")
    if len(name) > NAME_MAX:
        raise SeatError(f"名前は{NAME_MAX}文字までにしてください")
    return name


def layout(size: int) -> tuple[list[int], list[int]]:
    """2列の並び。上 1..ceil(n/2)、下 その続き。上下の同じ位置が向かい。"""
    top = (size + 1) // 2
    return list(range(1, top + 1)), list(range(top + 1, size + 1))


class SeatStore:
    def __init__(self, path: str | None = None, rng: random.Random | None = None):
        self.path = path
        self.rng = rng or random.SystemRandom()
        self.rooms: dict[str, Room] = {}
        self.lock = threading.RLock()
        self._load()

    # ---- 保存 ----
    def _save(self):
        if not self.path:
            return
        data = {"rooms": [_dump_room(r) for r in self.rooms.values()]}
        tmp = self.path + ".tmp"
        try:
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError:
            log.exception("席決めの状態を保存できなかった")

    def _load(self):
        if not self.path or not os.path.exists(self.path):
            return
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            for d in data.get("rooms", []):
                r = _load_room(d)
                self.rooms[r.code] = r
        except Exception:  # 壊れていても起動は止めない
            log.exception("席決めの状態を読めなかった（空で始める）")
            self.rooms = {}

    # ---- 内部 ----
    def _sweep(self, now):
        for code in [c for c, r in self.rooms.items() if now - r.updated_at > ROOM_TTL]:
            del self.rooms[code]

    def _room(self, code, key, now) -> Room:
        self._sweep(now)
        r = self.rooms.get(str(code or "").upper())
        if r is None or not key or not hmac.compare_digest(r.key, str(key)):
            raise SeatError("部屋が見つかりません。招待URLをもう一度開いてください（部屋は最後の操作から24時間で消えます）", 404)
        return r

    @staticmethod
    def _me(r: Room, token, required=True) -> Player | None:
        for p in r.players:
            if token and hmac.compare_digest(p.token, str(token)):
                return p
        if required:
            raise SeatError("この端末はまだ参加していません。名前を入れて参加してください", 403)
        return None

    def _touch(self, r: Room, now):
        r.updated_at = now
        r.version += 1
        self._save()

    @staticmethod
    def free(r: Room) -> list[int]:
        taken = {p.seat for p in r.players if p.seat is not None}
        return [s for s in range(1, r.size + 1) if s not in taken]

    def allowed(self, r: Room, p: Player) -> list[int]:
        free = self.free(r)
        left = [s for s in free if s not in p.tried]
        return left if len(left) >= 2 else free

    @staticmethod
    def _rest(r: Room) -> list[Player]:
        return [p for p in r.players if p.seat is None]

    def _start(self, r: Room, now):
        r.size = len(r.players)
        r.phase = "playing"
        r.round = 1
        r.clock_since = None

    def _update_clock(self, r: Room, now):
        """残りの半分以上がレディになった時刻を覚える（そこから TURN_LIMIT で自動）。"""
        rest = self._rest(r)
        enough = r.phase == "playing" and rest and sum(p.ready for p in rest) * 2 >= len(rest)
        if enough and r.clock_since is None:
            r.clock_since = now
        elif not enough:
            r.clock_since = None

    def _timeout(self, r: Room, now) -> bool:
        """制限時間を過ぎていたら、まだの人を自動で選んで判定する。"""
        if r.phase != "playing" or r.clock_since is None or now - r.clock_since < TURN_LIMIT:
            return False
        for p in self._rest(r):
            if not p.ready:
                ok = self.allowed(r, p)
                if p.pick not in ok:
                    p.pick = self.rng.choice(ok)
                    p.chip = False
                p.ready = True
                p.auto = True
        self._maybe_judge(r, now)
        return True

    def _maybe_judge(self, r: Room, now):
        rest = self._rest(r)
        if r.phase != "playing" or not rest or not all(p.ready and p.pick is not None for p in rest):
            self._update_clock(r, now)
            return
        picks = {p.id: p.pick for p in rest}
        bets = {p.id: p.chip and p.chips > 0 for p in rest}
        confirmed, clashes = judge(picks, bets)
        byid = {p.id: p for p in r.players}
        for pid, used in bets.items():
            if used:
                byid[pid].chips -= 1
        for pid, seat in confirmed.items():
            byid[pid].seat = seat
        lost = {pid: seat for seat, pids in clashes.items() for pid in pids}
        for pid, seat in lost.items():
            byid[pid].tried.add(seat)
        crowded = {s for s, ps in clashes.items()}
        won = set(confirmed.values())

        def result(p):
            if p.id in confirmed:
                return "win" if p.pick in crowded else "ok"  # win = かぶったが強気で取った
            return "lose" if p.pick in won else "clash"  # lose = 強気の人に取られた
        r.history.append({
            "round": r.round,
            "picks": [{"id": p.id, "seat": p.pick, "chip": bets[p.id], "auto": p.auto, "result": result(p)} for p in rest],
        })
        for p in r.players:
            p.pick, p.chip, p.ready, p.auto = None, False, False, False
        r.clock_since = None
        rest = self._rest(r)
        if not rest:
            r.phase = "done"
            return
        free = self.free(r)
        for p in rest:  # 選べる席が2つ未満になる人は禁止を解く
            if len([s for s in free if s not in p.tried]) < 2:
                p.tried.clear()
        r.round += 1

    # ---- 操作 ----
    def create(self, size, name, *, now=None) -> tuple[Room, Player]:
        now = now or datetime.now(timezone.utc)
        with self.lock:
            self._sweep(now)
            if type(size) is not int or not MIN_SIZE <= size <= MAX_SIZE:
                raise SeatError(f"人数は{MIN_SIZE}〜{MAX_SIZE}人にしてください")
            name = clean_name(name)
            if len(self.rooms) >= MAX_ROOMS:
                raise SeatError("いま部屋が多すぎます。しばらくしてから作ってください", 503)
            code = "".join(secrets.choice(CODE_CHARS) for _ in range(6))
            while code in self.rooms:
                code = "".join(secrets.choice(CODE_CHARS) for _ in range(6))
            r = Room(code=code, key=secrets.token_urlsafe(9), size=size, created_at=now, updated_at=now)
            self.rooms[code] = r
            me = self._add(r, name)
            self._touch(r, now)
            return r, me

    def _add(self, r: Room, name: str) -> Player:
        p = Player(id=r.next_id, name=name, token=secrets.token_urlsafe(18))
        r.next_id += 1
        r.players.append(p)
        return p

    def join(self, code, key, name, takeover=False, *, now=None) -> Player:
        """名前を入れて参加。同じ名前の人がいれば 409。takeover=True ならその名前を取り直す
        （端末やブラウザを変えた本人のため。前の端末は外れる。席・選択・チップはそのまま）。"""
        now = now or datetime.now(timezone.utc)
        with self.lock:
            r = self._room(code, key, now)
            name = clean_name(name)
            same = next((p for p in r.players if p.name.casefold() == name.casefold()), None)
            if same:
                if not takeover:
                    raise SeatError(f"「{same.name}」さんはもう参加しています", 409)
                same.token = secrets.token_urlsafe(18)
                self._touch(r, now)
                return same
            if r.phase != "lobby":
                raise SeatError("もう始まっています。参加している名前と同じ名前なら取り直せます", 409)
            if len(r.players) >= r.size:
                raise SeatError("もう全員そろっています", 409)
            me = self._add(r, name)
            if len(r.players) == r.size:
                self._start(r, now)
            self._touch(r, now)
            return me

    def leave(self, code, key, token, *, now=None):
        now = now or datetime.now(timezone.utc)
        with self.lock:
            r = self._room(code, key, now)
            p = self._me(r, token)
            if r.phase != "lobby":
                raise SeatError("始まったあとは抜けられません", 409)
            r.players.remove(p)
            if not r.players:
                del self.rooms[r.code]
                self._save()
                return
            self._touch(r, now)

    def start_now(self, code, key, token, *, now=None):
        now = now or datetime.now(timezone.utc)
        with self.lock:
            r = self._room(code, key, now)
            self._me(r, token)
            if r.phase != "lobby":
                raise SeatError("もう始まっています", 409)
            if len(r.players) < MIN_SIZE:
                raise SeatError(f"{MIN_SIZE}人以上で始められます")
            self._start(r, now)
            self._touch(r, now)

    def pick(self, code, key, token, seat, chip, ready, *, now=None):
        now = now or datetime.now(timezone.utc)
        with self.lock:
            r = self._room(code, key, now)
            p = self._me(r, token)
            if self._timeout(r, now):
                self._touch(r, now)
                raise SeatError("制限時間が過ぎたので、このターンは判定しました", 409)
            if r.phase != "playing":
                raise SeatError("いまは番号を選べません", 409)
            if p.seat is not None:
                raise SeatError("あなたの席はもう決まっています", 409)
            if seat is not None:
                if type(seat) is not int or seat not in self.free(r):
                    raise SeatError("その席は選べません（もう決まった席か、範囲外です）")
                if seat not in self.allowed(r, p):
                    raise SeatError("その席は前にかぶったので、もう選べません")
            if chip and p.chips <= 0:
                raise SeatError("強気チップはもう残っていません")
            p.pick = seat
            p.chip = bool(chip)
            p.ready = bool(ready) and seat is not None
            self._maybe_judge(r, now)
            self._touch(r, now)

    def reset(self, code, key, token, *, now=None):
        """全員の席が決まったあと、同じメンバーでもう一回（前回の結果は残して見られる）。"""
        now = now or datetime.now(timezone.utc)
        with self.lock:
            r = self._room(code, key, now)
            self._me(r, token)
            if r.phase != "done":
                raise SeatError("もう一回できるのは、全員の席が決まったあとだけです", 409)
            r.prev_final = sorted(({"name": p.name, "seat": p.seat} for p in r.players), key=lambda x: x["seat"])
            for p in r.players:
                p.seat, p.pick, p.chip, p.ready, p.chips, p.tried = None, None, False, False, CHIPS, set()
            r.history = []
            self._start(r, now)
            self._touch(r, now)

    def view(self, code, key, token=None, *, now=None) -> dict:
        now = now or datetime.now(timezone.utc)
        with self.lock:
            r = self._room(code, key, now)
            if self._timeout(r, now):
                self._touch(r, now)
            me = self._me(r, token, required=False)
            free = self.free(r)
            top, bottom = layout(r.size)
            left = None
            if r.phase == "playing" and r.clock_since is not None:
                left = max(0, int((r.clock_since + TURN_LIMIT - now).total_seconds() + 0.999))
            return {
                "code": r.code, "size": r.size, "phase": r.phase, "round": r.round, "version": r.version,
                "free": free, "top": top, "bottom": bottom, "chips_per_player": CHIPS,
                "turn_limit": int(TURN_LIMIT.total_seconds()), "seconds_left": left,
                "players": [{
                    "id": p.id, "name": p.name, "seat": p.seat, "ready": p.ready, "chips": p.chips,
                    "banned": [] if p.seat is not None else [s for s in free if s not in self.allowed(r, p)],
                    "me": me is not None and p.id == me.id,
                } for p in r.players],
                "me": None if me is None else {
                    "id": me.id, "name": me.name, "seat": me.seat, "pick": me.pick, "chip": me.chip,
                    "ready": me.ready, "chips": me.chips, "allowed": self.allowed(r, me),
                },
                "history": r.history, "prev_final": r.prev_final,
            }


def _dump_room(r: Room) -> dict:
    return {
        "code": r.code, "key": r.key, "size": r.size, "created_at": r.created_at.isoformat(),
        "updated_at": r.updated_at.isoformat(), "phase": r.phase, "round": r.round, "history": r.history,
        "prev_final": r.prev_final, "clock_since": r.clock_since.isoformat() if r.clock_since else None,
        "version": r.version, "next_id": r.next_id,
        "players": [{"id": p.id, "name": p.name, "token": p.token, "seat": p.seat, "pick": p.pick, "chip": p.chip,
                     "ready": p.ready, "chips": p.chips, "auto": p.auto, "tried": sorted(p.tried)} for p in r.players],
    }


def _load_room(d: dict) -> Room:
    r = Room(code=d["code"], key=d["key"], size=d["size"], created_at=datetime.fromisoformat(d["created_at"]),
             updated_at=datetime.fromisoformat(d["updated_at"]), phase=d["phase"], round=d["round"],
             history=d["history"], prev_final=d.get("prev_final"),
             clock_since=datetime.fromisoformat(d["clock_since"]) if d.get("clock_since") else None,
             version=d["version"], next_id=d["next_id"])
    r.players = [Player(id=p["id"], name=p["name"], token=p["token"], seat=p["seat"], pick=p["pick"], chip=p["chip"],
                        ready=p["ready"], chips=p["chips"], auto=p.get("auto", False), tried=set(p["tried"])) for p in d["players"]]
    return r
