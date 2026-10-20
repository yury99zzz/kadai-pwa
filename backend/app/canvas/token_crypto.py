"""メンバーの Canvas トークンの暗号化（spec「セキュリティ・プライバシー」）。

- 鍵は .env の CANVAS_TOKEN_KEY だけに置く。空なら連携機能は無効
- 鍵を差し替える時は「新しい鍵,古い鍵」と並べる。暗号化は先頭の鍵、復号は全部の鍵で試す
- 例外のメッセージにトークンを含めない

守れるのは DB ファイルだけが漏れた場合。VM ごと乗っ取られた場合は守れない。
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class TokenCryptoUnavailable(Exception):
    """CANVAS_TOKEN_KEY が未設定か、鍵の形式が正しくない。"""


class TokenDecryptError(Exception):
    """復号できなかった（鍵を作り直した、データが壊れたなど）。連携し直してもらう。"""


def _cipher(key_setting: str) -> MultiFernet:
    keys = [k.strip() for k in key_setting.split(",") if k.strip()]
    if not keys:
        raise TokenCryptoUnavailable("CANVAS_TOKEN_KEY が未設定")
    try:
        return MultiFernet([Fernet(k.encode()) for k in keys])
    except (ValueError, TypeError) as e:
        # 鍵の中身をメッセージに出さない
        raise TokenCryptoUnavailable("CANVAS_TOKEN_KEY の形式が正しくない") from e


def is_available(key_setting: str) -> bool:
    """連携機能を有効にできるか。"""
    try:
        _cipher(key_setting)
    except TokenCryptoUnavailable:
        return False
    return True


def encrypt_token(token: str, key_setting: str) -> str:
    return _cipher(key_setting).encrypt(token.encode()).decode()


def encrypt_bytes(data: bytes, key_setting: str) -> bytes:
    """予約提出の PDF を暗号化して置くための関数（鍵はトークンと同じ）。"""
    return _cipher(key_setting).encrypt(data)


def decrypt_bytes(data_enc: bytes, key_setting: str) -> bytes:
    try:
        return _cipher(key_setting).decrypt(data_enc)
    except InvalidToken:
        raise TokenDecryptError("ファイルを復号できなかった") from None


def decrypt_token(token_enc: str, key_setting: str) -> str:
    try:
        return _cipher(key_setting).decrypt(token_enc.encode()).decode()
    except InvalidToken:
        raise TokenDecryptError("トークンを復号できなかった") from None
