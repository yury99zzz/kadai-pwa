"""テスト共通の準備。

テーブルは必ず Alembic のマイグレーションで作る（手動で create_all しない）。
各テストはトランザクションを巻き戻すので、互いに影響しない。
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine
from sqlalchemy.orm import Session, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="session")
def migrated_engine(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Engine]:
    db_path = tmp_path_factory.mktemp("db") / "test.db"
    url = f"sqlite:///{db_path.as_posix()}"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-x", f"db_url={url}", "upgrade", "head"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, f"alembic upgrade head が失敗した:\n{result.stderr}"

    # 本番と同じ PRAGMA（外部キー有効・WAL・busy_timeout）で接続する
    from app.db import create_db_engine

    engine = create_db_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture
def db_connection(migrated_engine: Engine) -> Iterator[Connection]:
    """1テスト = 1トランザクション。最後に巻き戻すのでテスト同士が影響しない。"""
    connection = migrated_engine.connect()
    transaction = connection.begin()
    try:
        yield connection
    finally:
        transaction.rollback()
        connection.close()


@pytest.fixture
def db(db_connection: Connection) -> Iterator[Session]:
    session = sessionmaker(bind=db_connection, autoflush=False, expire_on_commit=False)()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def session_factory(db_connection: Connection) -> sessionmaker:
    """アプリの起動処理やジョブに渡す、テスト用のセッション工場。"""
    return sessionmaker(bind=db_connection, autoflush=False, expire_on_commit=False)


def existing_login(client, name):
    """移行前から利用中で、共通授業も選択済みの端末を用意する。"""
    from sqlalchemy import select
    from app.api.auth import issue_device_code, DEVICE_CODE_TTL
    from app.db import get_db
    from app.models import Course, User, UserCourse

    db = client.app.dependency_overrides[get_db]()
    user = User(display_name=name, is_admin=db.scalar(select(User.id)) is None)
    db.add(user)
    db.flush()
    for course in db.scalars(select(Course).where(Course.is_default, ~Course.is_hidden, Course.is_active)):
        db.add(UserCourse(user_id=user.id, course_id=course.id))
    db.flush()
    from app.course_selection import auto_select_for_user
    from app.terms import current_quarter_from_db
    auto_select_for_user(db, user, current_quarter_from_db(db))
    code = issue_device_code(db, user.id, DEVICE_CODE_TTL)
    db.commit()
    return client.post("/api/device-login", json={"code": code.code})
