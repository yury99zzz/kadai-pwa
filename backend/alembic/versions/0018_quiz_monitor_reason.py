"""Record why quiz result monitoring is excluded or slowed down."""
from alembic import op
import sqlalchemy as sa

revision = "0018"
down_revision = "0017"
branch_labels = depends_on = None


def upgrade():
    op.add_column("quiz_result_snapshots", sa.Column("monitor_reason", sa.String(64), nullable=True))


def downgrade():
    op.drop_column("quiz_result_snapshots", "monitor_reason")
