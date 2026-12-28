"""セッション、端末追加コード、連続アクセスの制限（spec「セキュリティ・プライバシー」）。

- セッションはランダムな32バイトのトークン。DB にはハッシュだけを保存する
- Cookie は HttpOnly・Secure・SameSite=Lax、有効期限は1年
- 登録とワンタイムコードのログインは、同じIPから1分に10回まで
"""

from __future__ import annotations

import hashlib
import secrets
import time
from collections import OrderedDict, deque
from ipaddress import ip_address
from threading import Lock

from fastapi import HTTPException, Request, Response, status

SESSION_COOKIE = "session"
SESSION_MAX_AGE_SEC = 365 * 24 * 60 * 60  # 1年

# 端末コードに使う文字。読み間違えやすい 0/O/1/I/l は入れない
CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"

RATE_LIMIT_MAX = 10
RATE_LIMIT_WINDOW_SEC = 60


def new_session_token() -> str:
    """32バイトのランダムなトークン。"""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """DB に保存する用のハッシュ。平文は保存しない。"""
    return hashlib.sha256(token.encode()).hexdigest()


def new_code(length: int = 6) -> str:
    """端末追加コード（6文字）。"""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(length))


def normalize_code(code: str) -> str:
    """入力されたコードを揃える（小文字や空白、全角を許す）。"""
    return code.strip().replace(" ", "").replace("　", "").upper()


def set_session_cookie(response: Response, token: str, *, secure: bool = True) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_MAX_AGE_SEC,
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )


def cookie_secure() -> bool:
    """Cookie に Secure を付けるか。localhost での開発では外さないと Cookie が保存されない。"""
    from .config import get_settings

    return get_settings().domain not in {"localhost", "127.0.0.1", ""}


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


class RateLimiter:
    """IPごとの回数制限。1台のVMで1プロセスなのでメモリ上で持つ。"""

    def __init__(self, max_calls: int = RATE_LIMIT_MAX, window_sec: int = RATE_LIMIT_WINDOW_SEC):
        self.max_calls = max_calls
        self.window_sec = window_sec
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()
        self._lock = Lock()

    def check(self, key: str, now: float | None = None) -> None:
        """超えていれば 429 を返す。"""
        with self._lock:
            self._check(key, now if now is not None else time.monotonic())

    def _check(self, key: str, now: float) -> None:
        # 最終受付が古い順に、全記録が期限切れになったキーを取り除く。
        while self._hits and now - next(iter(self._hits.values()))[-1] >= self.window_sec:
            self._hits.popitem(last=False)
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] >= self.window_sec:
            hits.popleft()
        if len(hits) >= self.max_calls:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="試行が多すぎます。1分ほど待ってからやり直してください。",
            )
        hits.append(now)
        self._hits.move_to_end(key)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def client_ip(request: Request) -> str:
    """Caddy が上書きした単一の IP だけを使う。"""
    values = request.headers.getlist("X-Real-IP")
    if len(values) == 1 and "%" not in values[0]:
        try:
            return str(ip_address(values[0].strip()))
        except ValueError:
            pass
    return request.client.host if request.client else "unknown"


# 登録と端末ログインで共有する
register_limiter = RateLimiter()
