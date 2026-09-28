"""環境変数の読み込み。秘密情報は .env にだけ置く（spec「セキュリティ・プライバシー」）。"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Canvas
    canvas_base_url: str = ""
    canvas_token: str = ""

    # 取得間隔。大学から指摘があった時にすぐ延ばせるようにする
    sync_interval_sec: int = 60

    # メンバーの Canvas 連携。鍵が空なら連携機能は無効
    # 鍵を差し替える時は「新しい鍵,古い鍵」とカンマで並べる（先頭で暗号化し、全部で復号を試す）
    canvas_token_key: str = ""
    member_sync_interval_sec: int = 900
    # 締切のない課題の確認。true：今のQの全コースを毎分（1分以内に気づく）/
    # false：1分に1コースずつ順番に（問い合わせは減るが、気づくまで「コース数」分かかる）
    undated_check_all: bool = True

    # Web Push（VAPID）
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = ""

    # アプリ
    session_secret: str = ""
    domain: str = "localhost"

    # DB。Docker では /data/app.db をボリュームに置く
    database_url: str = "sqlite:///./app.db"

    @property
    def canvas_base_url_clean(self) -> str:
        """末尾のスラッシュを落とした Canvas の URL。"""
        return self.canvas_base_url.rstrip("/")


@lru_cache
def get_settings() -> Settings:
    return Settings()
