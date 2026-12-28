"""イベントループごとの asyncio の錠。

asyncio.Lock はイベントループに結び付くので、モジュールに1つ置くと、ループが複数ある環境
（テスト）で壊れる。名前とループごとに1つ持つ（本番はループが1つなので実質アプリ全体で1つ）。
"""

from __future__ import annotations

import asyncio
import weakref
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, object]]" = (
    weakref.WeakKeyDictionary()
)


def _per_loop(name: str, factory: Callable[[], object]) -> object:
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
    """同時通信を制限し、優先操作用の枠を残す。待機はイベント通知で再開する。"""

    def __init__(self, capacity: int = 1, reserved: int = 0) -> None:
        if capacity < 1 or not 0 <= reserved < capacity:
            raise ValueError("Invalid request capacity")
        self._capacity = capacity
        self._reserved = reserved
        self._in_use = 0
        self._priority_waiting = 0
        self._changed = asyncio.Event()

    def _wake(self) -> None:
        changed, self._changed = self._changed, asyncio.Event()
        changed.set()

    async def acquire(self, priority: bool) -> None:
        if priority:
            self._priority_waiting += 1
        try:
            while (self._in_use >= self._capacity or
                   (not priority and (self._priority_waiting or
                                      self._in_use >= self._capacity - self._reserved))):
                await self._changed.wait()
            self._in_use += 1
        finally:
            if priority:
                self._priority_waiting -= 1
                self._wake()

    def release(self) -> None:
        self._in_use -= 1
        self._wake()

    @asynccontextmanager
    async def hold(self, priority: bool = False) -> AsyncIterator[None]:
        await self.acquire(priority)
        try:
            yield
        finally:
            self.release()


def canvas_request_lock() -> PriorityLock:
    """設定された上限を全体で共有し、優先操作用に1本を予約する（既定11本）。"""
    from .config import get_settings
    capacity = get_settings().canvas_request_concurrency
    lock = _per_loop("canvas_request", lambda: PriorityLock(capacity=capacity, reserved=1))
    assert isinstance(lock, PriorityLock)
    return lock


def sync_job_lock() -> asyncio.Lock:
    """取得ジョブ（運用者・メンバー）と、アプリを開いた時の取得を重ねない。"""
    return loop_lock("sync_job")
