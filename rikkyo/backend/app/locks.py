"""イベントループごとの asyncio の錠。

asyncio.Lock はイベントループに結び付くので、モジュールに1つ置くと、ループが複数ある環境
（テスト）で壊れる。名前とループごとに1つ持つ（本番はループが1つなので実質アプリ全体で1つ）。
"""

from __future__ import annotations

import asyncio
import weakref
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, object]]" = (
    weakref.WeakKeyDictionary()
)


def _per_loop(name: str, factory: type) -> object:
    loop = asyncio.get_running_loop()
    items = _LOCKS.setdefault(loop, {})
    item = items.get(name)
    if item is None:
        item = factory()
        items[name] = item
    return item


def loop_lock(name: str) -> asyncio.Lock:
    """今のイベントループで、name ごとに共有する錠。"""
    lock = _per_loop(name, asyncio.Lock)
    assert isinstance(lock, asyncio.Lock)
    return lock


class PriorityLock:
    """優先して通せる錠。

    優先の取得者（提出）が待っている間は、通常の取得者（1分ごとの取得）は先に進まない。
    提出の待ち時間は、その瞬間に送信中の1本が終わるまで（1秒未満）で済む。
    """

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._priority_waiting = 0

    async def acquire(self, priority: bool) -> None:
        if priority:
            self._priority_waiting += 1
            try:
                await self._lock.acquire()
            finally:
                self._priority_waiting -= 1
            return
        while True:
            await self._lock.acquire()
            if self._priority_waiting == 0:
                return
            # 優先の取得者が待っているので譲る
            self._lock.release()
            await asyncio.sleep(0)

    def release(self) -> None:
        self._lock.release()

    @asynccontextmanager
    async def hold(self, priority: bool = False) -> AsyncIterator[None]:
        await self.acquire(priority)
        try:
            yield
        finally:
            self.release()


def canvas_request_lock() -> PriorityLock:
    """Canvas へのリクエストはアプリ全体で1本ずつ。提出は優先して通す。"""
    lock = _per_loop("canvas_request", PriorityLock)
    assert isinstance(lock, PriorityLock)
    return lock


def sync_job_lock() -> asyncio.Lock:
    """取得ジョブ（運用者・メンバー）と、アプリを開いた時の取得を重ねない。"""
    return loop_lock("sync_job")
