"""小テストの受験条件の変更を記録する。"""
from alembic import op
import sqlalchemy as sa

revision = "0030"
down_revision = "0029"


def upgrade():
    op.add_column("assignments", sa.Column("quiz_fingerprint", sa.String(64)))
    op.add_column("assignments", sa.Column("quiz_version", sa.Integer(), nullable=False, server_default="0"))


def downgrade():
    with op.batch_alter_table("assignments") as batch:
        batch.drop_column("quiz_version")
        batch.drop_column("quiz_fingerprint")
