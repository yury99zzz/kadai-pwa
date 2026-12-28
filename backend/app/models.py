"""SQLAlchemy のモデル（spec「データモデル」）。

時刻はすべて UTC で保存する。画面と通知文で日本時間に直す。
テーブルの作成・変更は必ず Alembic のマイグレーションで行う。
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    true,
)
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

# SQLite で Alembic が制約を名前で扱えるようにする
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UtcDateTime(TypeDecorator):
    """UTC の日時列。

    SQLite は timezone を保存しないので、書く時に UTC へ直し、読む時に UTC を付け直す。
    これをしないと、読み出した値が naive になって通知の時刻判定で比較できない。
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, _dialect: object) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value: datetime | None, _dialect: object) -> datetime | None:
        if value is None:
            return None
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


QUIZ_CONSENT_VERSION = 1


class User(Base):
    """登録メンバーと個人設定。"""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    textbook_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")

    @property
    def can_view_textbooks(self) -> bool:
        return self.is_admin or self.textbook_allowed

    is_admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    quiz_auto_submit: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # 小テストの自分の回答と得点を「みんなの回答」に出すか（本人が止められる）
    quiz_share_answers: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    quiz_share_inherited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    quiz_data_consent: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    quiz_consent_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    quiz_consent_version: Mapped[int | None] = mapped_column(Integer)

    @property
    def quiz_choice_current(self) -> bool:
        return (self.quiz_data_consent is not None and self.quiz_consent_at is not None
                and self.quiz_consent_version == QUIZ_CONSENT_VERSION)

    @hybrid_property
    def quiz_sharing_allowed(self) -> bool:
        return (self.quiz_choice_current and self.quiz_data_consent is True) or (
            self.quiz_data_consent is None and self.quiz_consent_at is None
            and self.quiz_consent_version is None and self.quiz_share_inherited
        )

    @quiz_sharing_allowed.inplace.expression
    @classmethod
    def _quiz_sharing_allowed(cls):
        return (cls.quiz_data_consent.is_(True) & cls.quiz_consent_at.is_not(None)
                & (cls.quiz_consent_version == QUIZ_CONSENT_VERSION)) | (
            cls.quiz_data_consent.is_(None) & cls.quiz_consent_at.is_(None)
            & cls.quiz_consent_version.is_(None) & cls.quiz_share_inherited.is_(True)
        )

    notify_24h: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_3h: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_1h: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notify_new: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # 採点・コメント・再提出の依頼の通知（Canvas と連携している人だけ）
    notify_feedback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # アプリの更新（パッチノート）のお知らせ
    notify_patch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    # カレンダーの予定に入れられた時のお知らせ
    notify_calendar: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())

    # 深夜の通知を止める時間帯。日本時間の「時」で持つ（初期値 0時〜7時）
    quiet_start: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quiet_end: Mapped[int] = mapped_column(Integer, nullable=False, default=7)

    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (
        CheckConstraint("quiet_start BETWEEN 0 AND 23", name="quiet_start_hour"),
        CheckConstraint("quiet_end BETWEEN 0 AND 23", name="quiet_end_hour"),
    )


