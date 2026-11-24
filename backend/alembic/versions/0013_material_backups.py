"""授業資料のバックアップ：material_backups

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-24 12:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0013"
down_revision: Union[str, None] = "0012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "material_backups",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("canvas_file_id", sa.Integer(), nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("content_type", sa.Text(), nullable=True),
        sa.Column("signature", sa.Text(), nullable=False),
        sa.Column("stored_name", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["course_id"], ["courses.id"], name=op.f("fk_material_backups_course_id_courses"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_material_backups")),
        sa.UniqueConstraint("canvas_file_id", "signature", name=op.f("uq_material_backups_file_signature")),
    )
    with op.batch_alter_table("material_backups", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_material_backups_course_id"), ["course_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("material_backups", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_material_backups_course_id"))
    op.drop_table("material_backups")
