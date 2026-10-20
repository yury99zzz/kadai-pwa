"""VAPID の鍵ペアを作る（spec「セキュリティ・プライバシー」）。

作り直すと全員の通知登録が無効になるので、**一度作ったらバックアップして使い回す**こと。
出力された2行を .env に貼る。

  python scripts/gen_vapid.py
"""

from __future__ import annotations

import base64
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    key = ec.generate_private_key(ec.SECP256R1())
    public_raw = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    # 秘密鍵は raw 32バイト（pywebpush / Web Push の標準形式。DER だと読めない）
    private_raw = key.private_numbers().private_value.to_bytes(32, "big")

    print("# .env に貼る（作り直すと全員の通知登録が無効になるのでバックアップすること）")
    print(f"VAPID_PUBLIC_KEY={b64url(public_raw)}")
    print(f"VAPID_PRIVATE_KEY={b64url(private_raw)}")
    print("VAPID_SUBJECT=mailto:自分のメールアドレス")


if __name__ == "__main__":
    main()
