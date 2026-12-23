"""M7 trace consumer: Redis Streams ``XREADGROUP`` -> idempotent SQL batch -> ``XACK``.

Safety properties:
* ``XACK`` only after the database transaction commits.
* Abandoned pending entries are recovered with ``XAUTOCLAIM``.
* Repeated delivery is harmless because persistence is ``INSERT OR IGNORE`` keyed by
  request/attempt id.
* A blocked or dead destination leaves entries pending (visible lag) rather than losing
  them; after ``MAX_DELIVERIES`` they are dead-lettered with a sanitized reason.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import signal
import sys
from typing import Any

from packages.contracts.config import get_settings
from packages.storage.db import get_db
from services.gateway.telemetry import persist_trace_batch

STREAM_KEY = "tomato:traces"
GROUP = "trace_consumers"
DLQ_KEY = "tomato:traces:dead"
MAX_DELIVERIES = 5


class TraceConsumer:
    def __init__(self, redis_url: str, *, consumer: str = "worker-1", batch: int = 50) -> None:
        import redis.asyncio as aioredis

        self._redis = aioredis.from_url(redis_url, encoding="utf-8", decode_responses=True)
        self.consumer = consumer
        self.batch = batch
        self.persisted = 0
        self.duplicates = 0
        self.dead_lettered = 0
        self.recovered = 0

    async def ensure_group(self) -> None:
        try:
            await self._redis.xgroup_create(STREAM_KEY, GROUP, id="0", mkstream=True)
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def recover_pending(self, db: Any) -> None:
        reply = await self._redis.xautoclaim(STREAM_KEY, GROUP, self.consumer, min_idle_time=30_000, count=self.batch)
        entries = reply[1] if isinstance(reply, (list, tuple)) and len(reply) > 1 else []
        if entries:
            await self._handle_entries(db, entries, recovered=True)

    async def _handle_entries(self, db: Any, entries: list[Any], recovered: bool = False) -> None:
        batch: list[dict[str, Any]] = []
        ids: list[str] = []
        for entry_id, fields in entries:
            raw = (fields or {}).get("payload")
            if not raw:
                await self._redis.xack(STREAM_KEY, GROUP, entry_id)
                continue
            try:
                batch.append(json.loads(raw))
                ids.append(entry_id)
            except Exception:
                await self._redis.xack(STREAM_KEY, GROUP, entry_id)
        if not batch:
            return
        try:
            written = await asyncio.to_thread(persist_trace_batch, db, batch)
        except Exception:
            # Leave pending for XAUTOCLAIM retry, dead-letter after too many deliveries.
            for entry_id in ids:
                info = await self._redis.xpending_range(STREAM_KEY, GROUP, entry_id, entry_id, 1)
                count = int(info[0]["times_delivered"]) if info else 0
                if count >= MAX_DELIVERIES:
                    await self._redis.xadd(DLQ_KEY, {"reason": "persist_failed", "entry": entry_id}, maxlen=10_000, approximate=True)
                    await self._redis.xack(STREAM_KEY, GROUP, entry_id)
                    self.dead_lettered += 1
            return
        await self._redis.xack(STREAM_KEY, GROUP, *ids)
        self.persisted += written
        self.duplicates += max(0, len(batch) - written)
        if recovered:
            self.recovered += len(batch)

    async def run_once(self, db: Any) -> int:
        await self.ensure_group()
        await self.recover_pending(db)
        resp = await self._redis.xreadgroup(GROUP, self.consumer, {STREAM_KEY: ">"}, count=self.batch, block=500)
        if not resp:
            return 0
        total = 0
        for _stream, entries in resp:
            await self._handle_entries(db, entries)
            total += len(entries)
        return total

    async def lag(self) -> dict[str, int]:
        try:
            groups = await self._redis.xinfo_groups(STREAM_KEY)
            for g in groups:
                if g.get("name") == GROUP:
                    return {"pending": int(g.get("pending", 0)), "lag": int(g.get("lag") or 0), "consumers": int(g.get("consumers", 0))}
        except Exception:
            pass
        return {"pending": 0, "lag": 0, "consumers": 0}


async def _main() -> None:
    settings = get_settings()
    if settings.redis_backend != "redis":
        print("trace_worker: REDIS_BACKEND is not 'redis'; nothing to consume", file=sys.stderr)
        return
    db = get_db()
    consumer = TraceConsumer(settings.redis_url)
    stop = asyncio.Event()

    def _handle(*_: Any) -> None:
        stop.set()

    with contextlib.suppress(Exception):
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            with contextlib.suppress(NotImplementedError):
                loop.add_signal_handler(sig, _handle)

    while not stop.is_set():
        try:
            await consumer.run_once(db)
        except asyncio.CancelledError:
            raise
        except Exception:
            await asyncio.sleep(1.0)
    print(json.dumps({"persisted": consumer.persisted, "duplicates": consumer.duplicates}), file=sys.stderr)


if __name__ == "__main__":
    asyncio.run(_main())
