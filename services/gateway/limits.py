"""M3: Sliding-window RPM rate limiter per API key (atomic)."""
from __future__ import annotations

import threading
import time
from collections import deque


class SlidingWindowRateLimiter:
    """Atomic per-key 60-second sliding-window RPM limiter.

    In multi-replica Redis mode, the same semantics run via a Redis sorted-set Lua script.
    """

    def __init__(self, window_seconds: float = 60.0) -> None:
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check_and_admit(self, key_id: str, limit: int, now: float | None = None) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        if limit <= 0:
            return False, int(self.window_seconds)
        ts = time.monotonic() if now is None else now
        cutoff = ts - self.window_seconds
        with self._lock:
            dq = self._buckets.setdefault(key_id, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                oldest = dq[0]
                retry_after = max(1, int(self.window_seconds - (ts - oldest)) + 1)
                return False, retry_after
            dq.append(ts)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