class QuizAutoAttempt(Base):
    """開始前に確保し、結果が不明な場合も再実行しない。"""
    __tablename__ = "quiz_auto_attempts"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    assignment_id: Mapped[str] = mapped_column(ForeignKey("assignments.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="starting")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class QuizResultSnapshot(Base):
    """公開された正答だけを保存。トークン・不正解の回答・氏名は payload に含めない。"""
    __tablename__ = "quiz_result_snapshots"
    graded_conditions: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    assignment_id: Mapped[str] = mapped_column(ForeignKey("assignments.id", ondelete="CASCADE"), primary_key=True)
    status: Mapped[str] = mapped_column(String(24), default="pending")
    payload: Mapped[str] = mapped_column(Text, default="[]")
    monitor_reason: Mapped[str | None] = mapped_column(String(64))
    # 「みんなの回答」用。本人の設問ごとの回答（表示用）のJSONと、得点・満点。NULL は未取得
    responses: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float | None] = mapped_column(Float)
    points_possible: Mapped[float | None] = mapped_column(Float)
    all_correct: Mapped[bool] = mapped_column(Boolean, default=False)
    submitted_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    checked_at: Mapped[datetime] = mapped_column(UtcDateTime)
    retry_after: Mapped[datetime | None] = mapped_column(UtcDateTime)
    fail_count: Mapped[int] = mapped_column(Integer, default=0)


class QuizMonitorState(Base):
    __tablename__ = "quiz_monitor_states"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    retry_after: Mapped[datetime | None] = mapped_column(UtcDateTime)


class QuizAnswerNotice(Base):
    __tablename__ = "quiz_answer_notices"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    assignment_id: Mapped[str] = mapped_column(ForeignKey("assignments.id", ondelete="CASCADE"), primary_key=True)
    sent_at: Mapped[datetime] = mapped_column(UtcDateTime)


class PatchNotice(Base):
    """パッチノートを通知した記録。同じ人に同じパッチを2回送らない。"""
    __tablename__ = "patch_notices"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    patch_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    sent_at: Mapped[datetime] = mapped_column(UtcDateTime)


class UserSession(Base):
    """端末ごとのセッション（テーブル名は sessions）。

    クラス名を UserSession にしているのは、SQLAlchemy の Session と混ざらないようにするため。

    1人が複数の端末を持てるので、users に1つ持たせるのではなく別の行にする
    （こうしないと別端末でログインした時に前の端末のセッションが切れる）。
    平文のトークンは保存せず、ハッシュだけを持つ。
    """

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    is_ios: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    user_agent: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class Invite(Base):
    """旧招待コード。移行前の記録を保持する。"""

    __tablename__ = "invites"

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    max_uses: Mapped[int | None] = mapped_column(Integer)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class DeviceCode(Base):
    """別端末を追加するためのワンタイムコード（有効10分）。"""

    __tablename__ = "device_codes"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class PushSubscription(Base):
    """通知の送り先。1人が複数の端末を持てる。"""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    endpoint: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    p256dh: Mapped[str] = mapped_column(Text, nullable=False)
    auth: Mapped[str] = mapped_column(Text, nullable=False)
    # 購読の持ち主を変える際、復号せず一致を確認する。NULL は鍵未設定で移行待ち。
    auth_digest: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(Text)
    # どのログイン（端末）の送り先か。遠くからログアウトさせた時に、通知も止めるため。古い行は NULL
    session_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    last_success_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class Course(Base):
    """取得できるコース。id は Canvas のコースID。"""

    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    course_code: Mapped[str | None] = mapped_column(Text)
    # 運用者が付ける短い表示名。未設定なら name を使う
    display_name: Mapped[str | None] = mapped_column(Text)
    is_hidden: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # このコースを最初に取得した時刻。初回は新着通知を出さないための判定に使う
    first_synced_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # 運用者（.env のトークン）のコース一覧に出ているか。連携していない人の自動チェックに使う
    admin_enrolled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # コース名と学期名から解析した年度・学期（前 / 後 / 通年）・Q。学科の連絡用などは NULL
    term_year: Mapped[int | None] = mapped_column(Integer)
    term_half: Mapped[str | None] = mapped_column(String(8))
    quarter: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint("quarter IS NULL OR quarter BETWEEN 1 AND 4", name="quarter_range"),
        CheckConstraint(
            "term_half IS NULL OR term_half IN ('前', '後', '通年')", name="term_half_known"
        ),
    )


class QuarterPeriod(Base):
    """年度ごとのQの期間（日本時間の日付）。Canvas にないので運用者が大学の授業日程から入れる。"""

    __tablename__ = "quarter_periods"

    year: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    quarter: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)

    __table_args__ = (
        CheckConstraint("quarter BETWEEN 1 AND 4", name="quarter_range"),
        CheckConstraint("start_date <= end_date", name="start_before_end"),
    )


