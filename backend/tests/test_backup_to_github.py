"""バックアップを GitHub に置くスクリプト（scripts/backup_to_github.py）。通信はしない。"""

import hashlib
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "backup_to_github.py"
spec = importlib.util.spec_from_file_location("backup_to_github", SCRIPT)
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)

NOW = datetime(2026, 12, 22, 5, tzinfo=timezone.utc)


def data_names(days):
    out = []
    for d in days:
        s = (NOW - timedelta(days=d)).strftime("%Y%m%d-%H%M%S")
        out += [f"app-{s}.db.gz.enc", f"env-{s}.bak.enc"]
    return out


def test_30日より古いものだけを消す():
    old = data_names([31, 40])
    assert set(b.names_to_delete(data_names(range(0, 30)) + old, "data", NOW)) == set(old)


def test_新しいものが足りない時は古いものを消さない():
    assert b.names_to_delete(data_names([0, 1, 2, 31, 40]), "data", NOW) == []


def test_資料は新しい3回分を残し_分けたファイルはまとめて扱う():
    names = [f"materials-2026120{i}-000000.tar.enc.0{k}" for i in range(1, 6) for k in (0, 1)]
    assert set(b.names_to_delete(names, "materials", NOW)) == set(names[:4])


def test_知らない名前のファイルには触らない():
    assert b.names_to_delete(["memo.txt", "app.db"], "data", NOW) == []
    assert b.stamp_of("app-20261222-000000.db.gz") is None  # 暗号化していないもの


class Fake(b.GitHub):
    def __init__(self, private=True, broken=0):
        super().__init__("o/r", "t")
        self.private, self.broken, self.rows, self.log = private, broken, [], []

    def call(self, method, path, body=None, *, host="api.github.com", file=None):
        self.log.append((method, path))
        if path == "/repos/o/r":
            return {"private": self.private}
        if "/releases/tags/" in path:
            return {"id": 1}
        if file:
            data = file.read_bytes()
            if self.broken:
                self.broken -= 1
                data = data[:-1]
            row = {"id": len(self.log), "name": file.name, "state": "uploaded", "digest": "sha256:" + hashlib.sha256(data).hexdigest()}
            self.rows.append(row)
            return row
        if method == "DELETE":
            self.rows = [r for r in self.rows if not path.endswith(f"/{r['id']}")]
            return {}
        return list(self.rows)


@pytest.fixture
def file(tmp_path):
    f = tmp_path / "app-20261222-050000.db.gz.enc"
    f.write_bytes(b"x" * 100)
    return f


def test_公開のリポジトリには送らない(file):
    gh = Fake(private=False)
    with pytest.raises(b.BackupError):
        b.send(gh, "data", [file])
    assert gh.rows == []


def test_途中で壊れたら消して送り直す(file, monkeypatch):
    monkeypatch.setattr(b.time, "sleep", lambda s: None)
    gh = Fake(broken=1)
    b.send(gh, "data", [file])
    assert [r["digest"] for r in gh.rows] == ["sha256:" + hashlib.sha256(file.read_bytes()).hexdigest()]


def test_送れない時は失敗にし_古いものを消さない(file, monkeypatch):
    monkeypatch.setattr(b.time, "sleep", lambda s: None)
    gh = Fake(broken=9)
    gh.rows = [{"id": 900 + i, "name": n, "state": "uploaded", "digest": ""} for i, n in enumerate(data_names([*range(1, 10), 50]))]
    with pytest.raises(b.BackupError):
        b.send(gh, "data", [file])
    assert len([r for r in gh.rows if r["id"] >= 900]) == 20


def test_暗号化していないファイルは送らない(tmp_path, monkeypatch):
    f = tmp_path / "app-20261222-050000.db.gz"
    f.write_bytes(b"x")
    monkeypatch.setenv("BACKUP_REPO", "o/r")
    monkeypatch.setenv("BACKUP_TOKEN", "t")
    assert b.main(["data", str(f)]) == 1
