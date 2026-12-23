# Architecture & Engineering Decisions

1. **Dual-mode Storage (`sqlite` local / `postgres` + `pgvector` Docker)**:
   - Reviewers can run the entire platform natively with zero Docker dependency using WAL-mode SQLite with `BEGIN IMMEDIATE` atomic transactions for reservations, settlements, promotions, and refunds.
   - Docker Compose / production deployments use the exact equivalent PostgreSQL + `pgvector` schema (`db/migrations/001_postgres_pgvector.sql`) and Redis Streams.

2. **Normalized Provider Adapters (OpenAI & Anthropic)**:
   - Hidden SDK retries are disabled so the gateway owns attempt budgets, backoff, circuit breakers, and cost reservations.
   - Both adapters translate JSON and SSE streaming responses, tool calls/results, stop reasons, and token usage (OpenAI cached prompt tokens subtracted from normal input; Anthropic `input + cache_creation + cache_read` summed accurately).

3. **Two-Phase Budget Accounting**:
   - Every billable attempt performs an atomic reservation (`spent + held + new_hold <= cap`) before upstream I/O and commits immediately so no DB lock is held during network calls.
   - Settlement is idempotent per `attempt_id` into the immutable `usage_ledger`. Unbilled/injected attempts are released cleanly.

4. **Semantic Cache Safety Guards**:
   - Uses 384-d normalized vectors with cosine similarity threshold (default `0.93`).
   - Enforces exact tenant ID, scope hash (route, policy rev, prompt version, model, system prompt), TTL, and a critical slot hash (numbers, negation/polarity, order state, intent bucket) so dangerous near-matches (`7 days` vs `30 days`, `delivered` vs `undelivered`) miss safely.
   - Bypasses streaming, tools, structured output, PII-bearing prompts, order-specific queries, evals, chaos, and shadow calls.

5. **Non-Blocking Async Telemetry**:
   - Request handlers call `put_nowait()` on a bounded in-memory queue (`TRACE_BUFFER_SIZE=10000`). A background worker flushes batches asynchronously so trace destination pauses never block chat latency.

6. **Server-Side Refund Agent Security**:
   - The refund agent holds zero provider credentials and communicates only with the gateway using a scoped API key.
   - Ownership, eligibility, explicit confirmation tokens, and single-refund uniqueness (`UNIQUE(order_id)`) are enforced atomically in the database.
   - The agent uses the team's `default` (cheapest) route so the chaos demo deterministically targets the preferred provider (`openai` by priority); under `PROVIDER_MODE=live` this still relies on configured priority/pricing.

7. **PostgreSQL Compatibility Layer**:
   - The repository uses one SQL surface; `translate_postgres_sql()` maps `?` to `%s` and `INSERT OR IGNORE` to `ON CONFLICT DO NOTHING`.
   - The PostgreSQL migration mirrors SQLite-compatible types (TEXT timestamps/JSON, DOUBLE PRECISION money, INTEGER booleans) plus a `vector(384)` embedding column, so both backends share identical application queries and tests.
   - Budget reservation uses one conditional `UPDATE ... WHERE spent + held + hold <= cap AND token_budget...` statement; ambiguous failures do one diagnostic SELECT to return `budget_exceeded` vs `token_budget_exceeded`.
   - Runtime verification of psycopg/pgvector was blocked because Docker is not installed locally; this is explicitly listed as an unverified path.

8. **Trace Delivery Modes**:
   - Local/memory mode flushes batches directly to SQL through a single dedicated DB worker thread to avoid GIL/lock thrash under burst concurrency.
   - Compose/Redis mode publishes batches to Redis Streams (`tomato:traces`) from the same bounded queue; `trace_worker` consumes with `XREADGROUP`, deduplicates idempotent inserts and ACKs after commit.
   - Streaming settlement/emit occurs before the terminal `[DONE]` frame so clients that close immediately cannot cancel trace delivery; a guarded best-effort finalizer covers disconnect paths.
   - Trace rows store both `overhead_ms` (first-content local overhead) and `full_overhead_ms` (admission-to-last-send minus measured upstream waits), populated from server monotonic timestamps; the load driver reads these from the admin trace API for the exact request IDs.

9. **Animated 3D Mascot Integration (Tomato Motion Kit)**:
   - Every visible mascot is now a transparent animated WebP loop from `apps/admin/public/tomato-motion/` rendered by `AnimatedTomato`/`TomatoScenes`; the old PNG hero was removed and original SVGs remain only as the last-resort fallback after both animated and still WebPs fail.
   - Scene states are derived from real request/turn facts: Playground `empty/waiting/streaming/complete/error`, Refund `ready/checking/confirming/needs_confirmation/new_refund/already_refunded/review/error`. Refund success only fires from a verified confirmed new receipt, and stale server pending tokens are ignored unless the current turn's eligibility tool result supports confirmation.
   - Motion respects `prefers-reduced-motion`, an accessible global pause toggle (login + shell), viewport intersection and hidden-tab visibility; legacy float/hover transforms on artwork parents were removed so the WebP itself supplies all movement.

10. **Load Test Interpretation**:
    - The load driver never estimates overhead by subtracting a percentile from another. It records server `overhead_ms`/`full_overhead_ms` per request and reports client TTFT/total separately.
    - Final local SQLite baseline at 50-way concurrency **passes** the 50 ms p95 target after trace batching/lingering, low-latency SQLite write-lock retry, direct admission auth/route read, cached catalog lookup and a fair warm-up client: p95 37.54–44.28 ms across three 500-stream runs with 4 workers and zero errors. The implemented PostgreSQL + Redis multi-worker path remains unverified at runtime without Docker.
