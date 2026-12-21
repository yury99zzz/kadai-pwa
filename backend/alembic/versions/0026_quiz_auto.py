"""Opt-in New Quizzes submission."""
from alembic import op
import sqlalchemy as sa

revision = "0026"
down_revision = "0025"


def upgrade():
    op.add_column("users", sa.Column("quiz_auto_submit", sa.Boolean(), nullable=False, server_default="0"))
    op.create_table("quiz_auto_attempts",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("assignment_id", sa.String(64), sa.ForeignKey("assignments.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False))


def downgrade():
    op.drop_table("quiz_auto_attempts")
    op.drop_column("users", "quiz_auto_submit")
