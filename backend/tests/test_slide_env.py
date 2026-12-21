"""スライドの変換（別のプログラム）に、秘密の環境変数を渡さない。"""

from __future__ import annotations

import pytest

from app.slides import _convert_env


def test_変換の道具には鍵やトークンを渡さない(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CANVAS_TOKEN", "secret")
    monkeypatch.setenv("PORTAL_PASSWORD", "secret")
    monkeypatch.setenv("PATH", "/usr/bin")
    env = _convert_env("/tmp/x")
    assert env["HOME"] == "/tmp/x" and env["PATH"] == "/usr/bin"
    assert "secret" not in env.values()
