"""トークンの期限の自動延長：canvas_links.auto_extend・last_extended_at・extend_state

spec「トークンの期限」の「期限の自動延長」。すでに連携している人も、最初から有効（auto_extend=true）にする。

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-26 21:00:00.000000
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0014"
down_revision: Union[str, None] = "0013"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("canvas_links", schema=None) as batch_op:
        batch_op.add_column(sa.Column("auto_extend", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch_op.add_column(sa.Column("last_extended_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("extend_state", sa.String(length=8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("canvas_links", schema=None) as batch_op:
        batch_op.drop_column("extend_state")
        batch_op.drop_column("last_extended_at")
        batch_op.drop_column("auto_extend")
