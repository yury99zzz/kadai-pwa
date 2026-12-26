"""教室が分かれる授業で、本人が選んだ教室。"""
from alembic import op
import sqlalchemy as sa

revision = "0028"
down_revision = "0027"


def upgrade():
    op.create_table(
        "room_choices",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("course_id", sa.Integer(), sa.ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("options", sa.String(255), primary_key=True),
        sa.Column("room", sa.String(128), nullable=False),
    )


def downgrade():
    op.drop_table("room_choices")