class UnblockedMaterial(Base):
    """目隠しを外した授業資料（spec「授業資料」の解答表示版）。id は Canvas のファイルID。

    status: done＝保存した / none＝削除できるブロックがなかった / skip＝PDF でない・壊れている・大きすぎる。
    signature（更新日時とサイズ）が変わらない限り、同じ版を二度処理しない。
    """

    __tablename__ = "unblocked_materials"

    canvas_file_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    size: Mapped[int | None] = mapped_column(Integer)
    signature: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    removed_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    stored_name: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("status IN ('done', 'none', 'skip')", name="status_known"),
    )


class MaterialBackup(Base):
    """授業資料のバックアップ（spec「授業資料のバックアップ」）。先生がロックしても見られるよう、
    ロックされていない間にサーバーへコピーしたもの。同じファイルでも版（signature＝更新日時とサイズ）ごとに残す。
    """

    __tablename__ = "material_backups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    canvas_file_id: Mapped[int] = mapped_column(Integer, nullable=False)
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    size: Mapped[int] = mapped_column(Integer, nullable=False)
    content_type: Mapped[str | None] = mapped_column(Text)
    signature: Mapped[str] = mapped_column(Text, nullable=False)
    stored_name: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    __table_args__ = (UniqueConstraint("canvas_file_id", "signature", name="file_signature"),)


class UserCourse(Base):
    """各自が選んだコース。"""

    __tablename__ = "user_courses"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class RoomChoice(Base):
    """教室が分かれる授業で、本人が選んだ教室（room_choices.py）。"""

    __tablename__ = "room_choices"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True)
    options: Mapped[str] = mapped_column(String(255), primary_key=True)
    room: Mapped[str] = mapped_column(String(128), nullable=False)


class Assignment(Base):
    """課題。id は種類と Canvas のIDを組み合わせた文字列（例 "assignment:162549"）。

    quiz の plannable_id は assignment のIDと衝突しうるため種類を前に付ける
    （spec「Canvas連携仕様」の確認結果）。
    """

    __tablename__ = "assignments"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # assignment / quiz / discussion_topic
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    unlock_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # Planner は相対パスで返すので、絶対URLに直して保存する
    html_url: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    # 説明文から抽出したフォームURLの配列を JSON 文字列で持つ
    form_urls: Mapped[str | None] = mapped_column(Text)
    canvas_updated_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    # 物理削除はせず、取得できなくなった課題に時刻を入れて非表示にする
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # Canvas の提出方法（["online_upload"] など）の JSON。「出したつもり」を判定できる課題かに使う
    submission_types: Mapped[str | None] = mapped_column(Text)
    # 小テストの種類。new（New Quizzes）/ classic（クラシッククイズ）/ none（小テストではない）。
    # NULL は、まだ詳細を取っていない（詳細を取る時に埋める）
    quiz_fingerprint: Mapped[str | None] = mapped_column(String(64))
    quiz_conditions: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    quiz_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    quiz_kind: Mapped[str | None] = mapped_column(String(8))
    # 新着通知を出さない課題。メンバーが連携した直後の初回取得で見つかったもの
    # （連携した瞬間に全員へ新着通知が飛ぶのを防ぐ）
    no_new_notice: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    def remember_quiz_conditions(self, detail: dict) -> None:
        self.quiz_conditions = {k: detail.get(k) for k in ("allowed_attempts", "lock_at", "points_possible")}


class UserAssignmentState(Base):
    """人ごとの提出済み・ミュート。課題そのものには付けない（旧botの教訓）。"""

    __tablename__ = "user_assignment_state"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    assignment_id: Mapped[str] = mapped_column(
        ForeignKey("assignments.id", ondelete="CASCADE"), primary_key=True
    )
    done_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # manual：本人が付けた・外した / canvas：Canvas の提出状況から自動で付けた
    # 手で触った記録（manual）があれば自動判定より優先する
    done_source: Mapped[str | None] = mapped_column(String(16))
    muted_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (
        CheckConstraint(
            "done_source IS NULL OR done_source IN ('manual', 'canvas')", name="done_source_known"
        ),
    )


