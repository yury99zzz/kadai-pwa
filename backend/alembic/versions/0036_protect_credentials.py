"""端末追加コードを失効させ、通知の認証鍵を暗号化する。"""
from alembic import op
import sqlalchemy as sa

from app.canvas.token_crypto import decrypt_token, encrypt_token, is_available
from app.config import get_settings
from app.security import hash_token

revision = "0036"
down_revision = "0035"


def resize_codes(size):
    op.execute("DELETE FROM device_codes")
    with op.batch_alter_table("device_codes") as batch:
        batch.alter_column("code", type_=sa.String(size), existing_type=sa.String(16 if size == 64 else 64))


def upgrade():
    resize_codes(64)
    op.add_column("push_subscriptions", sa.Column("auth_digest", sa.String(64)))
    key = get_settings().canvas_token_key
    if not is_available(key):
        return
    db = op.get_bind()
    for row in db.execute(sa.text("SELECT id, auth FROM push_subscriptions")).all():
        db.execute(sa.text("UPDATE push_subscriptions SET auth=:enc, auth_digest=:digest WHERE id=:id"),
                   dict(enc=encrypt_token(row.auth, key), digest=hash_token(row.auth), id=row.id))


def downgrade():
    db = op.get_bind()
    key = get_settings().canvas_token_key
    for row in db.execute(sa.text("SELECT id, auth FROM push_subscriptions WHERE auth_digest IS NOT NULL")).all():
        db.execute(sa.text("UPDATE push_subscriptions SET auth=:raw WHERE id=:id"),
                   dict(raw=decrypt_token(row.auth, key), id=row.id))
    op.drop_column("push_subscriptions", "auth_digest")
    resize_codes(16)
