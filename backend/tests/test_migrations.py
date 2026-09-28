"""マイグレーションで spec「データモデル」の10テーブルができることを確認する。

手動でテーブルを作らず、必ず Alembic 経由で作られることをここで担保する。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from app.models import ALL_TABLES

BACKEND_DIR = Path(__file__).resolve().parent.parent


def _alembic_upgrade(db_path: Path) -> None:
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


@pytest.fixture(scope="module")
def migrated_db(tmp_path_factory: pytest.TempPathFactory) -> str:
    db_path = tmp_path_factory.mktemp("db") / "test.db"
    _alembic_upgrade(db_path)
    return f"sqlite:///{db_path.as_posix()}"


def test_全テーブルができる(migrated_db: str) -> None:
    engine = create_engine(migrated_db)
    names = set(inspect(engine).get_table_names())
    engine.dispose()
    missing = set(ALL_TABLES) - names
    assert not missing, f"できていないテーブル: {sorted(missing)}"
    # alembic_version 以外に余計なテーブルがないこと
    assert names - {"alembic_version"} == set(ALL_TABLES)
    assert len(ALL_TABLES) == 10


def test_notifications_の一意キー(migrated_db: str) -> None:
    engine = create_engine(migrated_db)
    uniques = inspect(engine).get_unique_constraints("notifications")
    engine.dispose()
    cols = [set(u["column_names"]) for u in uniques]
    assert {"user_id", "assignment_id", "kind", "due_at_snapshot"} in cols


def test_sqlite_のWALとbusy_timeout(tmp_path: Path) -> None:
    """spec「システム構成・技術スタック」：WAL モードと busy_timeout 5秒。"""
    from app.db import create_db_engine

    engine = create_db_engine(f"sqlite:///{(tmp_path / 'pragma.db').as_posix()}")
    with engine.connect() as conn:
        assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 5000
        assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
    engine.dispose()


def test_healthz() -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as client:
        res = client.get("/healthz")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}