class Notification(Base):
    """送信記録。二重送信の防止と、深夜に保留した通知の保持に使う。

    (user_id, assignment_id, kind, due_at_snapshot) を一意キーにする。締切が変わると
    due_at_snapshot が変わるので、記録を消さなくても新しい締切に対して再通知される。
    運用者への警告は assignment_id が NULL で、SQLite は NULL を別物として扱うため
    この一意キーでは重複を防げない。警告の間隔は sync_state で管理する。
    """

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # 運用者への警告では NULL
    assignment_id: Mapped[str | None] = mapped_column(
        ForeignKey("assignments.id", ondelete="CASCADE"), index=True
    )
    # new / unlock / 24h / 3h / 1h / admin
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    due_at_snapshot: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # sent / skipped / held
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (
        UniqueConstraint(
            "user_id", "assignment_id", "kind", "due_at_snapshot", name="user_assignment_kind_due"
        ),
        CheckConstraint(
            "kind IN ('new', 'unlock', '24h', '3h', '1h', 'admin', 'mismatch')", name="kind_known"
        ),
        CheckConstraint("status IN ('sent', 'skipped', 'held')", name="status_known"),
    )


class CanvasBlock(Base):
    __tablename__ = "canvas_blocks"

    canvas_user_id: Mapped[int] = mapped_column(Integer, primary_key=True)


class CanvasIdentity(Base):
    """利用者が連携したことのある Canvas の利用者ID。

    連携を解除しても残し、運用者が削除した時に全部ブロックする。
    """

    __tablename__ = "canvas_identities"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    canvas_user_id: Mapped[int] = mapped_column(Integer, primary_key=True)


class CanvasLink(Base):
    """メンバーの Canvas 連携と取得の状態（spec「メンバーのCanvas連携」）。

    トークンは暗号化して token_enc に入れる。API・画面・ログのどこにも出さない。
    """

    __tablename__ = "canvas_links"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    # token：本人が発行したアクセストークン / oauth：開発者キーが取れたら使う
    auth_kind: Mapped[str] = mapped_column(String(16), nullable=False, default="token")
    token_enc: Mapped[str] = mapped_column(Text, nullable=False)
    # 同じ Canvas アカウントを2人が連携できないようにする
    canvas_user_id: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    # ok / invalid（401 が返った、復号できない）
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ok")
    linked_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    # 連携直後の初回取得が終わった時刻。NULL の間に見つかった課題は新着にしない
    initial_synced_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # 過去の課題の提出状況をさかのぼって反映した時刻（連携ごとに1回。NULL なら次の通常取得で行う）
    backfilled_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_sync_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    next_sync_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    fail_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # 失敗した時の再試行の時刻。1分から2倍ずつ延ばし最大2時間。高速取得と通常取得の両方で見る
    retry_after: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_error: Mapped[str | None] = mapped_column(Text)
    # 連携が切れた（invalid）ことを本人に通知した時刻。通知ジョブが送る
    invalid_notified_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # コース一覧を最後に取った時刻（1時間ごと）
    courses_synced_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # トークンの期限（Canvas から読む。期限なしなら NULL）と、最後に読んだ時刻（1日1回）
    expires_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    expiry_checked_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # 期限が近いことを知らせた段階（7d / 1d）。貼り直して期限が変わったら NULL に戻す
    expiry_notified_stage: Mapped[str | None] = mapped_column(String(8))
    # 期限の自動延長（spec「期限の自動延長」）。最初から有効。本人がオフにできる
    auto_extend: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=true()
    )
    last_extended_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # 延長がうまくいっていない理由。NULL=正常 / denied=このトークンでは更新できない（401・403）/ error=一時的な失敗
    extend_state: Mapped[str | None] = mapped_column(String(8))

    __table_args__ = (
        CheckConstraint("auth_kind IN ('token', 'oauth')", name="auth_kind_known"),
        CheckConstraint("status IN ('ok', 'invalid')", name="status_known"),
    )


