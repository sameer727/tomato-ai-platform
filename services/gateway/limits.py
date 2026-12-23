"""M3: Shared RPM admission control.

Two interchangeable implementations behind one async interface:

* ``MemoryRateLimiter`` – atomic in-process sliding window (single-replica local mode).
* ``RedisRateLimiter``  – one Redis sorted-set Lua script using Redis server time, so
  every replica admits against the same window (multi-replica Compose/production).

Failure policy when Redis is unavailable is **fail closed**: paid requests are refused
with a retriable 503 instead of silently falling back to per-process counters, which
would let N replicas each admit a full quota.
"""
from __future__ import annotations

import time
from collections import deque
from typing import Protocol

from packages.contracts.models import TomatoError

# KEYS[1] = rpm sorted set, ARGV = [limit, window_seconds, request_id, now_ms]
_LUA_SLIDING_WINDOW = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local member = ARGV[3]
local now = tonumber(ARGV[4])

redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if limit <= 0 then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry = window
  if oldest[2] then retry = math.max(1, math.ceil((tonumber(oldest[2]) + window - now) / 1000)) end
  return {0, retry, count}
end
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry = window
  if oldest[2] then retry = math.max(1, math.ceil((tonumber(oldest[2]) + window - now) / 1000)) end
  return {0, retry, count}
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window + 1000)
return {1, 0, count + 1}
"""


class RateLimiter(Protocol):
    backend: str

    async def check_and_admit(
        self, key_id: str, limit: int, request_id: str | None = None
    ) -> tuple[bool, int]:
        ...

    async def health(self) -> dict[str, object]:
        ...


class MemoryRateLimiter:
    """Atomic per-key 60-second sliding window (thread-safe, single replica only)."""

    def __init__(self, window_seconds: float = 60.0) -> None:
        self.window_seconds = window_seconds
        self.backend = "memory"
        self._buckets: dict[str, deque[float]] = {}

    async def check_and_admit(
        self, key_id: str, limit: int, request_id: str | None = None, *, now: float | None = None
    ) -> tuple[bool, int]:
        del request_id  # the in-process window has no need for a member id
        ts = time.monotonic() if now is None else float(now)
        cutoff = ts - self.window_seconds
        dq = self._buckets.setdefault(key_id, deque())
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if limit <= 0 or len(dq) >= limit:
            retry = int(self.window_seconds) if not dq else max(1, int(self.window_seconds - (ts - dq[0])) + 1)
            return False, retry
        dq.append(ts)
        return True, 0

    async def health(self) -> dict[str, object]:
        return {"backend": "memory", "ok": True, "replica_scope": "single-process"}

    def reset(self) -> None:
        self._buckets.clear()


class RedisRateLimiter:
    """Shared atomic RPM admission using one Lua script and Redis server time."""

    def __init__(self, redis_url: str, window_seconds: float = 60.0, prefix: str = "tomato:rpm") -> None:
        import redis.asyncio as aioredis

        self.window_seconds = window_seconds
        self.prefix = prefix
        self.backend = "redis"
        self._client = aioredis.from_url(redis_url, encoding="utf-8", decode_responses=True)

    async def check_and_admit(self, key_id: str, limit: int, request_id: str | None = None) -> tuple[bool, int]:
        member = f"{request_id or ''}:{time.monotonic_ns()}"
        try:
            server_ms = await self._client.time()
            now_ms = int(server_ms[0]) * 1000 + int(server_ms[1]) // 1000
            allowed, retry, _count = await self._client.eval(
                _LUA_SLIDING_WINDOW,
                1,
                f"{self.prefix}:{key_id}",
                limit,
                int(self.window_seconds * 1000),
                member,
                now_ms,
            )
        except Exception as exc:  # fail closed: never fall back to per-process counters
            raise TomatoError(
                503,
                "rate_limit_unavailable",
                "Rate-limit storage is unavailable; this paid request was refused to protect shared quotas.",
                error_type="server_error",
            ) from exc
        return bool(int(allowed)), int(retry)

    async def health(self) -> dict[str, object]:
        try:
            await self._client.ping()
            return {"backend": "redis", "ok": True, "replica_scope": "shared"}
        except Exception as exc:
            return {"backend": "redis", "ok": False, "error": exc.__class__.__name__}

    async def aclose(self) -> None:
        await self._client.aclose()


def build_rate_limiter() -> RateLimiter:
    from packages.contracts.config import get_settings

    settings = get_settings()
    if settings.redis_backend == "redis":
        return RedisRateLimiter(settings.redis_url)
    return MemoryRateLimiter()
