"""シラバスの試験の目安：確定した中間・期末の予定に目安の回を持たせ、「試験はない」として消した回を残す。"""

from alembic import op
import sqlalchemy as sa

revision = "0024"
down_revision = "0023"
branch_labels = depends_on = None

DT = sa.DateTime(timezone=True)


def upgrade():
    op.add_column("calendar_events", sa.Column("exam_lesson", sa.Integer(), nullable=True))
    op.create_table(
        "exam_hint_dismissals",
        sa.Column("course_id", sa.Integer(), sa.ForeignKey("courses.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("lesson_no", sa.Integer(), primary_key=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", DT, nullable=False),
    )


def downgrade():
    op.drop_table("exam_hint_dismissals")
    with op.batch_alter_table("calendar_events") as batch:
        batch.drop_column("exam_lesson")
