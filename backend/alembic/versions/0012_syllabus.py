"""シラバスの複製と全文検索：syllabus_courses / syllabus_fts（FTS5 trigram）

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-22 16:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0012"
down_revision: Union[str, None] = "0011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "syllabus_courses",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("year", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=16), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("name_en", sa.Text(), nullable=False),
        sa.Column("teachers", sa.Text(), nullable=False),
        sa.Column("dept", sa.Text(), nullable=False),
        sa.Column("grade", sa.Text(), nullable=False),
        sa.Column("credits", sa.Text(), nullable=False),
        sa.Column("term_text", sa.Text(), nullable=False),
        sa.Column("slots_text", sa.Text(), nullable=False),
        sa.Column("slot_keys", sa.Text(), nullable=False),
        sa.Column("quarters", sa.String(length=16), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("position", sa.Text(), nullable=False),
        sa.Column("goals", sa.Text(), nullable=False),
        sa.Column("grading", sa.Text(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("plan_json", sa.Text(), nullable=False),
        sa.Column("textbooks_json", sa.Text(), nullable=False),
        sa.Column("references_json", sa.Text(), nullable=False),
        sa.Column("contact", sa.Text(), nullable=False),
        sa.Column("extra_json", sa.Text(), nullable=False),
        sa.Column("list_text", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_syllabus_courses")),
        sa.UniqueConstraint("year", "code", name=op.f("uq_syllabus_courses_year_code")),
    )
    with op.batch_alter_table("syllabus_courses", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_syllabus_courses_code"), ["code"], unique=False)

    # 全文検索。日本語は単語の区切りがないので trigram（3 文字ずつ）で引く。rowid = syllabus_courses.id。
    # 行の出し入れは取り込み側（app/syllabus.py）が行う
    op.execute(
        "CREATE VIRTUAL TABLE syllabus_fts USING fts5("
        "name, teachers, body, tokenize='trigram')"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS syllabus_fts")
    with op.batch_alter_table("syllabus_courses", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_syllabus_courses_code"))
    op.drop_table("syllabus_courses")