class CanvasLinkCourse(Base):
    """連携した人が受講しているコース。どのトークンでそのコースが取れるかの判断に使う。"""

    __tablename__ = "canvas_link_courses"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("canvas_links.user_id", ondelete="CASCADE"), primary_key=True
    )
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True
    )


class AssignmentSource(Base):
    """どの取得元に課題が見えているか（spec「取得元が複数になることへの対応」）。

    source は "admin"（.env のトークン）か "user:<id>"（メンバーのトークン）。
    どの取得元にも見えなくなった時にだけ、課題に削除フラグを立てる。
    """

    __tablename__ = "assignment_sources"

    assignment_id: Mapped[str] = mapped_column(
        ForeignKey("assignments.id", ondelete="CASCADE"), primary_key=True
    )
    source: Mapped[str] = mapped_column(String(32), primary_key=True, index=True)
    # その取得元の人が Canvas で提出済みか
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # 採点結果が公開されたか・先生のコメントがあるか・再提出を求められているか
    graded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_feedback: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    redo_request: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # 上の3つを一度でも記録したか。最初の記録では通知を出さない（既にある採点で一斉に通知しない）
    flags_initialized: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class FeedbackEvent(Base):
    """採点・コメント・再提出の依頼が新しく付いたこと（spec「採点・コメント・再提出の通知」）。

    取得で「なし→あり」に変わった時に作り、通知ジョブが本人に送ったら notified_at を入れる。
    """

    __tablename__ = "feedback_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    assignment_id: Mapped[str] = mapped_column(
        ForeignKey("assignments.id", ondelete="CASCADE"), nullable=False
    )
    # graded / feedback / redo
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    notified_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (
        CheckConstraint("kind IN ('graded', 'feedback', 'redo')", name="kind_known"),
    )


class ScheduledSubmission(Base):
    """予約提出（解放されたら自動で提出する）。PDF は /data/scheduled/<id>/ に暗号化して置く。

    status: pending（待機中）/ submitting（提出中。next_try_at が期限の貸し出し）/ done / failed / cancelled。
    done・failed・cancelled になったらファイルは消す。同じ人・同じ課題につき1行まで。
    """

    __tablename__ = "scheduled_submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    assignment_id: Mapped[str] = mapped_column(
        ForeignKey("assignments.id", ondelete="CASCADE"), nullable=False
    )
    # 公開時刻の5秒後（UTC）。課題の公開時刻が動いたら、取り直す
    submit_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_try_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    file_names: Mapped[str] = mapped_column(Text, nullable=False)  # JSON の配列
    last_error: Mapped[str | None] = mapped_column(Text)
    notified_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (
        UniqueConstraint("user_id", "assignment_id", name="user_assignment"),
        CheckConstraint(
            "status IN ('pending', 'submitting', 'done', 'failed', 'cancelled')", name="status_known"
        ),
    )


class SyncState(Base):
    """最終取得時刻、失敗回数、現在の取得間隔などを入れる key-value。"""

    __tablename__ = "sync_state"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        UtcDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class TimetableRow(Base):
    """学部時間割（Google スプレッドシート）の 1 行。講義コードは Canvas の course_code の末尾と同じ。

    同じ (講義コード, 連番) が複数行あるシートがあるので nth（0 から）で区別する。
    シートから消えた行は消さずに is_active=False にする（変更の履歴と照合を壊さないため）。
    """

    __tablename__ = "timetable_rows"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    nth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dept: Mapped[str] = mapped_column(Text, nullable=False, default="")
    name: Mapped[str] = mapped_column(Text, nullable=False)
    teachers: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 開講期間の正規化した原文（4Q / 前学期 / 通年 / 前学期集中）と、そこから取った Q・前後
    period_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    quarter: Mapped[int | None] = mapped_column(Integer)
    half: Mapped[str | None] = mapped_column(String(8))
    intensive: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    slot_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    weekday: Mapped[str | None] = mapped_column(String(2))
    period_no: Mapped[int | None] = mapped_column(Integer)
    grade: Mapped[int | None] = mapped_column(Integer)
    campus: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 使用教室の原文と、解析結果（app/timetable.py の RoomSpec の JSON）
    rooms_raw: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rooms_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    rooms_json: Mapped[str] = mapped_column(Text, nullable=False)
    restriction: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_label: Mapped[str] = mapped_column(Text, nullable=False, default="")
    row_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    __table_args__ = (
        UniqueConstraint("year", "code", "seq", "nth", name="year_code_seq_nth"),
        CheckConstraint(
            "rooms_kind IN ('single', 'multi', 'per_quarter', 'online', 'tbd')",
            name="rooms_kind_known",
        ),
        CheckConstraint("quarter IS NULL OR quarter BETWEEN 1 AND 4", name="quarter_range"),
    )


