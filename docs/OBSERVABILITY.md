# Asynchronous Observability & Trace Reconciliation

Implementation: `services/gateway/telemetry.py`, `services/trace_worker/worker.py`, `services/trace_worker/publisher.py`.
Evidence: `artifacts/evidence/trace_reconciliation.json`.

## Pipeline architecture

```mermaid
flowchart LR
    G["Gateway hot path"] -- "put_nowait (never awaited)" --> Q["Bounded in-memory queue (10,000)"]
    Q --> P["Background flusher (batch 200 / 200 ms)"]
    P -- "local SQLite mode" --> DB[("traces + trace_attempts")]
    P -- "Compose / Redis mode" --> RS["Redis Streams (tomato:traces)"]
    RS -- "XREADGROUP" --> W["trace_worker"]
    W -- "INSERT OR IGNORE + XACK" --> DB
    W -- "XAUTOCLAIM idle > 30s" --> RS
    W -- "after 5 failures" --> DLQ["tomato:traces:dead"]
```

- Hot path calls `AsyncTracePipeline.offer()`, which uses `put_nowait()` into a bounded queue and never waits for SQLite, PostgreSQL, or Redis.
- On SSE streams, settlement and `offer()` execute **before** emitting `data: [DONE]`, preventing clients that close immediately at `[DONE]` from canceling trace persistence.
- `persist_trace_batch()` uses `INSERT OR IGNORE` keyed by `request_id` and `attempt_id`, guaranteeing idempotency across retries and consumer restarts.
- Redis publish failures retain batches in a bounded `_retry_buf` and increment `publish_failures` (exposed via `/health/ready`) without failing chat requests.
- `test_redis_streams_trace_consumer_end_to_end` verifies live `XADD` → `XREADGROUP` → Postgres persist → `XACK`, duplicate deduplication, and `lag().pending == 0` in GitHub Actions CI.

## Reconciliation of the 4 missing traces in Benchmark Run 1

An earlier report noted `496/500` server traces in `artifacts/load/final_5runs/run1.json`. Exact per-request-ID reconciliation (`artifacts/evidence/trace_reconciliation.json`) established:

- **2,500 attempted** across Runs 1–5 (`500` per run).
- **2,496 received `X-Request-Id`** response headers from the gateway.
- **2,496 server traces persisted** (**100.0% server trace completeness**; `0` requests with `X-Request-Id` lost a trace).
- All **4 missing** entries were client-side `ReadTimeout` errors (`timeout=30.0s`) in Run 1 that **never received HTTP response headers** (`request_id=None`) during the cold 50-stream Windows TCP burst.
- The other 4 `ReadTimeout` errors in Run 1 *did* receive response headers and *were* traced (`server_overhead_ms`: 12.3–16.7 ms).
- Runs 2–5 each recorded `500/500` completed requests and `500/500` traces.
