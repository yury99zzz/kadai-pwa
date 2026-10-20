"""予約提出のPDFの保管（spec「予約提出」）。

- `/data/scheduled/<予約ID>/<番号>.bin` に、CANVAS_TOKEN_KEY と同じ鍵で暗号化して置く
- Canvas のファイル名はディスクのパスに使わない（番号だけ）。名前は DB の file_names に持つ
- 提出に成功した・失敗した・取り消した・アカウントを消した時は、すぐ消す
- ファイルの中身もトークンも、ログには出さない
"""

from __future__ import annotations

import shutil
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .canvas.token_crypto import TokenDecryptError, decrypt_bytes, encrypt_bytes
from .config import Settings


def _dir(settings: Settings, submission_id: int) -> Path:
    return Path(settings.scheduled_dir) / str(int(submission_id))


def store_files(settings: Settings, submission_id: int, files: list[tuple[str, bytes]]) -> None:
    """PDF を暗号化して置く。途中で失敗したら、置いた分を消してから例外を投げる。"""
    d = _dir(settings, submission_id)
    try:
        d.mkdir(parents=True, exist_ok=True)
        for i, (_name, data) in enumerate(files):
            tmp = d / f"{i}.tmp"
            tmp.write_bytes(encrypt_bytes(data, settings.canvas_token_key))
            tmp.replace(d / f"{i}.bin")
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        raise


def load_files(settings: Settings, submission_id: int, names: list[str]) -> list[tuple[str, bytes]]:
    """置いたPDFを読んで復号する。読めなければ TokenDecryptError か OSError。"""
    d = _dir(settings, submission_id)
    out: list[tuple[str, bytes]] = []
    for i, name in enumerate(names):
        out.append((name, decrypt_bytes((d / f"{i}.bin").read_bytes(), settings.canvas_token_key)))
    return out


def delete_files(settings: Settings, submission_id: int) -> None:
    shutil.rmtree(_dir(settings, submission_id), ignore_errors=True)


def purge_user(db: Session, settings: Settings, user_id: int) -> None:
    """その人の予約のPDFをすべて消す（アカウントを消す前に呼ぶ。行は外部キーで一緒に消える）。"""
    from .models import ScheduledSubmission

    for sid in db.execute(
        select(ScheduledSubmission.id).where(ScheduledSubmission.user_id == user_id)
    ).scalars():
        delete_files(settings, sid)


__all__ = ["TokenDecryptError", "delete_files", "load_files", "purge_user", "store_files"]
