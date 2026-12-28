"""iOSアプリで発行したセッションを記録する。"""
from alembic import op
import sqlalchemy as sa

revision = "0038"
down_revision = "0037"


def upgrade():
    op.add_column("sessions", sa.Column("is_ios", sa.Boolean(), nullable=False, server_default="0"))
    # 発行元が不明な既存セッションはWebでの利用を維持する。
    op.execute("UPDATE sessions SET is_ios = TRUE WHERE id IN (SELECT session_id FROM ios_devices)")


def downgrade():
    op.drop_column("sessions", "is_ios")
