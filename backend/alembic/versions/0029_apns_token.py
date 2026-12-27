"""iOS 端末の APNs の通知先（端末トークン）。"""
from alembic import op
import sqlalchemy as sa

revision = "0029"
down_revision = "0028"


def upgrade():
    op.add_column("ios_devices", sa.Column("apns_token", sa.String(200), nullable=True))


def downgrade():
    with op.batch_alter_table("ios_devices") as batch:
        batch.drop_column("apns_token")
