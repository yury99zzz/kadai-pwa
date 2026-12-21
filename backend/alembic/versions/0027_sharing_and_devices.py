"""小テストの回答を名前つきで見せるかの本人の設定、通知の送り先とログイン（端末）のつながり、運用者の閲覧の記録。

quiz_share_answers の初期値はオン（これまでの動きのまま）。
"""
from alembic import op
import sqlalchemy as sa

revision = "0027"
down_revision = "0026"


def upgrade():
    op.add_column("users", sa.Column("quiz_share_answers", sa.Boolean(), nullable=False, server_default="1"))
    # SQLite は ALTER TABLE で外部キーを足せないので、列だけ足す（消す時はアプリが合わせて消す）
    op.add_column("push_subscriptions", sa.Column("session_id", sa.Integer(), nullable=True))
    # 誰のを見たかの記録は、登録を消しても残す（外部キーにしない）
    op.create_table(
        "admin_view_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("admin_id", sa.Integer(), nullable=False),
        sa.Column("target_user_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )


def downgrade():
    op.drop_table("admin_view_logs")
    op.drop_column("push_subscriptions", "session_id")
    op.drop_column("users", "quiz_share_answers")
