"""iOS ネイティブアプリ用の端末・Bark E2EE 通知設定テーブル (ios_devices) を追加する。"""

from alembic import op
import sqlalchemy as sa

revision = "0025"
down_revision = "0024"
branch_labels = depends_on = None

DT = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "ios_devices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            sa.Integer(),
            sa.ForeignKey("sessions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("device_name", sa.String(length=64), nullable=False, server_default="iPhone"),
        sa.Column("notif_mode", sa.String(length=16), nullable=False, server_default="bark_all"),
        sa.Column("bark_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("bark_device_key_enc", sa.Text(), nullable=True),
        sa.Column("bark_cipher_key_enc", sa.Text(), nullable=True),
        sa.Column("mute_web_push", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("local_horizon_at", DT, nullable=True),
        sa.Column("local_state_hash", sa.String(length=64), nullable=True),
        sa.Column("app_version", sa.String(length=32), nullable=True),
        sa.Column("created_at", DT, nullable=False),
        sa.Column("last_seen_at", DT, nullable=True),
        sa.Column("last_push_at", DT, nullable=True),
        sa.UniqueConstraint("session_id", name="uq_ios_devices_session_id"),
        sa.CheckConstraint(
            "notif_mode IN ('bark_all', 'hybrid', 'local_only')",
            name="ck_ios_devices_ios_notif_mode",
        ),
    )
    op.create_index("ix_ios_devices_user_id", "ios_devices", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_ios_devices_user_id", table_name="ios_devices")
    op.drop_table("ios_devices")
