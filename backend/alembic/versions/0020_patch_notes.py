"""パッチノートの通知：通知した記録と、通知を受け取る設定。"""
from alembic import op
import sqlalchemy as sa

revision = "0020"
down_revision = "0019"
branch_labels = depends_on = None


def upgrade():
    op.add_column("users", sa.Column("notify_patch", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table(
        "patch_notices",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("patch_id", sa.String(64), primary_key=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("patch_notices")
    op.drop_column("users", "notify_patch")
