# Tomato AI Platform — Technical Walkthrough & Interview Preparation

All answers below describe the **actual implementation** in this repository with exact file, function, and configuration references.

## 1. Architecture & Request Lifecycle

1. **What problem does Tomato AI solve?**
   It replaces ad-hoc direct LLM calls across 40 product teams with one centralized OpenAI-compatible gateway providing dual-provider failover, INR/token budget caps, PII/topic guardrails, semantic caching, immutable prompt versioning, async observability, and a safe refund-resolution reference agent.
2. **Why use a centralized LLM gateway?**
   Teams share one API contract (`POST /v1/chat/completions`), provider credentials stay isolated inside the gateway (`compose.yaml`), and cross-cutting policies (rate limits, billing, redaction, routing, tracing) are enforced uniformly without modifying every client app.
3. **Where does the request hot path end?**
   In `services/gateway/app.py::chat_completions`: bounded body read → key auth & route policy → shared RPM (`services/gateway/limits.py`) → validation/guardrails → route ranking → optional cache lookup → atomic budget reservation (`services/gateway/accounting.py`) → provider I/O → schema validation/repair → settlement → response. It ends **before** trace persistence, dashboard queries, eval runs, or shadow calls.
4. **Which work happens asynchronously?**
   Trace persistence (`AsyncTracePipeline.offer()` via `put_nowait()` into a bounded queue flushed by a background task / Redis Streams consumer), background shadow calls (`asyncio.create_task(_run_shadow_sample(...))`), cache writes (`store_cache_async`), and 2×2 evaluation jobs (`services/eval_worker/`).

## 2. Routing, Failover & Circuit Breaker

5. **How does the circuit breaker open?**
   `services/gateway/breaker.py::CircuitBreaker` tracks failures per `provider:upstream_model` over a rolling `BREAKER_WINDOW_SECONDS=30` window. On reaching `BREAKER_FAILURE_THRESHOLD=5` qualifying retryable failures, state transitions `closed → open`.
6. **What happens in the half-open state?**
   After `BREAKER_OPEN_SECONDS=30`, `acquire()` grants an exclusive `probe_token` lease (`probe_lease_seconds=15`) to **one** caller while all other concurrent callers keep routing to healthy fallback providers.
7. **How does the circuit breaker close?**
   When the holder of the active `probe_token` calls `record_success()`, failures are cleared and state returns to `closed`. A failed or expired probe reopens with a fresh cooldown.
8. **How does provider fallback work?**
   `rank_candidates()` (`services/gateway/routing.py`) orders eligible models according to `cheapest`, `fastest`, or `best_quality`. Unknown model strings (including `"auto"`) route by team policy and are never forwarded upstream.
9. **What happens when a provider fails mid-stream?**
   Before first content arrives, the gateway catches upstream/timeout errors, releases the reservation, records failure, and fails over to the next candidate. After first content is yielded to the client, it emits a terminal error event, finalizes settlement (provisional hold if usage unknown), and does not retry mid-stream.
10. **How is duplicate streaming content prevented?**
    Failover is strictly gated before client-visible frames leave `sse_generator()` (`services/gateway/app.py`), so bytes from two providers are never concatenated or duplicated.

## 3. Budgets, Rates & Data Stores

11. **How are token budgets enforced?**
    Before dispatch, `reserve_attempt()` (`services/gateway/accounting.py`) computes `estimated_input_tokens + max_output_tokens` and checks `spent_tokens + held_tokens + hold <= token_budget` atomically.
12. **How is INR cost calculated?**
    `packages/contracts/models.py::compute_cost_inr` applies per-million token pricing from `config/models.json` (handling input, cached input, cache creation/read, and output separately without double-counting) multiplied by `USD_INR` (default `84.0`).
13. **How are race conditions prevented?**
    A single atomic conditional `UPDATE budget_periods SET held_inr = held_inr + ?, held_tokens = held_tokens + ? WHERE ... AND spent_inr + held_inr + ? <= budget_inr + 1e-12 ...`. If `rowcount == 0`, the request is rejected with HTTP `429` (`budget_exceeded` / `token_budget_exceeded`) before any upstream call.
14. **Why use Redis?**
    Shared sliding-window Lua RPM limiting across replicas (`services/gateway/limits.py`) and durable decoupled trace ingestion via Redis Streams (`tomato:traces`).
15. **Why use PostgreSQL?**
    ACID row-level locking for multi-worker budget reservations, durable prompt registry, eval jobs, usage ledger, traces, and mock orders.
16. **Why use pgvector?**
    Stores 384-dimensional MiniLM embeddings directly alongside team/scope/slot metadata so similarity lookup (`1 - (embedding <=> ?::vector)`) executes in the same filtered SQL query (`packages/storage/vector_store.py`).

## 4. Semantic Cache

17. **How does semantic caching work?**
    Short single-turn non-streaming FAQ requests without PII/tools/order IDs are embedded with `sentence-transformers/all-MiniLM-L6-v2` (384 dims) and queried inside `(team_id, scope_hash, slot_hash, expires_at > now)`.
