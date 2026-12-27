"""Remember quiz limits and graded attempts."""
from alembic import op
import sqlalchemy as sa

revision = "0032"
down_revision = "0031"


def upgrade():
    op.add_column("assignments", sa.Column("quiz_conditions", sa.JSON()))
    op.add_column("quiz_result_snapshots", sa.Column("graded_conditions", sa.JSON()))


def downgrade():
    op.drop_column("quiz_result_snapshots", "graded_conditions")
    op.drop_column("assignments", "quiz_conditions")
