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
