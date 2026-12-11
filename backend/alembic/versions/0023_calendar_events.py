"""カレンダーの予定（第2段階）：自分だけ・メンバーと・コースの予定と、選ばれたメンバー。予定に入れられた時の通知の設定。"""

from alembic import op
import sqlalchemy as sa

revision = "0023"
down_revision = "0022"
branch_labels = depends_on = None

DT = sa.DateTime(timezone=True)


def upgrade():
    op.add_column("users", sa.Column("notify_calendar", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.create_table(
        "calendar_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("creator_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("course_id", sa.Integer(), sa.ForeignKey("courses.id", ondelete="CASCADE"), nullable=True),
        sa.Column("tag", sa.String(8), nullable=True),
        sa.Column("period_no", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(60), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("start_time", sa.String(5), nullable=True),
        sa.Column("end_time", sa.String(5), nullable=True),
        sa.Column("place", sa.String(60), nullable=False, server_default=""),
        sa.Column("memo", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", DT, nullable=False),
        sa.Column("updated_at", DT, nullable=False),
        sa.CheckConstraint("kind IN ('personal', 'members', 'course')", name=op.f("ck_calendar_events_kind")),
        sa.CheckConstraint(
            "tag IS NULL OR tag IN ('midterm', 'final', 'cancel', 'other')", name=op.f("ck_calendar_events_tag")
        ),
        sa.CheckConstraint("period_no IS NULL OR period_no BETWEEN 1 AND 7", name=op.f("ck_calendar_events_period_no")),
    )
    op.create_index(op.f("ix_calendar_events_creator_id"), "calendar_events", ["creator_id"])
    op.create_index(op.f("ix_calendar_events_course_id"), "calendar_events", ["course_id"])
    op.create_index(op.f("ix_calendar_events_day"), "calendar_events", ["day"])
    op.create_table(
        "calendar_event_members",
        sa.Column(
            "event_id", sa.Integer(), sa.ForeignKey("calendar_events.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", DT, nullable=False),
        sa.Column("notified_at", DT, nullable=True),
    )
    op.create_index(op.f("ix_calendar_event_members_user_id"), "calendar_event_members", ["user_id"])


def downgrade():
    op.drop_index(op.f("ix_calendar_event_members_user_id"), table_name="calendar_event_members")
    op.drop_table("calendar_event_members")
    op.drop_index(op.f("ix_calendar_events_day"), table_name="calendar_events")
    op.drop_index(op.f("ix_calendar_events_course_id"), table_name="calendar_events")
    op.drop_index(op.f("ix_calendar_events_creator_id"), table_name="calendar_events")
    op.drop_table("calendar_events")
    op.drop_column("users", "notify_calendar")
