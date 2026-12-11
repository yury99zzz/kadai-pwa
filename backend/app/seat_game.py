"""席決めゲーム（spec「席決めページ」）。ログイン不要・課題アプリのデータとは無関係。

- メンバー13人で固定の1ゲーム。幹事はいない。各自がページを開いて自分の名前を選ぶ（その端末に紐づく）。
- 席が未定の人は空き席の番号を選んで「レディ」。残っている全員がレディになった瞬間に判定する。
  1人だけが選んだ席はその人に確定、2人以上が選んだ席は全員やり直し（次のターン）。
- **一度選んでかぶった席は、その人はもう選べない。** 選べる席がなくなった人だけ、選んだ記録を消して全部の空き席から選び直す。
- 状態はメモリにだけ置く（DB・Canvas・メンバー情報は使わない）。uvicorn はワーカー1つ。再起動・デプロイで消える。
- 時刻は引数で渡せる（テスト用）。
"""
from __future__ import annotations

import hmac
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone

ROSTER = ["そういち", "はるき", "きいち", "そうじゅ", "たいき", "たけおき", "ゆうと",
          "りゅうや", "はるた", "こうたろう", "かいと", "れお", "りょうま"]


class SeatError(Exception):
    """利用者に見せてよい理由つきの失敗（日本語）。"""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


@dataclass
class Player:
    id: int
    name: str
    token: str | None = None
    seat: int | None = None
    pick: int | None = None
    ready: bool = False
    tried: set[int] = field(default_factory=set)


def judge(picks: dict) -> tuple[dict, dict[int, list]]:
    """1ターンの判定。{人: 選んだ席} → (確定 {人: 席}, かぶり {席: [人...]})。"""
    by_seat: dict[int, list] = {}
    for pid, seat in picks.items():
        by_seat.setdefault(seat, []).append(pid)
    confirmed = {ps[0]: seat for seat, ps in by_seat.items() if len(ps) == 1}
    clashes = {seat: sorted(ps) for seat, ps in by_seat.items() if len(ps) > 1}
    return confirmed, clashes