class TimetableChange(Base):
    """時間割の変更の記録（取り込みのたびの差分）。通知と運営者の確認に使う。

    field: added（行が増えた）/ removed（行が消えた）/ rooms / slot / period / teachers
    notified_at: この変更を通知判定にかけた時刻。NULL のものだけが対象。
    """

    __tablename__ = "timetable_changes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    nth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    field: Mapped[str] = mapped_column(String(12), nullable=False)
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    detected_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    notified_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (
        CheckConstraint(
            "field IN ('added', 'removed', 'rooms', 'slot', 'period', 'teachers')",
            name="field_known",
        ),
    )


class SyllabusCourse(Base):
    """シラバス（大学の Campusmate の「シラバス参照」の複製）。講義コードは時間割・Canvas の course_code の末尾と同じ。

    取得は運営者が手元で行い、取り込みスクリプトで入れる（アプリが大学に問い合わせることはない）。
    各項目は画面の見出しごとの本文。見出しが想定外のものは extra_json に残す（完全な複製のため）。
    検索用の全文は syllabus_fts（FTS5、日本語向けの trigram）に入れる。
    """

    __tablename__ = "syllabus_courses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False, default="")
    teachers: Mapped[str] = mapped_column(Text, nullable=False, default="")
    dept: Mapped[str] = mapped_column(Text, nullable=False, default="")
    grade: Mapped[str] = mapped_column(Text, nullable=False, default="")
    credits: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 学期（第３クォーター など）と時間割（第３クォーター 火曜日 １時限 …）の原文
    term_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    slots_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 絞り込み用。"|3火1|3火2|" のように、Q・曜日・時限をつなげた印（無ければ空）
    slot_keys: Mapped[str] = mapped_column(Text, nullable=False, default="")
    quarters: Mapped[str] = mapped_column(String(16), nullable=False, default="")  # "34" など
    purpose: Mapped[str] = mapped_column(Text, nullable=False, default="")
    position: Mapped[str] = mapped_column(Text, nullable=False, default="")
    goals: Mapped[str] = mapped_column(Text, nullable=False, default="")
    grading: Mapped[str] = mapped_column(Text, nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    # 授業計画（回ごと）・教科書・参考書は JSON（[{no, teacher, body}] / [{title, publisher, ...}]）
    plan_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    textbooks_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    references_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # 教員連絡先など。検索や一覧には出さない
    contact: Mapped[str] = mapped_column(Text, nullable=False, default="")
    extra_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    # 一覧画面の行（開講期間・曜日時限など）
    list_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    __table_args__ = (UniqueConstraint("year", "code", name="year_code"),)


class AcademicDay(Base):
    """大学の授業日程（学年暦）の日。授業がない日・祝日だけど授業がある日・行事。

    祝日は holidays パッケージで出すので、ここには入れない（祝日に授業がある日だけ kind=class で入れる）。
    日付は日本時間。end_date までの期間（両端を含む）。
    """

    __tablename__ = "academic_days"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    start_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    end_date: Mapped[date] = mapped_column(Date, nullable=False)
    # no_class: 授業なし / class: 授業あり（祝日でも） / event: 行事（授業の有無は変えない）
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    title: Mapped[str] = mapped_column(String(60), nullable=False)
    # 別の曜日の授業を行う日（振替）。0=月〜4=金。kind=class の時だけ
    as_weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        CheckConstraint("kind IN ('no_class', 'class', 'event')", name="kind_known"),
        CheckConstraint("start_date <= end_date", name="start_before_end"),
        CheckConstraint("as_weekday IS NULL OR as_weekday BETWEEN 0 AND 4", name="as_weekday_range"),
    )


