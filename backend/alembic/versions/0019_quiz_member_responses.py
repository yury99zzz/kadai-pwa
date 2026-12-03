"""小テストの「みんなの回答」用に、提出済みの人の回答と得点を保存する列を足す。"""
from alembic import op
import sqlalchemy as sa

revision = "0019"
down_revision = "0018"
branch_labels = depends_on = None


def upgrade():
    # 設問ごとの本人の回答（表示用の文字列）の JSON。NULL は未取得
    op.add_column("quiz_result_snapshots", sa.Column("responses", sa.Text(), nullable=True))
    op.add_column("quiz_result_snapshots", sa.Column("score", sa.Float(), nullable=True))
    op.add_column("quiz_result_snapshots", sa.Column("points_possible", sa.Float(), nullable=True))


def downgrade():
    op.drop_column("quiz_result_snapshots", "points_possible")
    op.drop_column("quiz_result_snapshots", "score")
    op.drop_column("quiz_result_snapshots", "responses")
