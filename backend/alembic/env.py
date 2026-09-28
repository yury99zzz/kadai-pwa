"""Alembic の設定。接続先は app.config（.env）から読む。"""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context

from app.config import get_settings
from app.db import create_db_engine
from app.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _render_item(type_: str, obj: object, autogen_context: object) -> str | bool:
    """UtcDateTime は app のコードに依存しない sa.DateTime(timezone=True) として出す。"""
    from app.models import UtcDateTime

    if type_ == "type" and isinstance(obj, UtcDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def _url() -> str:
    # -x db_url=... で上書きできるようにする（テスト用）
    return context.get_x_argument(as_dictionary=True).get("db_url") or get_settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        render_item=_render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_db_engine(_url())
    with engine.connect() as connection:
        # SQLite の batch はテーブルを作り直す（DROP TABLE → 作成 → コピー）。外部キーが
        # 有効なままだと DROP TABLE users で ON DELETE CASCADE が働き、sessions や
        # user_assignment_state などが全員分消える。マイグレーションの間だけ切る。
        # PRAGMA foreign_keys はトランザクションの外でしか効かないので、ここで実行して確定する
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # SQLite は ALTER TABLE が弱いので、変更は一時テーブル経由で行う
            render_as_batch=True,
            render_item=_render_item,
        )
        with context.begin_transaction():
            context.run_migrations()
            # 外部キーを切っている間に壊れた参照ができていないか確かめる
            broken = connection.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
            if broken:
                raise RuntimeError(f"マイグレーション後に外部キーの不整合: {broken[:10]}")
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
