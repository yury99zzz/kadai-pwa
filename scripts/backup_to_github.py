#!/usr/bin/env python3
"""暗号化済みのバックアップを、非公開の GitHub リポジトリの Releases に置く（標準ライブラリだけで動く）。

    backup_to_github.py data FILE...        DB と .env（暗号化済み *.enc）を置く
    backup_to_github.py materials DIR       授業資料を全部まとめ、暗号化して置く
    backup_to_github.py pack DIR OUT        まとめて暗号化するだけ（送らない。試す時用）

Git の履歴ではなく Releases に置く：1ファイル 2GB まで・合計の上限なしで、古いものを消せる。
設定（VM の root だけが読める所に置く。リポジトリには書かない）：
    /root/.kadai-backup-pass     暗号化の合言葉
    /root/.kadai-github-repo     置き場所（owner/name）
    /root/.kadai-github-token    そのリポジトリの Contents だけを書ける細かい権限のトークン
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PASS_FILE = os.environ.get("ENV_BACKUP_PASSPHRASE_FILE", "/root/.kadai-backup-pass")
REPO_FILE = "/root/.kadai-github-repo"
TOKEN_FILE = "/root/.kadai-github-token"
PART_BYTES = 1900 * 1024 * 1024  # 1ファイル 2GB の上限より少し小さく分ける
KEEP_DATA_DAYS = 30
KEEP_MATERIALS = 3
# 元のパワポからいつでも作り直せる
EXCLUDE = ("./slides",)
NAME = re.compile(r"^(?:app-(\d{8}-\d{6})\.db\.gz|env-(\d{8}-\d{6})\.bak|materials-(\d{8}-\d{6})\.tar)\.enc(?:\.\d{2})?$")


class BackupError(Exception):
    pass


def log(text: str) -> None:
    print(f"[{datetime.now(timezone.utc).isoformat(timespec='seconds')}] {text}", flush=True)


def stamp_of(name: str) -> str | None:
    m = NAME.match(name)
    return next(g for g in m.groups() if g) if m else None


def names_to_delete(names: list[str], tag: str, now: datetime) -> list[str]:
    """消してよい古いものを選ぶ。新しいものが十分に残る時だけ消す。"""
    stamps = {n: s for n in names if (s := stamp_of(n))}
    if tag == "materials":
        keep = set(sorted(set(stamps.values()))[-KEEP_MATERIALS:])
        return [n for n, s in stamps.items() if s not in keep]
    limit = (now - timedelta(days=KEEP_DATA_DAYS)).strftime("%Y%m%d-%H%M%S")
    if len({s for n, s in stamps.items() if n.startswith("app-") and s >= limit}) < 7:
        return []
    return [n for n, s in stamps.items() if s < limit]


# --- まとめて暗号化 ---


def pack(src: Path, out: Path, stamp: str) -> list[Path]:
    """src を tar にまとめ、暗号化して分ける。元に戻せることを確かめてから返す。"""
    tar = subprocess.Popen(["tar", "-C", str(src), *(f"--exclude={e}" for e in EXCLUDE), "-cf", "-", "."], stdout=subprocess.PIPE)
    enc = subprocess.Popen(
        ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-pass", f"file:{PASS_FILE}"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    plain = hashlib.sha256()

    def feed() -> None:
        assert tar.stdout and enc.stdin
        while chunk := tar.stdout.read(1 << 20):
            plain.update(chunk)
            enc.stdin.write(chunk)
        enc.stdin.close()

    import threading

    t = threading.Thread(target=feed)
    t.start()
    parts: list[Path] = []
    left = 0
    fh = None
    assert enc.stdout
    while chunk := enc.stdout.read(1 << 20):
        if left < len(chunk):
            if fh:
                fh.close()
            parts.append(out / f"materials-{stamp}.tar.enc.{len(parts):02d}")
            fh = parts[-1].open("wb")
            left = PART_BYTES
        fh.write(chunk)
        left -= len(chunk)
    if fh:
        fh.close()
    t.join()
    # tar の 1 は「読んでいる間にファイルが変わった」。次の回で取れるので失敗にしない
    if enc.wait() != 0 or tar.wait() not in (0, 1) or not parts:
        raise BackupError("資料をまとめられない")

    dec = subprocess.Popen(
        ["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-pass", f"file:{PASS_FILE}"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )

    def refeed() -> None:
        assert dec.stdin
        for p in parts:
            with p.open("rb") as f:
                while chunk := f.read(1 << 20):
                    dec.stdin.write(chunk)
        dec.stdin.close()

    t = threading.Thread(target=refeed)
    t.start()
    back = hashlib.sha256()
    assert dec.stdout
    while chunk := dec.stdout.read(1 << 20):
        back.update(chunk)
    t.join()
    if dec.wait() != 0 or back.digest() != plain.digest():
        raise BackupError("暗号化した資料を元に戻せない")
    return parts


# --- GitHub ---


class GitHub:
    def __init__(self, repo: str, token: str):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
            raise BackupError("置き場所の書き方が違う（owner/name）")
        self.repo, self.token = repo, token

    def call(self, method: str, path: str, body: object = None, *, host: str = "api.github.com", file: Path | None = None):
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "backup-script",
        }
        conn = http.client.HTTPSConnection(host, timeout=300)
        try:
            if file:
                headers |= {"Content-Type": "application/octet-stream", "Content-Length": str(file.stat().st_size)}
                with file.open("rb") as fh:
                    conn.request(method, path, body=fh, headers=headers)
                    res = conn.getresponse()
            else:
                conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
                res = conn.getresponse()
            data = res.read()
        finally:
            conn.close()
        if res.status == 404 and method == "GET":
            return None
        if res.status >= 300:
            raise BackupError(f"GitHub {res.status}: {method} {path.split('?')[0]}")
        return json.loads(data) if data else {}

    def check_private(self) -> None:
        info = self.call("GET", f"/repos/{self.repo}")
        if info is None:
            raise BackupError("置き場所が見つからない（トークンの対象と権限を確かめる）")
        if not info.get("private"):
            raise BackupError("置き場所が公開になっている。送らない")

    def release(self, tag: str) -> int:
        found = self.call("GET", f"/repos/{self.repo}/releases/tags/{tag}")
        if found is None:
            found = self.call("POST", f"/repos/{self.repo}/releases", {"tag_name": tag, "name": tag})
        return found["id"]

    def assets(self, release_id: int) -> list[dict]:
        out: list[dict] = []
        for page in range(1, 20):
            rows = self.call("GET", f"/repos/{self.repo}/releases/{release_id}/assets?per_page=100&page={page}") or []
            out += rows
            if len(rows) < 100:
                break
        return out

    def delete(self, asset: dict) -> None:
        self.call("DELETE", f"/repos/{self.repo}/releases/assets/{asset['id']}")

    def upload(self, release_id: int, file: Path) -> None:
        with file.open("rb") as fh:
            digest = "sha256:" + hashlib.file_digest(fh, "sha256").hexdigest()
        for attempt in range(3):
            for a in self.assets(release_id):
                if a["name"] == file.name:
                    if a["state"] == "uploaded" and a.get("digest") == digest:
                        return
                    self.delete(a)  # 途中で切れた残り
            try:
                got = self.call("POST", f"/repos/{self.repo}/releases/{release_id}/assets?name={file.name}",
                                host="uploads.github.com", file=file)
                if got.get("digest") == digest:
                    return
                reason = "中身が合わない"
            except (OSError, http.client.HTTPException, BackupError) as e:
                reason = str(e) or type(e).__name__
            log(f"送り直す（{attempt + 1}回目）: {reason}")
            time.sleep(10 * (attempt + 1))
        raise BackupError(f"{file.name} を送れない")


def send(gh: GitHub, tag: str, files: list[Path]) -> None:
    gh.check_private()
    rid = gh.release(tag)
    for f in files:
        gh.upload(rid, f)
    have = {a["name"]: a for a in gh.assets(rid)}
    # 全部届いたのを確かめてから、古いものを消す
    if missing := [f.name for f in files if f.name not in have]:
        raise BackupError(f"届いていない: {missing}")
    old = names_to_delete(list(have), tag, datetime.now(timezone.utc))
    for n in old:
        gh.delete(have[n])
    log(f"GitHub に置いた: {tag} {len(files)}件（{sum(f.stat().st_size for f in files) / 1e6:.0f}MB）、古いもの {len(old)}件を消した")


def main(argv: list[str]) -> int:
    try:
        if len(argv) < 2 or argv[0] not in ("data", "materials", "pack"):
            print(__doc__, file=sys.stderr)
            return 2
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        if argv[0] == "pack":
            for p in pack(Path(argv[1]), Path(argv[2]), stamp):
                print(p)
            return 0
        gh = GitHub(os.environ.get("BACKUP_REPO") or Path(REPO_FILE).read_text().strip(),
                    os.environ.get("BACKUP_TOKEN") or Path(TOKEN_FILE).read_text().strip())
        if argv[0] == "data":
            files = [Path(a) for a in argv[1:]]
            if bad := [f.name for f in files if not stamp_of(f.name)]:
                raise BackupError(f"暗号化したバックアップではない: {bad}")
            send(gh, "data", files)
        else:
            src = Path(argv[1])
            gh.check_private()
            # 一時ファイルは資料と同じくらいの大きさになる。/tmp ではなくバックアップの置き場に作る
            with tempfile.TemporaryDirectory(dir=os.environ.get("BACKUP_DIR") or None, prefix=".materials-") as tmp:
                send(gh, "materials", pack(src, Path(tmp), stamp))
        return 0
    except (BackupError, OSError) as e:
        log(f"失敗: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
