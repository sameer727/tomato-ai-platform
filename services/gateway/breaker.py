"""M2: Circuit breaker per provider + model with rolling failure window and half-open probe lease."""
from __future__ import annotations

import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field


@dataclass
class _BreakerState:
    state: str = "closed"  # closed | open | half_open
    failures: deque[float] = field(default_factory=deque)
    opened_at: float = 0.0
    probe_token: str | None = None
    probe_started_at: float = 0.0
    generation: int = 0
    transitions: list[dict[str, object]] = field(default_factory=list)


class CircuitBreaker:
    def __init__(
        self,
        failure_threshold: int = 5,
        window_seconds: float = 30.0,
        open_seconds: float = 30.0,
        probe_lease_seconds: float = 15.0,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.window_seconds = window_seconds
        self.open_seconds = open_seconds
        self.probe_lease_seconds = probe_lease_seconds
        self._lock = threading.Lock()
        self._states: dict[str, _BreakerState] = {}

    def _get(self, key: str) -> _BreakerState:
        return self._states.setdefault(key, _BreakerState())

    def acquire(self, key: str, now: float | None = None) -> tuple[bool, str | None, str]:
        """Check if a candidate can be called.

        Returns (allowed, probe_token_if_half_open, current_state).
        """
        ts = time.monotonic() if now is None else now
        with self._lock:
            st = self._get(key)
            if st.state == "closed":
                return True, None, "closed"
            if st.state == "open":
                if ts - st.opened_at >= self.open_seconds:
                    st.state = "half_open"
                    st.generation += 1
                    st.probe_token = uuid.uuid4().hex
                    st.probe_started_at = ts
                    st.transitions.append({"state": "half_open", "at": ts, "gen": st.generation})
                    return True, st.probe_token, "half_open"
                return False, None, "open"
            # half_open: only one exclusive probe unless lease expired
            if ts - st.probe_started_at >= self.probe_lease_seconds:
                st.generation += 1
                st.probe_token = uuid.uuid4().hex
                st.probe_started_at = ts
                return True, st.probe_token, "half_open"
            return False, None, "half_open"

    def record_success(self, key: str, probe_token: str | None = None, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        with self._lock:
            st = self._get(key)
            if st.state == "half_open":
                if probe_token and probe_token == st.probe_token:
                    st.state = "closed"
                    st.failures.clear()
                    st.probe_token = None
                    st.generation += 1
                    st.transitions.append({"state": "closed", "at": ts, "gen": st.generation})
            elif st.state == "closed":
                cutoff = ts - self.window_seconds
                while st.failures and st.failures[0] <= cutoff:
                    st.failures.popleft()

    def record_failure(self, key: str, probe_token: str | None = None, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else now
        with self._lock:
            st = self._get(key)
            if st.state == "half_open":
                if probe_token and probe_token == st.probe_token:
                    st.state = "open"
                    st.opened_at = ts
                    st.probe_token = None
                    st.generation += 1
                    st.transitions.append({"state": "open", "at": ts, "gen": st.generation})
                return
            if st.state == "closed":
                cutoff = ts - self.window_seconds
                while st.failures and st.failures[0] <= cutoff:
                    st.failures.popleft()
                st.failures.append(ts)
                if len(st.failures) >= self.failure_threshold:
                    st.state = "open"
                    st.opened_at = ts
                    st.generation += 1
                    st.transitions.append({"state": "open", "at": ts, "gen": st.generation})

    def snapshot(self) -> dict[str, dict[str, object]]:
        with self._lock:
            return {
                k: {
                    "state": v.state,
                    "recent_failures": len(v.failures),
                    "generation": v.generation,
                    "transitions": v.transitions[-5:],
                }
                for k, v in self._states.items()
            }

    def reset(self) -> None:
        with self._lock:
            self._states.clear()