class PortalClassNotice(Base):
    """大学ポータルの教務掲示（学部全体）の休講・補講・時間割変更。講義コードで授業と結び付ける。

    key は一覧の行の値から作る印（同じ掲示かどうか）。詳細が取れたら detail_ok=True で code などが入る。
    一覧から消えたら gone_at を入れる（消さない）。対象の日より前に消えたものは取り消しとみなして使わない。
    日付は日本時間。is_range なら date_from〜date_to の間（その曜日の授業）、そうでなければ dates_json の日だけ。
    """

    __tablename__ = "portal_class_notices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    code: Mapped[str | None] = mapped_column(String(16), index=True)
    year: Mapped[int | None] = mapped_column(Integer)
    course_name: Mapped[str] = mapped_column(Text, nullable=False)
    slot_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    weekday: Mapped[str | None] = mapped_column(String(2))
    period_no: Mapped[int | None] = mapped_column(Integer)
    teachers: Mapped[str] = mapped_column(Text, nullable=False, default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    rooms_before: Mapped[str] = mapped_column(Text, nullable=False, default="")
    period_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    dates_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    is_range: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    date_from: Mapped[date | None] = mapped_column(Date)
    date_to: Mapped[date | None] = mapped_column(Date)
    new_period: Mapped[int | None] = mapped_column(Integer)
    new_slot_text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    new_rooms: Mapped[str] = mapped_column(Text, nullable=False, default="")
    new_teachers: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    makeup_info: Mapped[str] = mapped_column(Text, nullable=False, default="")
    remark: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sender: Mapped[str] = mapped_column(Text, nullable=False, default="")
    posted_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    detail_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    gone_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    # 通知判定にかけた時刻。NULL のものだけが対象
    notified_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (
        CheckConstraint("kind IN ('cancel', 'makeup', 'change')", name="kind_known"),
        CheckConstraint("period_no IS NULL OR period_no BETWEEN 1 AND 7", name="period_range"),
    )


class PortalMessage(Base):
    """大学ポータルに届いた「お知らせ」（運用者のアカウント）。学生呼出・伝言は保存しない。

    宛先の人数（学生）が少ないものは本人向けの可能性があるので、メンバーには出さない（visibility=auto の時）。
    visibility: auto（人数で決める）/ show（運用者が出すと決めた）/ hide（運用者が隠した）
    添付ファイルは取得の時に保存する（ポータルのファイルの番号はその時のログインでしか使えない）。
    """

    __tablename__ = "portal_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    msg_id: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    sender: Mapped[str] = mapped_column(Text, nullable=False, default="")
    received_at: Mapped[datetime | None] = mapped_column(UtcDateTime, index=True)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    urls_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    # [{name, file, filename, size}]。file は保存したファイル名（取れなかったら null）
    attachments_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    posted_from: Mapped[datetime | None] = mapped_column(UtcDateTime)
    posted_to: Mapped[datetime | None] = mapped_column(UtcDateTime)
    recipients_students: Mapped[int | None] = mapped_column(Integer)
    visibility: Mapped[str] = mapped_column(String(8), nullable=False, default="auto")
    detail_ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    fetched_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (
        CheckConstraint("visibility IN ('auto', 'show', 'hide')", name="visibility_known"),
    )


# spec「データモデル」のテーブル。テストで数と名前を確認する
EVENT_KINDS = ("personal", "members", "course")
EVENT_TAGS = ("midterm", "final", "cancel", "other")


class CalendarEvent(Base):
    """カレンダーの予定（spec「カレンダー」第2段階）。

    - personal：作った人だけに見える
    - members：作った人と、選ばれたメンバー（calendar_event_members）に見える
    - course：そのコースを選んでいる全員に見える。tag は中間・期末・休講・その他
    変えたり消したりできるのは作った人だけ（コースの予定は運用者も消せる）。日付・時刻は日本時間。
    """

    __tablename__ = "calendar_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), index=True)
    tag: Mapped[str | None] = mapped_column(String(8))
    # コースの休講で、どの時限か（無ければその日のそのコースの授業すべて）
    period_no: Mapped[int | None] = mapped_column(Integer)
    # シラバスの試験の目安から確定した中間・期末で、その目安の回（第何回）。その回の目安を出さなくなる
    exam_lesson: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(60), nullable=False)
    day: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    # "HH:MM"。start_time が無ければ終日
    start_time: Mapped[str | None] = mapped_column(String(5))
    end_time: Mapped[str | None] = mapped_column(String(5))
    place: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    memo: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    __table_args__ = (
        CheckConstraint("kind IN ('personal', 'members', 'course')", name="kind"),
        CheckConstraint("tag IS NULL OR tag IN ('midterm', 'final', 'cancel', 'other')", name="tag"),
        CheckConstraint("period_no IS NULL OR period_no BETWEEN 1 AND 7", name="period_no"),
    )


