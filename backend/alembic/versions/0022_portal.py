"""大学ポータルの取り込み：教務掲示（休講・補講・時間割変更）と、大学からのお知らせ。"""

from alembic import op
import sqlalchemy as sa

revision = "0022"
down_revision = "0021"
branch_labels = depends_on = None

DT = sa.DateTime(timezone=True)


def upgrade():
    op.create_table(
        "portal_class_notices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("key", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(8), nullable=False),
        sa.Column("code", sa.String(16), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("course_name", sa.Text(), nullable=False),
        sa.Column("slot_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("weekday", sa.String(2), nullable=True),
        sa.Column("period_no", sa.Integer(), nullable=True),
        sa.Column("teachers", sa.Text(), nullable=False, server_default=""),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("rooms_before", sa.Text(), nullable=False, server_default=""),
        sa.Column("period_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("dates_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("is_range", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("date_from", sa.Date(), nullable=True),
        sa.Column("date_to", sa.Date(), nullable=True),
        sa.Column("new_period", sa.Integer(), nullable=True),
        sa.Column("new_slot_text", sa.Text(), nullable=False, server_default=""),
        sa.Column("new_rooms", sa.Text(), nullable=False, server_default=""),
        sa.Column("new_teachers", sa.Text(), nullable=False, server_default=""),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("makeup_info", sa.Text(), nullable=False, server_default=""),
        sa.Column("remark", sa.Text(), nullable=False, server_default=""),
        sa.Column("sender", sa.Text(), nullable=False, server_default=""),
        sa.Column("posted_at", DT, nullable=True),
        sa.Column("detail_ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("first_seen_at", DT, nullable=False),
        sa.Column("last_seen_at", DT, nullable=False),
        sa.Column("gone_at", DT, nullable=True),
        sa.Column("notified_at", DT, nullable=True),
        sa.UniqueConstraint("key", name=op.f("uq_portal_class_notices_key")),
        sa.CheckConstraint("kind IN ('cancel', 'makeup', 'change')", name=op.f("ck_portal_class_notices_kind_known")),
        sa.CheckConstraint(
            "period_no IS NULL OR period_no BETWEEN 1 AND 7", name=op.f("ck_portal_class_notices_period_range")
        ),
    )
    op.create_index(op.f("ix_portal_class_notices_code"), "portal_class_notices", ["code"])

    op.create_table(
        "portal_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("msg_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("sender", sa.Text(), nullable=False, server_default=""),
        sa.Column("received_at", DT, nullable=True),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("urls_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("attachments_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("posted_from", DT, nullable=True),
        sa.Column("posted_to", DT, nullable=True),
        sa.Column("recipients_students", sa.Integer(), nullable=True),
        sa.Column("visibility", sa.String(8), nullable=False, server_default="auto"),
        sa.Column("detail_ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("first_seen_at", DT, nullable=False),
        sa.Column("fetched_at", DT, nullable=True),
        sa.UniqueConstraint("msg_id", name=op.f("uq_portal_messages_msg_id")),
        sa.CheckConstraint(
            "visibility IN ('auto', 'show', 'hide')", name=op.f("ck_portal_messages_visibility_known")
        ),
    )
    op.create_index(op.f("ix_portal_messages_received_at"), "portal_messages", ["received_at"])


def downgrade():
    op.drop_index(op.f("ix_portal_messages_received_at"), table_name="portal_messages")
    op.drop_table("portal_messages")
    op.drop_index(op.f("ix_portal_class_notices_code"), table_name="portal_class_notices")
    op.drop_table("portal_class_notices")
