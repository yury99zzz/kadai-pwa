"""移行時点の既存会員は従来の回答共有設定を維持。新規登録は未選択から始める。"""
import sqlalchemy as sa
from alembic import op

revision = "0033"
down_revision = "0032"


def upgrade():
    op.add_column("users", sa.Column("quiz_data_consent", sa.Boolean(), nullable=True))
    op.execute("UPDATE users SET quiz_data_consent = quiz_share_answers")


def downgrade():
    op.drop_column("users", "quiz_data_consent")
