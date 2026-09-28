"""メンバーの Canvas トークンの暗号化（spec「セキュリティ・プライバシー」）。"""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from app.canvas.token_crypto import (
    TokenCryptoUnavailable,
    TokenDecryptError,
    decrypt_token,
    encrypt_token,
    is_available,
)

TOKEN = "1234~AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdefghijklmnopqrstuv"


@pytest.fixture
def key() -> str:
    return Fernet.generate_key().decode()


def test_暗号化して復号すると元に戻る(key: str) -> None:
    enc = encrypt_token(TOKEN, key)
    assert decrypt_token(enc, key) == TOKEN


def test_暗号文に平文が含まれない(key: str) -> None:
    enc = encrypt_token(TOKEN, key)
    assert TOKEN not in enc
    assert "1234~" not in enc


def test_同じトークンでも毎回ちがう暗号文になる(key: str) -> None:
    assert encrypt_token(TOKEN, key) != encrypt_token(TOKEN, key)


def test_ちがう鍵では復号できない(key: str) -> None:
    enc = encrypt_token(TOKEN, key)
    other = Fernet.generate_key().decode()
    with pytest.raises(TokenDecryptError) as e:
        decrypt_token(enc, other)
    assert TOKEN not in str(e.value)


def test_壊れた暗号文は復号エラー(key: str) -> None:
    with pytest.raises(TokenDecryptError):
        decrypt_token("not-a-fernet-token", key)


def test_鍵が空なら機能は無効() -> None:
    assert not is_available("")
    assert not is_available(" , ")
    with pytest.raises(TokenCryptoUnavailable):
        encrypt_token(TOKEN, "")


def test_鍵の形式が正しくなければ無効で鍵をメッセージに出さない() -> None:
    bad = "this-is-not-a-valid-fernet-key"
    assert not is_available(bad)
    with pytest.raises(TokenCryptoUnavailable) as e:
        encrypt_token(TOKEN, bad)
    assert bad not in str(e.value)


def test_鍵の差し替え_新しい鍵で暗号化し古い鍵の暗号文も読める() -> None:
    old = Fernet.generate_key().decode()
    new = Fernet.generate_key().decode()
    enc_old = encrypt_token(TOKEN, old)

    rotated = f"{new},{old}"
    assert decrypt_token(enc_old, rotated) == TOKEN
    enc_new = encrypt_token(TOKEN, rotated)
    # 新しい暗号文は新しい鍵だけで読める
    assert decrypt_token(enc_new, new) == TOKEN
