# Performance Profiling & Benchmark Report

> **Upstream disclosure**: All benchmarks below ran against the deterministic local **simulator** (`sim_delay_ms=80`), excluding upstream wait time via monotonic server timestamps (`t0` accepted, `t1` upstream dispatch, `t2` first upstream content, `t3` first downstream send). They do **not** measure live OpenAI/Anthropic latency or PostgreSQL+Redis throughput.

## Per-stage micro-profile (single worker, uncontended SQLite)

| Stage | Mean latency |
| --- | ---: |
| `auth+route` (indexed lookup) | `0.100 ms` |
| `json+pydantic` validation | `0.013 ms` |
| `blocked_topics` check | `0.020 ms` |
| `sanitize_messages` (PII) | `0.019 ms` |
| `reserve_attempt` (SQLite write, uncontended) | `0.214 ms` |
| **Total uncontended admission** | **`0.366 ms`** |

## Defect identified and fixed

Commit `27d2269` called `reserve_attempt()` synchronously on the asyncio event loop at 3 sites in `services/gateway/app.py` (streaming, non-streaming, schema repair). Under 4-worker SQLite `BEGIN IMMEDIATE` contention, retry sleeps stalled all concurrent SSE streams on the same worker. All 3 call sites now use `await run_blocking(reserve_attempt, ...)` on `_db_executor`.

## Post-fix 5-run benchmark (`artifacts/load/final_5runs/`, 50 concurrent × 500 requests, none discarded)

Configuration: Windows 11, Python 3.13.14, 12 logical CPUs, 4 uvicorn workers, SQLite WAL, `TRACE_FLUSH_INTERVAL_MS=500`, `TRACE_BATCH_SIZE=200`, `sim_delay_ms=80`, separate warm-up wave (20 streams on disposable client), cache bypassed (`stream=true`).

| Run | Completed / Attempted | Errors | Throughput | First-Content p50 / p95 / p99 | Full-Stream p50 / p95 / p99 | Traces | Verdict (<50 ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 492 / 500 | 8 (`ReadTimeout`) | 10.86 rps | 23.02 / 102.99 / 158.26 ms | 20.97 / 71.19 / 113.33 ms | 496/500 | MISS |
| 2 | 500 / 500 | 0 | 34.86 rps | 20.68 / **48.66** / 77.69 ms | 19.34 / **43.70** / 75.23 ms | 500/500 | **PASS** |
| 3 | 500 / 500 | 0 | 34.16 rps | 22.92 / 59.99 / 83.64 ms | 21.23 / 55.65 / 79.43 ms | 500/500 | MISS |
| 4 | 500 / 500 | 0 | 34.57 rps | 22.69 / 64.03 / 87.71 ms | 20.95 / **45.84** / 75.87 ms | 500/500 | MISS |
| 5 | 500 / 500 | 0 | 62.98 rps | 11.03 / **47.58** / 76.19 ms | 10.32 / **46.29** / 75.50 ms | 500/500 | **PASS** |

- Earlier clean-SQLite 3-run baseline (`artifacts/load/baseline_sqlite/`): **3/3 PASS** (first-content p95 `37.54–44.28 ms`, 0 errors).
- **Honest verdict**: On Windows SQLite with 4 worker processes contending on a single WAL file and ~1–15 ms OS sleep granularity inside `BEGIN IMMEDIATE` retries, the `< 50 ms` p95 target is **not consistently met across all 5 repetitions** (2/5 PASS, 3/5 MISS; 3/3 PASS on the earlier clean baseline). Production PostgreSQL row-level locking + Redis Lua RPM removes the single-writer file lock bottleneck; running the 50-stream benchmark against a multi-worker Postgres+Redis deployment remains recommended once hosted.