class CalendarEventMember(Base):
    """予定に選ばれたメンバー（作った人は入れない）。notified_at はプッシュで知らせた時刻（送らずに閉じた時も入る）。"""

    __tablename__ = "calendar_event_members"

    event_id: Mapped[int] = mapped_column(ForeignKey("calendar_events.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    notified_at: Mapped[datetime | None] = mapped_column(UtcDateTime)


class ExamHintDismissal(Base):
    """シラバスの試験の目安を「試験はない」として消した回。そのコースを選んでいる全員に効く（誰でも元に戻せる）。

    消した人の名前は画面に出さない。"""

    __tablename__ = "exam_hint_dismissals"

    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True)
    lesson_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class AdminViewLog(Base):
    """運用者が、メンバー本人の情報（学籍番号・メールなど）を見た・ログイン用コードを出した記録。

    誰のを見たかと日時だけで、見た中身は残さない。登録を消しても記録は残す（外部キーにしない）。
    """

    __tablename__ = "admin_view_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    admin_id: Mapped[int] = mapped_column(Integer, nullable=False)
    target_user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class IosDevice(Base):
    """iOS ネイティブアプリの端末と通知設定（docs/ios_design.md 第3章）。"""

    __tablename__ = "ios_devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    session_id: Mapped[int | None] = mapped_column(
        ForeignKey("sessions.id", ondelete="SET NULL"), unique=True
    )
    device_name: Mapped[str] = mapped_column(String(64), nullable=False, default="iPhone")
    notif_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="bark_all")
    apns_token: Mapped[str | None] = mapped_column(String(200))
    mute_web_push: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    local_horizon_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    local_state_hash: Mapped[str | None] = mapped_column(String(64))
    app_version: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime | None] = mapped_column(UtcDateTime)
    last_push_at: Mapped[datetime | None] = mapped_column(UtcDateTime)

    __table_args__ = (
        CheckConstraint(
            "notif_mode IN ('bark_all', 'hybrid', 'local_only')",
            name="ios_notif_mode",
        ),
    )


ALL_TABLES = (
    "admin_view_logs",
    "room_choices",
    "users",
    "sessions",
    "invites",
    "canvas_blocks",
    "canvas_identities",
    "device_codes",
    "push_subscriptions",
    "courses",
    "user_courses",
    "assignments",
    "user_assignment_state",
    "notifications",
    "sync_state",
    "canvas_links",
    "canvas_link_courses",
    "assignment_sources",
    "quarter_periods",
    "feedback_events",
    "unblocked_materials",
    "material_backups",
    "scheduled_submissions",
    "timetable_rows",
    "timetable_changes",
    "syllabus_courses",
    "quiz_result_snapshots",
    "quiz_monitor_states",
    "quiz_answer_notices",
    "patch_notices",
    "academic_days",
    "portal_class_notices",
    "portal_messages",
    "calendar_events",
    "calendar_event_members",
    "exam_hint_dismissals",
    "ios_devices",
    "quiz_auto_attempts",
)
