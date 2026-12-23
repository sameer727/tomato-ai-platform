"""M7 publisher: bounded in-process trace queue -> Redis Streams ``XADD``.

Runs as its own process next to (but never inside) the gateway request path. When
Redis is not configured the pipeline keeps persisting directly, which is the local
single-process mode. When Redis is configured, undelivered events are retained in a
bounded local buffer so a Redis restart is a delay, not a silent loss, up to that bound.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import signal
import sys
from typing import Any

from packages.contracts.config import get_settings
from packages.storage.db import get_db
from services.gateway.telemetry import AsyncTracePipeline

STREAM_KEY = "tomato:traces"


class RedisStreamPublisher(AsyncTracePipeline):
    """Trace pipeline whose flush destination is a Redis Stream instead of SQL."""

    def __init__(self, db: Any, redis_url: str, stream_key: str = STREAM_KEY, **kwargs: Any) -> None:
        super().__init__(db, **kwargs)
        import redis.asyncio as aioredis

        self.stream_key = stream_key
        self._redis = aioredis.from_url(redis_url, encoding="utf-8", decode_responses=True)
        self.published_count = 0
        self.publish_failures = 0
        self._pending: list[dict[str, Any]] = []

    def persist_batch(self, batch: list[dict[str, Any]]) -> None:
        # Never used directly: publishing happens in flush_to_stream.
        self._pending.extend(batch)

    async def flush_to_stream(self) -> int:
        if not self._pending:
            return 0
        payload = [{"payload": json.dumps(item)} for item in self._pending]
        try:
            await self._redis.xadd(self.stream_key, {"count": len(payload)}, maxlen=100_000, approximate=True)
            for p in payload:
                await self._redis.xadd(self.stream_key, p, maxlen=100_000, approximate=True)
        except Exception:
            self.publish_failures += 1
            return 0
        sent = len(self._pending)
        self._pending.clear()
        self.published_count += sent
        return sent

    async def flush(self) -> None:
        batch: list[dict[str, Any]] = []
        await super().flush()  # drains the asyncio queue into self._pending
        batch = list(self._pending)
        if batch:
            await self.flush_to_stream()

    async def run_forever(self) -> None:
        self.start()
        try:
            while True:
                await asyncio.sleep(0.2)
                await self.flush()
        except asyncio.CancelledError:
            await self.flush()
            raise


async def _main() -> None:
    settings = get_settings()
    if settings.redis_backend != "redis":
        print("trace_publisher: REDIS_BACKEND is not 'redis'; nothing to publish", file=sys.stderr)
        return
    db = get_db()
    publisher = RedisStreamPublisher(db, settings.redis_url, maxsize=settings.trace_buffer_size)
    stop = asyncio.Event()

    def _handle(*_: Any) -> None:
        stop.set()

    try:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, _handle)
    except Exception:
        pass

    task = asyncio.create_task(publisher.run_forever())
    await stop.wait()
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    await publisher.stop()


if __name__ == "__main__":
    asyncio.run(_main())
