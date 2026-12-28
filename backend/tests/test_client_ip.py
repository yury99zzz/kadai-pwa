from pathlib import Path

import pytest
from fastapi import HTTPException, Request

from app.security import RateLimiter, client_ip


def test_転送元の偽装と複数値を無視する():
    def address(*values):
        headers = [(b"x-forwarded-for", b"192.0.2.9"), (b"cf-connecting-ip", b"192.0.2.8")]
        headers.extend((b"x-real-ip", value) for value in values)
        return client_ip(Request({"type": "http", "client": ("127.0.0.1", 80), "headers": headers}))

    assert address(b"2001:db8::1") == "2001:db8::1"
    assert address() == address(b"1.2.3.4, 5.6.7.8") == address(b"1.2.3.4", b"5.6.7.8") == "127.0.0.1"


def test_別の接続元の判定でも期限切れキーを除去する():
    limiter = RateLimiter(2, 60)
    limiter.check("a", 0)
    limiter.check("b", 1)
    limiter.check("a", 30)
    with pytest.raises(HTTPException) as err:
        limiter.check("a", 31)
    assert err.value.status_code == 429
    limiter.check("c", 61)
    assert set(limiter._hits) == {"a", "c"}


def test_Caddyの入口ごとに接続元を上書きする():
    root = Path(__file__).resolve().parents[2]
    config = (root / "Caddyfile").read_text(encoding="utf-8")
    public, tunnel = config.split(":8080 {")
    assert "import app {remote_host}" in public
    assert "import app {http.request.header.CF-Connecting-IP}" in tunnel
    assert "header_up -X-Forwarded-For" in public
    assert "header_up X-Real-IP {args[0]}" in public
    assert "127.0.0.1:8080:8080" in (root / "docker-compose.yml").read_text(encoding="utf-8")
