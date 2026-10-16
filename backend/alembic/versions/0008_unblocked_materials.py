"""解答表示版の授業資料：unblocked_materials

Revision ID: 0008
Revises: 0007
Create Date: 2026-10-16 18:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "unblocked_materials",
        sa.Column("canvas_file_id", sa.Integer(), autoincrement=False, nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=True),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column("removed_count", sa.Integer(), nullable=False),
        sa.Column("stored_name", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('done', 'none', 'skip')", name=op.f("ck_unblocked_materials_status_known")),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], name=op.f("fk_unblocked_materials_course_id_courses"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("canvas_file_id", name=op.f("pk_unblocked_materials")),
    )
    with op.batch_alter_table("unblocked_materials", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_unblocked_materials_course_id"), ["course_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("unblocked_materials", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_unblocked_materials_course_id"))
    op.drop_table("unblocked_materials")
