"""削除された利用者の再登録と運用者の再発行を防ぐ。"""
from alembic import op
import sqlalchemy as sa

revision = "0035"
down_revision = "0034"


def upgrade():
    op.create_table("canvas_blocks", sa.Column("canvas_user_id", sa.Integer, primary_key=True))
    op.execute("""
        INSERT OR IGNORE INTO sync_state (key, value, updated_at)
        SELECT 'registration_started', (SELECT COALESCE(MAX(id), 0) FROM users), CURRENT_TIMESTAMP
        WHERE EXISTS (SELECT 1 FROM users) OR EXISTS (SELECT 1 FROM invites WHERE used_count > 0)
    """)


def downgrade():
    op.drop_table("canvas_blocks")
