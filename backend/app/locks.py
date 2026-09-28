"""イベントループごとの asyncio の錠。

asyncio.Lock はイベントループに結び付くので、モジュールに1つ置くと、ループが複数ある環境
（テスト）で壊れる。名前とループごとに1つ持つ（本番はループが1つなので実質アプリ全体で1つ）。
"""

from __future__ import annotations

import asyncio
import weakref

_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]]" = (
    weakref.WeakKeyDictionary()
)


def loop_lock(name: str) -> asyncio.Lock:
    """今のイベントループで、name ごとに共有する錠。"""
    loop = asyncio.get_running_loop()
    locks = _LOCKS.setdefault(loop, {})
    lock = locks.get(name)
    if lock is None:
        lock = asyncio.Lock()
        locks[name] = lock
    return lock


def canvas_request_lock() -> asyncio.Lock:
    """Canvas へのリクエストはアプリ全体で1本ずつ。"""
    return loop_lock("canvas_request")


def sync_job_lock() -> asyncio.Lock:
    """取得ジョブ（運用者・メンバー）と、アプリを開いた時の取得を重ねない。"""
    return loop_lock("sync_job")