class SeatGame:
    def __init__(self, roster: list[str] | None = None):
        self.roster = list(roster or ROSTER)
        self.lock = threading.Lock()
        self._fresh_players()
        self.updated_at = datetime.now(timezone.utc)

    def _fresh_players(self):
        self.players = [Player(id=i, name=n) for i, n in enumerate(self.roster)]
        self.seats = len(self.roster)
        self.round = 1
        self.phase = "playing"  # playing / done
        self.last_result: dict | None = None
        self.history: list[dict] = []
        self.version = 0

    # ---- 内部 ----
    def _me(self, token, *, required=True) -> Player | None:
        for p in self.players:
            if token and p.token and hmac.compare_digest(p.token, str(token)):
                return p
        if required:
            raise SeatError("この端末はまだ名前を選んでいません。自分の名前を選んでください", 403)
        return None

    def _touch(self, now):
        self.updated_at = now
        self.version += 1

    def free(self) -> list[int]:
        taken = {p.seat for p in self.players if p.seat is not None}
        return [s for s in range(1, self.seats + 1) if s not in taken]

    def allowed(self, p: Player) -> list[int]:
        """その人が今選べる席。前に選んでかぶった席は除く。1つも残らなければ全部の空き席。"""
        free = self.free()
        left = [s for s in free if s not in p.tried]
        return left or free

    def _remaining(self) -> list[Player]:
        return [p for p in self.players if p.seat is None]

    def _maybe_judge(self):
        rest = self._remaining()
        if self.phase != "playing" or not rest or not all(p.ready and p.pick is not None for p in rest):
            return
        picks = {p.id: p.pick for p in rest}
        confirmed, clashes = judge(picks)
        for pid, seat in confirmed.items():
            self.players[pid].seat = seat
        for seat, pids in clashes.items():
            for pid in pids:
                self.players[pid].tried.add(seat)
        self.last_result = {"round": self.round, "picks": picks, "confirmed": dict(confirmed),
                            "clashes": {int(k): v for k, v in clashes.items()}}
        self.history.append({"round": self.round, "confirmed": len(confirmed), "clashes": len(clashes)})
        for p in self.players:
            p.pick, p.ready = None, False
        rest = self._remaining()
        free = self.free()
        if not rest:
            self.phase = "done"
        elif len(rest) == 1 and len(free) == 1:
            rest[0].seat = free[0]
            self.last_result["confirmed"][rest[0].id] = free[0]
            self.phase = "done"
        else:
            # 選べる席がなくなった人は、選んだ記録を消す（行き止まりにしない）
            for p in rest:
                if not [s for s in free if s not in p.tried]:
                    p.tried.clear()
            self.round += 1

    # ---- 操作 ----
    def claim(self, player_id, takeover=False, *, now=None) -> str:
        """名前を選んでこの端末に紐づける。takeover=True なら別の端末から取り直す
        （端末やブラウザを変えた本人のため。前の端末は名前選びに戻る。席・選択はそのまま）。"""
        now = now or datetime.now(timezone.utc)
        with self.lock:
            if type(player_id) is not int or not 0 <= player_id < len(self.players):
                raise SeatError("その名前はありません")
            p = self.players[player_id]
            if p.token and not takeover:
                raise SeatError(f"{p.name}さんは、もう別の端末で参加しています", 409)
            p.token = secrets.token_urlsafe(18)
            self._touch(now)
            return p.token

    def release(self, token, *, now=None):
        now = now or datetime.now(timezone.utc)
        with self.lock:
            p = self._me(token)
            if p.seat is not None:
                raise SeatError("席が決まったあとは、名前を外せません", 409)
            p.token, p.pick, p.ready = None, None, False
            self._touch(now)

    def pick(self, token, seat, ready, *, now=None):
        now = now or datetime.now(timezone.utc)
        with self.lock:
            p = self._me(token)
            if self.phase != "playing":
                raise SeatError("もう全員の席が決まっています", 409)
            if p.seat is not None:
                raise SeatError("あなたの席はもう決まっています", 409)
            if seat is not None:
                if type(seat) is not int or seat not in self.free():
                    raise SeatError("その席は選べません（もう決まった席か、範囲外です）")
                if seat not in self.allowed(p):
                    raise SeatError("その席は前のターンで選んだので、もう選べません")
            p.pick = seat
            p.ready = bool(ready) and seat is not None
            self._maybe_judge()
            self._touch(now)

    def reset(self, token, *, now=None):
        """全員の席が決まったあとだけ、同じメンバーでやり直す（名前の紐づけは残す）。"""
        now = now or datetime.now(timezone.utc)
        with self.lock:
            self._me(token)
            if self.phase != "done":
                raise SeatError("やり直せるのは、全員の席が決まったあとだけです", 409)
            tokens = [p.token for p in self.players]
            version = self.version
            self._fresh_players()
            for p, t in zip(self.players, tokens):
                p.token = t
            self.version = version
            self._touch(now)

    def view(self, token=None) -> dict:
        with self.lock:
            me = self._me(token, required=False)
            names = {p.id: p.name for p in self.players}
            last = None
            if self.last_result:
                r = self.last_result
                last = {"round": r["round"],
                        "picks": [{"name": names[pid], "seat": s} for pid, s in sorted(r["picks"].items(), key=lambda x: (x[1], x[0]))],
                        "confirmed": [{"name": names[pid], "seat": s} for pid, s in sorted(r["confirmed"].items(), key=lambda x: x[1])],
                        "clashes": [{"seat": s, "names": [names[pid] for pid in ps]} for s, ps in sorted(r["clashes"].items())]}
            return {
                "seats": self.seats, "phase": self.phase, "round": self.round, "version": self.version,
                "free": self.free(),
                "players": [{"id": p.id, "name": p.name, "joined": p.token is not None, "seat": p.seat,
                             "ready": p.ready, "me": me is not None and p.id == me.id} for p in self.players],
                "me": None if me is None else {"id": me.id, "name": me.name, "seat": me.seat, "pick": me.pick,
                                               "ready": me.ready, "allowed": self.allowed(me), "tried": sorted(me.tried)},
                "last_result": last, "history": self.history,
            }


game = SeatGame()
