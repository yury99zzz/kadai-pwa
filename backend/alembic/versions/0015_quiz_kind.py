"""小テストの種類：assignments.quiz_kind

new（New Quizzes）/ classic（クラシッククイズ）/ none（小テストではない）。NULL は「まだ詳細を取っていない」。
NULL の課題は、次の取得の詳細取得で埋まる（1回に取る件数に上限があるので、少しずつ）。

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-26 23:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0015"
down_revision: Union[str, None] = "0014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("assignments", schema=None) as batch_op:
        batch_op.add_column(sa.Column("quiz_kind", sa.String(length=8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("assignments", schema=None) as batch_op:
        batch_op.drop_column("quiz_kind")
