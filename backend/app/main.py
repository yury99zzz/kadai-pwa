"""FastAPI の起動とスケジューラの登録。

uvicorn は必ずワーカー1つで動かす。複数にするとスケジューラも複数動き、
通知が二重に送られる（spec「システム構成・技術スタック」）。
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI

from .config import get_settings

logger = logging.getLogger(__name__)

# ジョブの登録はステップ2（取得）とステップ7（通知判定）で追加する。
# 追加時は max_instances=1, coalesce=True を必ず付ける。
scheduler = AsyncIOScheduler(timezone="UTC")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    logger.info("起動: sync_interval=%ss", settings.sync_interval_sec)
    scheduler.start()
    try:
        yield
    finally:
        scheduler.shutdown(wait=False)


app = FastAPI(title="課題リマインダーPWA", lifespan=lifespan)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    """死活監視用。

    ステップ2で sync_state の最終取得時刻を見て、15分以上前なら 503 を返すようにする。
    """
    return {"status": "ok"}
