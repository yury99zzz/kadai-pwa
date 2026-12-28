"""連携を解除した後でも、削除した利用者の再登録を防げるようにする。"""
from alembic import op
import sqlalchemy as sa

revision = "0037"
down_revision = "0036"


def upgrade():
    op.create_table(
        "canvas_identities",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("canvas_user_id", sa.Integer, primary_key=True),
    )
    op.execute("INSERT INTO canvas_identities (user_id, canvas_user_id) SELECT user_id, canvas_user_id FROM canvas_links")


def downgrade():
    op.drop_table("canvas_identities")
