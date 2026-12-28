"""既定値や旧設定を、説明を読んだ本人の選択として引き継がない。"""
from alembic import op
import sqlalchemy as sa

revision = "0034"
down_revision = "0033"


def upgrade():
    op.add_column("users", sa.Column("quiz_consent_at", sa.DateTime(timezone=True)))
    op.add_column("users", sa.Column("quiz_consent_version", sa.Integer()))
    op.execute("UPDATE users SET quiz_data_consent = NULL, quiz_share_answers = 0")


def downgrade():
    op.drop_column("users", "quiz_consent_version")
    op.drop_column("users", "quiz_consent_at")