18. **How are incorrect semantic matches prevented?**
    Multiple layers: eligibility bypass (tools, streams, PII, chaos, eval, `TM-`/`ORD-`/`INV-`/`TXN-` IDs), `build_scope_hash` (tenant, prompt version, model, policy), `extract_slot_signature` (numbers, currency, negations, polarity states, proper nouns/possessives), disagreement guard (`LIMIT 2`), and output safety check. See `docs/CACHE_SAFETY.md`.

## 5. Guardrails & Privacy

19. **How are customer phone numbers protected?**
    `services/gateway/guardrails.py::redact_text` replaces Indian/international numbers with `[PHONE_N]` before outbound dispatch, caching, or logging, and joins multipart text arrays to block cross-part splitting evasion.
20. **How are Aadhaar and PAN redaction handled?**
    Aadhaar (12 digits) runs at higher priority than phone (10 digits) so partial spans are not clobbered; PAN matches `[A-Za-z]{5}\d{4}[A-Za-z]`. Order IDs (`TM-1042`) are preserved.
21. **How is Hindi PII detected?**
    `normalize_unicode_digits()` translates Devanagari digits (`०-९`) and other Unicode decimals to ASCII 1:1 before regex matching, keeping original-string replacement indices exact.
22. **How is JSON schema repair implemented?**
    `validate_json_response_format()` validates offline via `jsonschema` (remote `$ref` rejected). On first failure, the gateway sanitizes the candidate and issues **exactly one** metered repair call; a second failure returns HTTP `502` (`schema_validation_failed`).

## 6. Prompts, Evals & Refund Agent

23. **How are prompts promoted without deployment?**
    Control API updates `prompts.active_version` in the database; subsequent gateway requests read the new immutable version row and compute a new `scope_hash`, immediately invalidating stale cache entries.
24. **How are prompt evaluations scored?**
    `services/eval_worker/worker.py` runs each `(prompt_version, model_alias)` cell across the 20-case dataset through the gateway with strict model pinning (`X-Tomato-Strict-Model: true`) and deterministic label matching.
25. **How does the refund agent use tools?**
    `services/refund_agent/app.py` calls **only** `INTERNAL_GATEWAY_URL` using a scoped key (`AGENT_GATEWAY_KEY`) with `get_order`, `check_refund_eligibility`, and `create_support_ticket` — holding zero provider keys.
26. **How are duplicate refunds prevented?**
    Server-side confirmation tokens (`create_confirmation`), customer-ownership checks, and a database `UNIQUE(order_id)` constraint on `refunds`. Replaying confirmation returns the existing receipt with `idempotent_replay: true`.

## 7. Observability & Failure Recovery

27. **How does asynchronous tracing work?**
    Hot path calls `pipeline.offer()` (`put_nowait`). Background worker flushes batches of 200 every `200 ms` (or `500 ms` in benchmark config) via `INSERT OR IGNORE` (SQLite) or pipelined `XADD` (Redis Streams).
28. **What happens when Redis goes down?**
    `AsyncTracePipeline._publish_redis()` retains failed batches in bounded `_retry_buf`, increments `publish_failures`, and never blocks chat responses.
29. **What happens when the trace consumer stops?**
    Entries accumulate safely in Redis Streams `tomato:traces`. When `trace_worker` restarts, `XAUTOCLAIM` reclaims entries idle > 30s, writes idempotently via `INSERT OR IGNORE`, and sends `XACK` only after DB commit; poison entries move to `tomato:traces:dead` after 5 deliveries.

## 8. Performance & Scaling

30. **How was gateway overhead measured?**
    Four monotonic checkpoints in `services/gateway/app.py`: `overhead_ms = (t1 - t0) + (t_send - t2)` strips out upstream wait (`t2 - t1`), and `full_overhead_ms` strips awaited upstream I/O across the entire stream.
31. **What breaks first at 10× traffic?**
    Local SQLite single-writer `BEGIN IMMEDIATE` contention (uncontended admission work is only `0.366 ms`). Moving to PostgreSQL row-level locking + Redis Lua RPM + Redis Streams removes that bottleneck.
32. **How would the platform support 400 teams?**
    Stateless horizontally scaled gateway replicas behind Caddy/load balancer, connection-pooled PostgreSQL with pgvector HNSW/IVFFlat index once table sizes justify approximate search, Redis Cluster/Sentinel for RPM/breakers/streams, read replica for control-plane analytics, and per-team concurrency quotas.
33. **Key architectural trade-offs:**
    SQLite local default for zero-Docker developer onboarding vs PostgreSQL+Redis for multi-worker concurrency; in-process breaker (zero extra Redis hop) vs distributed breaker (planned for multi-replica); conservative lexical/slot cache guards (higher miss rate, fewer wrong hits).
34. **Why were these technologies selected?**
    FastAPI/httpx for async SSE; PostgreSQL+pgvector for ACID billing + filtered vector lookup in one DB; Redis for atomic Lua RPM + Streams; React/Vite/TypeScript for the responsive admin console; FastEmbed/MiniLM for local zero-cost 384-d embeddings.
35. **What would you improve with another month?**
    Move breaker state to Redis Lua, add PostgreSQL connection pooling (`psycopg_pool`), execute full multi-worker Postgres+Redis 50-stream & 500-stream load tests, add live eval CI under gated repository secrets, add OTel tracing export, and harden admin cookies/CSRF for multi-user RBAC.
