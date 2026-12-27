"""環境変数の読み込み。秘密情報は .env にだけ置く（spec「セキュリティ・プライバシー」）。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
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

    # トークンの期限の自動延長（期限が近づいたら、トークン自身で期限だけを延ばす）。false で全員分を止める。
    # 残りがこの日数以下になったら延ばす
    token_auto_extend_enabled: bool = True
    token_extend_before_days: int = 7

    # 小テストをアプリ内で受ける機能の止め弁（既定は無効。spec「将来の拡張7」）
    quiz_in_app_enabled: bool = False
    # true の間は、運用者（管理者）だけが使える。試験が済んだら false にして全員に開く
    quiz_in_app_admin_only: bool = True
    # 公開済み採点結果の取得・共有。自動提出には別途アプリ内受験の許可と本人の設定が必要。
    quiz_sharing_enabled: bool = False
    # 提出済みの人の回答・得点を保存し、「みんなの回答」として集計・詳細表示する（spec「小テストの回答共有」）。
    quiz_answer_sharing_enabled: bool = False
    # パッチノートを全員に通知する対象のID（patch_notes.json の id）。空なら通知しない。
    # 通知は取り消せないので、デプロイ後に運用者が .env に明示した時だけ送る（spec「パッチノート」）
    patch_notify_id: str = ""
    # 同時通信の上限。1枠は提出など優先操作に残す。
    canvas_request_concurrency: int = Field(default=4, ge=2, le=32)
    quiz_monitor_concurrency: int = Field(default=3, ge=1, le=32)

    # 解答表示版（先生の目隠しを外した授業資料）。対象のコースID（カンマ区切り）。空なら何もしない
    unblock_course_ids: str = ""
    # ファイル名にこの文字が入っているものだけ処理する（空ならすべて）。解答のPDFにある赤枠（答えを囲む線）
    # を、目隠しと間違えて消さないため。配布資料の名前は「…（学生配布）.pdf」
    unblock_name_contains: str = "学生配布"
    # 授業資料のバックアップ（先生がロックしても見られるよう、ロックされていない間にコピーする）。
    # false で止める。保存の合計がこの大きさ（MB）を超えたら、それ以上は取らない
    material_backup_enabled: bool = True
    material_backup_max_mb: int = 10240
    # 予約提出（解放されたら自動で提出する）。false にするとジョブが何もしない（すでに入った予約は残る）
    scheduled_submit_enabled: bool = True
    # 予約したPDFの置き場所（暗号化して置く）。Docker では /data/scheduled（ボリューム）
    scheduled_dir: str = "./scheduled"
    # 保存先。Docker では /data/materials（ボリューム）
    materials_dir: str = "./materials"
    # 席決めページ（/seat/）の状態を置くファイル。空ならメモリだけ。Docker では /data/seat_state.json（ボリューム）
    seat_state_file: str = "./seat_state.json"

    # 学部時間割（Google スプレッドシート）。大学の Google アカウントで 1 回だけ許可して取った更新トークンで、
    # 毎日 1 回読む（読み取りのみ）。クライアント ID が空なら取り込みは無効。scripts/google_auth.py で更新トークンを取る
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    google_refresh_token: str = ""
    timetable_sheet_id: str = ""
    # 読むシート（タブ）の gid。空なら最初のシート
    timetable_sheet_gid: str = ""
    # 毎日この時刻（日本時間）に確認する
    timetable_sync_hour: int = 12
    timetable_sync_minute: int = 0

    # 大学ポータル（Campusmate）。運用者本人の ID・パスワードでログインして、休講・補講・教室変更と
    # 大学からのお知らせを読む（読むだけ）。どちらかが空なら取り込みは無効。ログ・画面・DB には出さない
    portal_base_url: str = "https://portal.cit.nihon-u.ac.jp/Campusweb/"
    portal_user_id: str = ""
    portal_password: str = ""
    # 取りに行く時刻（日本時間、カンマ区切り）
    portal_sync_times: str = "07:00,17:00"
    # ポータルへのリクエストの間隔（秒）
    portal_request_interval_sec: float = 1.5

    # Web Push（VAPID）
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = ""

    # iOS ネイティブアプリ連携（Bark E2EE APNs ブリッジ・GBox リポジトリ配信）
    # 空にすると Bark 送信を行わない止め弁になる
    bark_internal_url: str = "http://bark:8080"
    # ネイティブアプリへの通知（APNs）。.p8 鍵を base64 にした値・Key ID・Team ID。1つでも空なら送らない
    apns_key_p8_base64: str = ""
    apns_key_id: str = ""
    apns_team_id: str = ""
    apns_topic: str = "com.yury99zzz.kadai"
    # GBox ソフトウェアソース (/api/ios/gbox-repo.json?key=...) の保護トークン。空なら非公開
    ios_repo_token: str = ""
    ios_release_dir: str = "./ios_releases"

    # アプリ
    session_secret: str = ""
    domain: str = "localhost"

    # DB。Docker では /data/app.db をボリュームに置く
    database_url: str = "sqlite:///./app.db"

    @property
    def textbooks_path(self) -> Path:
        """教科書 PDF の置き場所。"""
        return Path(self.materials_dir) / "textbooks"

    @property
    def slides_path(self) -> Path:
        """pptx を PDF にした授業スライドの置き場所。"""
        return Path(self.materials_dir) / "slides"

    @property
    def unblock_course_id_list(self) -> list[int]:
        out: list[int] = []
        for part in self.unblock_course_ids.split(","):
            part = part.strip()
            if part.isdigit():
                out.append(int(part))
        return out

    @property
    def timetable_enabled(self) -> bool:
        return bool(
            self.google_oauth_client_id
            and self.google_oauth_client_secret
            and self.google_refresh_token
            and self.timetable_sheet_id
        )

    def quiz_auto_available_for(self, is_admin: bool) -> bool:
        """小テストの自動提出を、この人が今使えるか（止め弁と運用者限定だけを見る）。"""
        return bool(
            self.quiz_sharing_enabled
            and self.quiz_in_app_enabled
            and (is_admin or not self.quiz_in_app_admin_only)
        )

    @property
    def portal_enabled(self) -> bool:
        return bool(self.portal_user_id and self.portal_password)

    @property
    def portal_sync_time_list(self) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for part in self.portal_sync_times.split(","):
            hh, _, mm = part.strip().partition(":")
            if hh.isdigit() and (mm or "0").isdigit():
                h, m = int(hh), int(mm or "0")
                if 0 <= h < 24 and 0 <= m < 60:
                    out.append((h, m))
        return sorted(set(out)) or [(7, 0), (17, 0)]

    @property
    def canvas_base_url_clean(self) -> str:
        """末尾のスラッシュを落とした Canvas の URL。"""
        return self.canvas_base_url.rstrip("/")


@lru_cache
def get_settings() -> Settings:
    return Settings()
