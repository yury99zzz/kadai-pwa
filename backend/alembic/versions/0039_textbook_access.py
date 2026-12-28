"""既存の利用者に教科書の閲覧を許可する。"""
from alembic import op
import sqlalchemy as sa

revision = "0039"
down_revision = "0038"


def upgrade():
    op.add_column("users", sa.Column("textbook_allowed", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.execute("UPDATE users SET textbook_allowed = TRUE")


def downgrade():
    op.drop_column("users", "textbook_allowed")
