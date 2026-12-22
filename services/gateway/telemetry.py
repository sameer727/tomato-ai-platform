"""M7: Non-blocking bounded async trace queue & batch writer."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from collections import deque
from typing import Any

from packages.contracts.security import utc_now_iso
from packages.storage.db import TomatoDB


class AsyncTracePipeline:
    """Bounded in-process queue with background batch persistence.

    Hot path uses `offer()` (non-blocking). Trace destination stalls never delay chat.
    In Docker/Redis mode, the publisher pushes to Redis Streams (XADD) and the
    standalone trace_worker consumes via XREADGROUP + XACK.
    """

    def __init__(self, db: TomatoDB, maxsize: int = 10000, batch_size: int = 50) -> None:
        self.db = db
        self.maxsize = maxsize
        self.batch_size = batch_size
        self._queue: asyncio.Queue[dict[str, Any]] | None = None
        self._fallback_buf: deque[dict[str, Any]] = deque(maxlen=maxsize)
        self._lock = threading.Lock()
        self._task: asyncio.Task[None] | None = None
        self._running = False
        self.dropped_count = 0
        self.persisted_count = 0
        self.paused = False
        self._latency_samples: dict[str, deque[float]] = {}

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._queue = asyncio.Queue(maxsize=self.maxsize)
        self._task = asyncio.create_task(self._worker())

    async def stop(self) -> None:
        self._running = False
        await self.flush()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    def offer(self, trace: dict[str, Any], attempts: list[dict[str, Any]] | None = None) -> bool:
        """Non-blocking enqueue. Never awaits DB or broker I/O."""
        item = {"trace": trace, "attempts": attempts or []}
        model_alias = trace.get("selected_model")
        lat = trace.get("total_latency_ms")
        if model_alias and isinstance(lat, (int, float)) and trace.get("outcome") == "success":
            with self._lock:
                dq = self._latency_samples.setdefault(model_alias, deque(maxlen=100))
                dq.append(float(lat))

        if self._queue is not None:
            try:
                self._queue.put_nowait(item)
                return True
            except asyncio.QueueFull:
                self.dropped_count += 1
                return False
        with self._lock:
            if len(self._fallback_buf) >= self.maxsize:
                self.dropped_count += 1
                return False
            self._fallback_buf.append(item)
            return True

    def get_latency_stats(self) -> dict[str, float]:
        with self._lock:
            return {
                k: sum(v) / len(v)
                for k, v in self._latency_samples.items()
                if v
            }

    def health(self) -> dict[str, Any]:
        qsize = self._queue.qsize() if self._queue is not None else len(self._fallback_buf)
        return {
            "backlog": qsize,
            "dropped": self.dropped_count,
            "persisted": self.persisted_count,
            "paused": self.paused,
            "maxsize": self.maxsize,
        }

    def persist_batch(self, batch: list[dict[str, Any]]) -> None:
        if not batch:
            return
        now = utc_now_iso()
        with self.db.tx() as conn:
            for item in batch:
                t = item["trace"]
                conn.execute(
                    """
                    INSERT OR IGNORE INTO traces (
                        request_id, team_id, key_id, route_name, policy, policy_revision,
                        prompt_slug, prompt_version, requested_model, selected_provider,
                        selected_model, fallback_used, fallback_reason, chaos_target,
                        cache_status, cache_similarity, cache_bypass_reason, redactions_json,
                        blocked_policy_id, schema_result, repair_count, streaming,
                        status_code, outcome, error_code, total_latency_ms, first_content_ms,
                        overhead_ms, prompt_tokens, completion_tokens, total_tokens,
                        cost_inr, session_id, eval_run_id, ab_variant, ab_served_variant,
                        is_shadow, created_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        t["request_id"],
                        t.get("team_id"),
                        t.get("key_id"),
                        t.get("route_name", "default"),
                        t.get("policy", "cheapest"),
                        int(t.get("policy_revision", 1)),
                        t.get("prompt_slug"),
                        t.get("prompt_version"),
                        t.get("requested_model", "auto"),
                        t.get("selected_provider"),
                        t.get("selected_model"),
                        1 if t.get("fallback_used") else 0,
                        t.get("fallback_reason"),
                        t.get("chaos_target"),
                        t.get("cache_status", "bypass"),
                        t.get("cache_similarity"),
                        t.get("cache_bypass_reason"),
                        json.dumps(t.get("redactions", {})),
                        t.get("blocked_policy_id"),
                        t.get("schema_result"),
                        int(t.get("repair_count", 0)),
                        1 if t.get("streaming") else 0,
                        int(t.get("status_code", 200)),
                        t.get("outcome", "unknown"),
                        t.get("error_code"),
                        float(t.get("total_latency_ms", 0.0)),
                        t.get("first_content_ms"),
                        t.get("overhead_ms"),
                        int(t.get("prompt_tokens", 0)),
                        int(t.get("completion_tokens", 0)),
                        int(t.get("total_tokens", 0)),
                        float(t.get("cost_inr", 0.0)),
                        t.get("session_id"),
                        t.get("eval_run_id"),
                        t.get("ab_variant"),
                        t.get("ab_served_variant"),
                        1 if t.get("is_shadow") else 0,
                        t.get("created_at", now),
                    ),
                )
                for a in item.get("attempts", []):
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO trace_attempts (
                            attempt_id, request_id, attempt_index, provider, model_alias,
                            upstream_model, injected, status, error_code, latency_ms,
                            prompt_tokens, completion_tokens, cost_inr, created_at
                        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            a["attempt_id"],
                            t["request_id"],
                            int(a.get("attempt_index", 0)),
                            a["provider"],
                            a["model_alias"],
                            a["upstream_model"],
                            1 if a.get("injected") else 0,
                            a["status"],
                            a.get("error_code"),
                            float(a.get("latency_ms", 0.0)),
                            int(a.get("prompt_tokens", 0)),
                            int(a.get("completion_tokens", 0)),
                            float(a.get("cost_inr", 0.0)),
                            a.get("created_at", now),
                        ),
                    )
        self.persisted_count += len(batch)

    async def flush(self) -> None:
        batch: list[dict[str, Any]] = []
        if self._queue is not None:
            while not self._queue.empty():
                batch.append(self._queue.get_nowait())
        with self._lock:
            while self._fallback_buf:
                batch.append(self._fallback_buf.popleft())
        if batch:
            await asyncio.to_thread(self.persist_batch, batch)

    async def _worker(self) -> None:
        while self._running:
            if self.paused:
                await asyncio.sleep(0.05)
                continue
            batch: list[dict[str, Any]] = []
            try:
                assert self._queue is not None
                first = await asyncio.wait_for(self._queue.get(), timeout=0.1)
                batch.append(first)
                while len(batch) < self.batch_size and not self._queue.empty():
                    batch.append(self._queue.get_nowait())
            except asyncio.TimeoutError:
                pass
            except asyncio.CancelledError:
                break
            if batch:
                try:
                    await asyncio.to_thread(self.persist_batch, batch)
                except Exception:
                    self.dropped_count += len(batch)
