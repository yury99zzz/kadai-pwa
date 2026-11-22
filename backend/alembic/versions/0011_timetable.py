"""学部時間割（Google スプレッドシート）の取り込み：timetable_rows / timetable_changes

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-22 14:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0011"
down_revision: Union[str, None] = "0010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "timetable_rows",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("nth", sa.Integer(), nullable=False),
        sa.Column("dept", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("teachers", sa.Text(), nullable=False),
        sa.Column("period_text", sa.Text(), nullable=False),
        sa.Column("quarter", sa.Integer(), nullable=True),
        sa.Column("half", sa.String(length=8), nullable=True),
        sa.Column("intensive", sa.Boolean(), nullable=False),
        sa.Column("slot_text", sa.Text(), nullable=False),
        sa.Column("weekday", sa.String(length=2), nullable=True),
        sa.Column("period_no", sa.Integer(), nullable=True),
        sa.Column("grade", sa.Integer(), nullable=True),
        sa.Column("campus", sa.Text(), nullable=False),
        sa.Column("rooms_raw", sa.Text(), nullable=False),
        sa.Column("rooms_kind", sa.String(length=16), nullable=False),
        sa.Column("rooms_json", sa.Text(), nullable=False),
        sa.Column("restriction", sa.Text(), nullable=False),
        sa.Column("updated_label", sa.Text(), nullable=False),
        sa.Column("row_hash", sa.String(length=64), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "rooms_kind IN ('single', 'multi', 'per_quarter', 'online', 'tbd')",
            name=op.f("ck_timetable_rows_rooms_kind_known"),
        ),
        sa.CheckConstraint(
            "quarter IS NULL OR quarter BETWEEN 1 AND 4",
            name=op.f("ck_timetable_rows_quarter_range"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_timetable_rows")),
        sa.UniqueConstraint("year", "code", "seq", "nth", name=op.f("uq_timetable_rows_year_code_seq_nth")),
    )
    with op.batch_alter_table("timetable_rows", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_timetable_rows_code"), ["code"], unique=False)

    op.create_table(
        "timetable_changes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("nth", sa.Integer(), nullable=False),
        sa.Column("field", sa.String(length=12), nullable=False),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "field IN ('added', 'removed', 'rooms', 'slot', 'period', 'teachers')",
            name=op.f("ck_timetable_changes_field_known"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_timetable_changes")),
    )
    with op.batch_alter_table("timetable_changes", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_timetable_changes_code"), ["code"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("timetable_changes", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_timetable_changes_code"))
    op.drop_table("timetable_changes")
    with op.batch_alter_table("timetable_rows", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_timetable_rows_code"))
    op.drop_table("timetable_rows")
