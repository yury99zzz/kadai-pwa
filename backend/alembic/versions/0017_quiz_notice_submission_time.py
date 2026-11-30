"""Track actual submission time to suppress historical quiz notifications."""
from alembic import op
import sqlalchemy as sa

revision = "0017"
down_revision = "0016"
branch_labels = depends_on = None


def upgrade():
    op.add_column("quiz_result_snapshots", sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("quiz_result_snapshots", "submitted_at")
