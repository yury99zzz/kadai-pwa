"""授業資料のバックアップの保存先（spec「授業資料のバックアップ」）。

Canvas のファイル名はディスクのパスに使わない。保存名は `<ファイルID>-<乱数>` で、表示名は DB が持つ。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .config import Settings

_SAFE = re.compile(r"^[0-9]+-[0-9a-f]{12}$")


def backup_root(settings: Settings) -> Path:
    return Path(settings.materials_dir) / "backup"


def backup_path(settings: Settings, course_id: int, stored_name: str) -> Path | None:
    """保存済みのファイルの場所。保存名が想定の形でなければ None（パスの混入を防ぐ）。"""
    if not _SAFE.match(stored_name):
        return None
    return backup_root(settings) / str(int(course_id)) / stored_name


def file_version(updated_at: Any, size: Any) -> str:
    """ファイルの版（更新日時とサイズ）。バックアップの signature と、Canvas の現在の版の突き合わせに使う。"""
    return f"{updated_at or ''}|{size if size is not None else ''}"


def is_pdf(name: str, content_type: str | None) -> bool:
    return name.lower().endswith(".pdf") or "pdf" in (content_type or "").lower()
