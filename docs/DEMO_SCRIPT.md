# Tomato AI Platform — Demo Script & Walkthrough Answers

## Five-minute live demo (simulator local; switch `PROVIDER_MODE=live` for live demo)

| Time | Action | What to explain |
| --- | --- | --- |
| 0:00–0:35 | Sign in at `http://127.0.0.1:8080` (focus password to show the privacy mascot swap). Open **Home**. | One gateway for 40 teams; animated Tempo WebP mascots always move automatically, reduced motion honored; simulator or live badge. |
| 0:35–1:15 | **Teams & API Keys** → create disposable team or view seeded team → issue key (shown once), note masked prefix/hash/revocation. | Keys are hashed with a server-side pepper, scoped to one team, immediately revocable; no admin key in browser bundle. |
| 1:15–1:55 | **Playground**: send a streamed request (`model: auto`), then set `Fail openai` chaos and send again. Watch Request state mascot: waiting/streaming → complete. | Routing policy, SSE framing, diagnostic headers `X-Tomato-Provider`, `X-Tomato-Cache`, `X-Tomato-Fallback`; chaos is request-local, zero upstream I/O/cost, no breaker pollution. |
| 1:55–2:25 | Ask FAQ twice with paraphrase (`How long does a refund take?` / `How long will a refund take?`) then change a slot (`7 days` vs `30 days`). | Semantic cache scope/slot-safe paraphrase hit vs dangerous near-match miss; hits consume RPM but zero provider tokens. |
| 2:25–3:05 | Send a synthetic PII prompt and a blocked topic (e.g. `gambling`). | Redaction counts by type only, Hindi/Devanagari digits, provider sees placeholders, blocked topic returns 400 before dispatch. |
| 3:05–3:45 | **Evaluations**: show completed 2×2 run (v1/v2 × sim-openai/sim-anthropic), cells, failures, cost; promote a prompt in **Prompts**, show rollback. | Immutable versions, strict renderer, 4×20=80 calls through gateway with strict model pin, promotion invalidates cache. |
| 3:45–4:30 | **Refund Agent**: demo-A, TM-1042 with `Fail openai` chaos → confirm once → receipt; replay confirm; then TM-1043 review, TM-1045 cross-customer denial. | Server-held confirmation, server-derived amount, one `UNIQUE(order_id)` refund, idempotent replay, linked traces; headset mascot shows needs-confirmation vs success vs already-refunded without raw JSON leaks. |
| 4:30–5:00 | **Traces / Analytics** and load evidence. | Async bounded telemetry, p50/p95, ledger spend, cache/fallback rates; 50-stream benchmark p95 37–44 ms < 50 ms on local SQLite baseline. |

## Walkthrough question answers

### 1. Where does the hot path end?

Point to `services/gateway/app.py::chat_completions`. On the request path: bounded body read → team key auth + route policy read → shared RPM admission (`services/gateway/limits.py`) → request validation/guardrails → route ranking → cache eligibility/lookup → atomic budget/token reservation (`services/gateway/accounting.py`) → provider I/O (streaming or JSON) → schema validation/repair → settlement into `usage_ledger` → response.

The trace is **offered non-blockingly** via `AsyncTracePipeline.offer()` (`put_nowait` into a bounded queue). A background worker batches and persists traces (or publishes to Redis Streams in Compose mode). Dashboard, evals, shadow calls and trace storage never decide whether a team can spend money. On streaming, settlement and trace offer are finalized before the terminal `[DONE]` so a client disconnecting immediately cannot cancel trace delivery; a guarded best-effort finalizer covers abrupt disconnects.

### 2. How does the circuit breaker open and close?

`services/gateway/breaker.py`. Breaker state is keyed by `provider:upstream_model`. Real qualifying retryable failures inside a rolling 30 s window open the circuit at 5 failures (`BREAKER_FAILURE_THRESHOLD`, `BREAKER_WINDOW_SECONDS`). While open, eligible alternate providers are tried. After `BREAKER_OPEN_SECONDS` (30 s) one request receives a shared exclusive probe lease; other requests continue on alternatives. A successful probe closes and clears failures; a failed/abandoned probe reopens with a fresh cooldown and generation. Request-local `X-Tomato-Chaos: fail-provider=...` injections are recorded as `injected=true` attempts with zero upstream I/O, zero cost and never touch shared breaker statistics. Tests: `test_circuit_breaker_open_half_open_close`, `test_chaos_does_not_poison_breaker_state`, both live-failover directions prepared in `tests/test_live_providers.py`.

### 3. How do you prevent the cache from serving a wrong answer?

`services/gateway/cache.py`. Eligibility admits only safe short single-turn English FAQ requests: streaming, tools, structured output, PII/redactions, chaos, eval, shadow, high temperature and order-specific IDs bypass. Scope hash binds team ID (from the key only), route, policy revision, prompt slug/version, selected model, system/developer instructions, generation settings, embedder revision, safety revision, locale and knowledge revision. A slot signature protects numbers, units/currency, order state, negation/polarity and intent bucket — so `7 days` vs `30 days` and `delivered` vs `undelivered` hash to different slots and miss even at high vector similarity. Lookup requires scope + slot match inside the DB query; close disagreeing neighbors miss; TTL (900 s default) and prompt promotion/model/policy changes invalidate. The response is sanitized and refusal/PII answers are not cached. Embedder overload degrades to cache bypass/miss with normal provider call; RPM and budget checks always run first. Tests prove paraphrase hit, slot/tenant/order-specific misses, revision invalidation and E2E evidence.

### 4. What breaks first at 10× traffic?

Current measured bottleneck at 50 streams is **single-writer local SQLite contention** on budget reservations/settlements and the 4-worker Python event-loop admission CPU, not provider throughput. At 10× (500 concurrent streams), expect SQLite write-lock waits and CPU queues to dominate first; upstream 429s/pool limits would appear only after local capacity is addressed. Evidence: local benchmark p50 ~15.5 ms/p95 ~38–44 ms at 50 streams, with tail driven by SQLite writes; optimizations already batched trace writes, shortened lock retries, removed an admission thread round trip, and cached the catalog. Remediation for higher load: run the implemented Compose path with PostgreSQL (row-level atomic budget updates), Redis Lua shared RPM, Redis Streams trace workers, multiple gateway replicas and a separate read/reporting path; scale stateless gateways/workers independently and bound DB/pool concurrency. This is a projection until Docker/Postgres can be executed and measured.

## Known limitations to state honestly

- All live-provider results are **pending**: `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` are not configured. Simulator results do not prove live provider behavior.
- Docker/Compose/PostgreSQL+pgvector/Redis runtime is **not executed** here (Docker unavailable); local evidence uses SQLite + in-memory RPM + direct trace persistence.
- The CI/live/GitHub deployment steps are prepared but not published; repository creation/visibility/creation-date compliance remains blocked without explicit publication authorization and the assignment unlock timestamp.
- Lexical topic matching and pattern-based PII detection have documented recall/precision limits; no claim of semantic classification is made.
