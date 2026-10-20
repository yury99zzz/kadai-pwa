"""連携ごとに過去の課題の提出状況をさかのぼって反映した時刻：canvas_links.backfilled_at

NULL の連携は、次の通常取得で1回だけ過去の課題（締切が過ぎたもの）の提出状況を取る。

Revision ID: 0009
Revises: 0008
Create Date: 2026-10-20 10:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0009"
down_revision: Union[str, None] = "0008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("canvas_links", schema=None) as batch_op:
        batch_op.add_column(sa.Column("backfilled_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("canvas_links", schema=None) as batch_op:
        batch_op.drop_column("backfilled_at")
