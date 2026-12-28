"""マイグレーションで spec「データモデル」のテーブルができることを確認する。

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


def _alembic(db_path: Path, *args: str) -> None:
    url = f"sqlite:///{db_path.as_posix()}"
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-x", f"db_url={url}", *args],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert result.returncode == 0, f"alembic {' '.join(args)} が失敗した:\n{result.stderr}"


def _alembic_upgrade(db_path: Path) -> None:
    _alembic(db_path, "upgrade", "head")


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
    # 全文検索の仮想テーブル（syllabus_fts）と、FTS5 が自動で作る補助テーブルは数えない
    names = {n for n in names if not n.startswith("syllabus_fts")}
    assert names - {"alembic_version"} == set(ALL_TABLES)
    # MVP の11個 + メンバーのCanvas連携の4個 + 採点などの通知の1個 + 解答表示版の1個 + 予約提出の1個 + 時間割の2個 + シラバスの1個 + 授業資料のバックアップの1個
    # 小テスト結果の監視・共有通知で3個追加（0016）。
    # 大学の授業日程（学年暦）で1個追加（0021）。
    # 大学ポータルの教務掲示・お知らせで2個追加（0022）。
    # カレンダーの予定と、選ばれたメンバーで2個追加（0023）。
    # シラバスの試験の目安を消した回で1個追加（0024）。
    # iOS の端末設定（0025）。
    # 小テスト自動提出の実行履歴（0026）。
    # 運用者がメンバーの情報を見た記録で1個追加（0027）。
    # 分かれる教室の本人の選択で1個追加（0028）。
        # 削除した人のブロック（0035）と、連携したことのある Canvas のID（0037）。
    assert len(ALL_TABLES) == 38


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


def test_0003_既存データを埋めてから上げ下げできる(tmp_path: Path) -> None:
    """既存の課題は取得元 admin、既存の提出済みは manual になる。下げて上げ直せる。"""
    db_path = tmp_path / "data.db"
    _alembic(db_path, "upgrade", "0002")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, display_name, is_admin, notify_24h, notify_3h, notify_1h,"
            " notify_new, quiet_start, quiet_end, created_at)"
            " VALUES (1, 'a', 1, 1, 1, 1, 1, 0, 7, '2026-09-28 00:00:00')"
        ))
        conn.execute(text(
            "INSERT INTO courses (id, name, is_hidden, is_default, first_synced_at, is_active)"
            " VALUES (10, 'c', 0, 0, '2026-09-28 00:00:00', 1)"
        ))
        for aid, deleted in (("assignment:1", None), ("assignment:2", "2026-09-28 01:00:00")):
            conn.execute(
                text(
                    "INSERT INTO assignments (id, course_id, type, title, first_seen_at, deleted_at)"
                    " VALUES (:id, 10, 'assignment', 't', '2026-09-28 00:00:00', :d)"
                ),
                {"id": aid, "d": deleted},
            )
        conn.execute(text(
            "INSERT INTO user_assignment_state (user_id, assignment_id, done_at)"
            " VALUES (1, 'assignment:1', '2026-09-28 02:00:00')"
        ))
    engine.dispose()

    _alembic(db_path, "upgrade", "head")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.connect() as conn:
        sources = conn.execute(text("SELECT assignment_id, source FROM assignment_sources")).all()
        # 削除済みの課題には取得元を付けない
        assert sources == [("assignment:1", "admin")]
        assert conn.execute(text("SELECT done_source FROM user_assignment_state")).scalar() == "manual"
        user_cols = {c["name"] for c in inspect(conn).get_columns("users")}
        assert "canvas_token_enc" not in user_cols
    engine.dispose()

    _alembic(db_path, "downgrade", "0002")
    _alembic(db_path, "upgrade", "head")


def test_0014_すでに連携している人も最初から自動延長がオンで_上げ下げできる(tmp_path: Path) -> None:
    db_path = tmp_path / "extend.db"
    _alembic(db_path, "upgrade", "0013")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, display_name, is_admin, notify_24h, notify_3h, notify_1h,"
            " notify_new, quiet_start, quiet_end, created_at)"
            " VALUES (1, 'a', 0, 1, 1, 1, 1, 0, 7, '2026-09-28 00:00:00')"
        ))
        conn.execute(text(
            "INSERT INTO canvas_links (user_id, token_enc, canvas_user_id, auth_kind, status,"
            " linked_at, fail_count) VALUES (1, 'x', 9, 'token', 'ok', '2026-09-28 00:00:00', 0)"
        ))
    engine.dispose()

    _alembic(db_path, "upgrade", "head")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT auto_extend, last_extended_at, extend_state FROM canvas_links WHERE user_id = 1"
        )).one()
        assert tuple(row) == (1, None, None)  # 既存の連携も最初から有効
    engine.dispose()

    _alembic(db_path, "downgrade", "0013")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    cols = {c["name"] for c in inspect(engine).get_columns("canvas_links")}
    engine.dispose()
    assert not ({"auto_extend", "last_extended_at", "extend_state"} & cols)
    _alembic(db_path, "upgrade", "head")


def test_0015_既存の課題は種類が未取得のまま_上げ下げできる(tmp_path: Path) -> None:
    db_path = tmp_path / "kind.db"
    _alembic(db_path, "upgrade", "0014")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO courses (id, name, is_hidden, is_default, first_synced_at, is_active)"
            " VALUES (10, 'c', 0, 0, '2026-09-28 00:00:00', 1)"
        ))
        conn.execute(text(
            "INSERT INTO assignments (id, course_id, type, title, first_seen_at)"
            " VALUES ('assignment:1', 10, 'assignment', 't', '2026-09-28 00:00:00')"
        ))
    engine.dispose()

    _alembic(db_path, "upgrade", "head")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT quiz_kind FROM assignments")).scalar() is None  # NULL＝詳細を取り直す
        assert conn.execute(text("SELECT count(*) FROM assignments")).scalar() == 1
    engine.dispose()

    _alembic(db_path, "downgrade", "0014")
    engine = create_engine(f"sqlite:///{db_path.as_posix()}")
    assert "quiz_kind" not in {c["name"] for c in inspect(engine).get_columns("assignments")}
    engine.dispose()
    _alembic(db_path, "upgrade", "head")


def test_done_source_は決まった値だけ(migrated_db: str) -> None:
    from sqlalchemy.exc import IntegrityError

    engine = create_engine(migrated_db)
    with engine.connect() as conn:
        with pytest.raises(IntegrityError):
            conn.execute(text(
                "INSERT INTO user_assignment_state (user_id, assignment_id, done_source)"
                " VALUES (1, 'x', 'unknown')"
            ))
    engine.dispose()


def test_0017_submission_time_is_nullable_and_can_be_rolled_back(tmp_path):
    path=tmp_path/'quiz_notice.db'
    _alembic(path,'upgrade','0016')
    _alembic(path,'upgrade','head')
    engine=create_engine(f"sqlite:///{path.as_posix()}")
    columns={c['name']:c for c in inspect(engine).get_columns('quiz_result_snapshots')}
    assert columns['submitted_at']['nullable']
    engine.dispose()
    _alembic(path,'downgrade','0016')
    engine=create_engine(f"sqlite:///{path.as_posix()}")
    assert 'submitted_at' not in {c['name'] for c in inspect(engine).get_columns('quiz_result_snapshots')}
    engine.dispose()
    _alembic(path,'upgrade','head')



def test_0018_monitor_reason_can_be_added_and_rolled_back(tmp_path):
    from sqlalchemy import create_engine, inspect
    path = tmp_path / "monitor_reason.db"
    url = f"sqlite:///{path.as_posix()}"
    _alembic(path, "upgrade", "head")
    engine = create_engine(url)
    columns = {c["name"]: c for c in inspect(engine).get_columns("quiz_result_snapshots")}
    assert columns["monitor_reason"]["nullable"]
    engine.dispose()
    _alembic(path, "downgrade", "0017")
    engine = create_engine(url)
    assert "monitor_reason" not in {c["name"] for c in inspect(engine).get_columns("quiz_result_snapshots")}
    engine.dispose()


def test_0025_ios_devices_can_be_added_and_rolled_back(tmp_path: Path) -> None:
    path = tmp_path / "ios_devices.db"
    url = f"sqlite:///{path.as_posix()}"
    _alembic(path, "upgrade", "0024")
    _alembic(path, "upgrade", "0025")
    engine = create_engine(url)
    assert "ios_devices" in inspect(engine).get_table_names()
    cols = {c["name"] for c in inspect(engine).get_columns("ios_devices")}
    assert {"user_id", "session_id", "notif_mode", "mute_web_push"} <= cols
    engine.dispose()

    _alembic(path, "downgrade", "0024")
    engine = create_engine(url)
    assert "ios_devices" not in inspect(engine).get_table_names()
    engine.dispose()
    _alembic(path, "upgrade", "head")


def test_0031_reindexes_existing_syllabus(tmp_path: Path) -> None:
    from datetime import datetime, timezone

    from sqlalchemy.orm import Session

    from app.models import SyllabusCourse
    from app.syllabus import SearchParams, search

    path = tmp_path / "syllabus.db"
    _alembic(path, "upgrade", "0030")
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    with Session(engine) as db:
        db.add(SyllabusCourse(year=2026, code="a", name="演習Ⅱ", grade="１年", fetched_at=datetime.now(timezone.utc)))
        db.commit()
    _alembic_upgrade(path)
    with Session(engine) as db:
        assert search(db, SearchParams(q="演習II", grade="1年"))[0] == 1
    engine.dispose()


def test_移行時だけ旧設定を引き継ぐ(tmp_path: Path) -> None:
    path = tmp_path / "quiz_consent.db"
    _alembic(path, "upgrade", "0032")
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    insert = text(
        "INSERT INTO users (id, display_name, is_admin, notify_24h, notify_3h, notify_1h,"
        " notify_new, notify_feedback, quiet_start, quiet_end, created_at, quiz_share_answers)"
        " VALUES (:id, 'a', 0, 1, 1, 1, 1, 1, 0, 7, '2026-09-28 00:00:00', :share)"
    )
    with engine.begin() as conn:
        conn.execute(insert, [{"id": 1, "share": 1}, {"id": 2, "share": 0}])
    _alembic(path, "upgrade", "head")
    with engine.begin() as conn:
        conn.execute(insert, {"id": 3, "share": 1})
        assert conn.execute(text("SELECT quiz_data_consent, quiz_consent_at, quiz_consent_version FROM users")).all() == [(None, None, None)] * 3
        assert conn.execute(text("SELECT quiz_share_inherited FROM users ORDER BY id")).scalars().all() == [1, 0, 0]
    engine.dispose()


@pytest.mark.parametrize("with_key", [True, False])
def test_既存の通知先を保って暗号化する(tmp_path, monkeypatch, with_key):
    from cryptography.fernet import Fernet
    from sqlalchemy.orm import sessionmaker
    from app.canvas.token_crypto import decrypt_token
    from app.push import encrypt_pending_subscriptions
    from app.security import hash_token

    path = tmp_path / "push.db"
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("CANVAS_TOKEN_KEY", key if with_key else "")
    _alembic(path, "upgrade", "0035")
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, display_name, is_admin, notify_24h, notify_3h, notify_1h,"
            " notify_new, notify_feedback, quiet_start, quiet_end, created_at)"
            " VALUES (1, 'a', 0, 1, 1, 1, 1, 1, 0, 7, CURRENT_TIMESTAMP)"
        ))
        conn.execute(text("INSERT INTO device_codes (code,user_id,expires_at,created_at) VALUES ('OLD',1,'2099-01-01',CURRENT_TIMESTAMP)"))
        conn.execute(text(
            "INSERT INTO push_subscriptions (user_id,endpoint,p256dh,auth,created_at)"
            " VALUES (1,'https://example.org','public','secret',CURRENT_TIMESTAMP)"
        ))
    _alembic(path, "upgrade", "head")
    if not with_key:
        encrypt_pending_subscriptions(sessionmaker(engine), "")
        encrypt_pending_subscriptions(sessionmaker(engine), key)
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM device_codes")) == 0
        row = conn.execute(text("SELECT auth,auth_digest FROM push_subscriptions")).one()
        assert row.auth_digest == hash_token("secret")
        assert decrypt_token(row.auth, key) == "secret"
    engine.dispose()


def test_端末に紐づくセッションだけを移行する(tmp_path: Path) -> None:
    path = tmp_path / "sessions.db"
    _alembic(path, "upgrade", "0037")
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, display_name, is_admin, notify_24h, notify_3h, notify_1h,"
            " notify_new, notify_feedback, quiet_start, quiet_end, created_at)"
            " VALUES (1, 'a', 0, 1, 1, 1, 1, 1, 0, 7, CURRENT_TIMESTAMP)"
        ))
        conn.execute(text(
            "INSERT INTO sessions (id, user_id, token_hash, created_at) VALUES "
            "(1, 1, 'web', CURRENT_TIMESTAMP), (2, 1, 'ios', CURRENT_TIMESTAMP)"
        ))
        conn.execute(text(
            "INSERT INTO ios_devices (user_id, session_id, created_at) VALUES (1, 2, CURRENT_TIMESTAMP)"
        ))
    _alembic_upgrade(path)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT is_ios FROM sessions ORDER BY id")).scalars().all() == [0, 1]
    engine.dispose()
