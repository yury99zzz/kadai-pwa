import asyncio

from app.locks import PriorityLock


def test_background_requests_leave_room_for_foreground_and_cancelled_waiters():
    async def run():
        limiter = PriorityLock(capacity=4, reserved=1)
        for _ in range(3):
            await limiter.acquire(False)
        background = asyncio.create_task(limiter.acquire(False))
        await asyncio.sleep(0)
        assert not background.done()
        # Foreground must enter even while all background slots are occupied.
        await asyncio.wait_for(limiter.acquire(True), timeout=1)
        waiting_foreground = asyncio.create_task(limiter.acquire(True))
        await asyncio.sleep(0)
        waiting_foreground.cancel()
        await asyncio.gather(waiting_foreground, return_exceptions=True)
        limiter.release()
        await asyncio.sleep(0)
        assert not background.done()  # The reserved slot remains reserved.
        limiter.release()
        await asyncio.wait_for(background, timeout=1)
        for _ in range(3):
            limiter.release()
        # Cancellation must not leave a stale priority waiter blocking readers.
        await asyncio.wait_for(limiter.acquire(False), timeout=1)
        limiter.release()
    asyncio.run(run())
