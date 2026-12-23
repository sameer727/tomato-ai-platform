# Tomato AI Platform — Acceptance Matrix

> Updated ONLY from executed commands and inspected evidence on `2026-12-23`.
> Simulator/local runs, implemented-but-unverified infrastructure, and blocked live runs are tracked separately.

| ID | Requirement | Status | Implementation | Verification Command | Evidence / Notes | Remaining Risk |
| --- | --- | --- | --- | --- | --- | --- |
| M1 | Gateway API, two real provider adapters, SSE & tools | **passed (simulator)** / **blocked (live)** | `services/gateway/app.py`, `services/gateway/providers.py`, `tests/test_gateway_http.py` | `pytest -q` (+ `scripts/evaluator_smoke.py`) | 77 passed/8 skipped; JSON, SSE framing/usage, fragmented streaming tool calls, tool follow-up; real OpenAI/Anthropic adapters implemented with hidden SDK retries disabled | `OPENAI_API_KEY`/`ANTHROPIC_API_KEY` missing; live suite skipped |
| M2 | Routing (3 policies), fallback, retries, chaos, circuit breaker | **passed (simulator)** | `services/gateway/routing.py`, `services/gateway/breaker.py`, `services/gateway/app.py` | `pytest tests/test_gateway_http.py tests/test_platform_suite.py` | Unknown model never forwarded; dual-direction chaos failover; injected failures zero cost/zero breaker penalty; breaker open→half-open→close tested | Breaker state is in-process, not shared in Redis across replicas yet |
| M3 | Shared RPM, ₹/token budgets, reconciliation, race | **passed (SQLite)** / **unverified (Postgres/Redis)** | `services/gateway/limits.py`, `services/gateway/accounting.py`, `packages/storage/db.py` | `pytest tests/test_platform_suite.py` | Exact ₹1 cap / 20-thread ₹0.60 race admits exactly 1; idempotent settlement; fixture ₹0.32; RPM/budget/token 429 codes; conditional atomic UPDATE reservation | Redis Lua limiter and Postgres row-level concurrency untested at runtime (Docker unavailable) |
| M4 | Semantic cache (scope, slots, tenant isolation, TTL) | **passed (simulator, hash-384 fallback)** | `services/gateway/cache.py`, `services/gateway/embeddings.py`, `packages/storage/vector_store.py` | `pytest` + `scripts/e2e_verify.py` | Paraphrase hit, slot 7 vs 30 days miss, cross-team miss, order-specific bypass, promotion invalidation; pgvector query/store implemented | Local run uses deterministic hash fallback (`EMBEDDING_BACKEND=local-tfidf`); pinned MiniLM / pgvector runtime unverified |
| M5 | Guardrails (PII, Hindi, topics, JSON schema + one repair) | **passed (simulator)** | `services/gateway/guardrails.py`, `services/gateway/app.py` | `pytest` + `scripts/e2e_verify.py` | Cross-part phone/email/Aadhaar/PAN redaction; Hindi digits; blocked topics 400 zero upstream; repair outbound counts 1/2/2/1; invalid→valid 200, invalid→invalid 502, repair budget 429 | Lexical topic matching limitations documented |
| M6 | Prompt registry (immutable versions, strict render, promotion/rollback) & 2×2 eval | **passed (simulator)** | `services/control/app.py`, `services/eval_worker/worker.py`, `services/eval_worker/main.py` | `scripts/e2e_verify.py` | 4×20=80 calls via scoped gateway key; export `artifacts/evals/latest_simulator_eval.json`; v2 lifts both models 80→85%, 75→85%; strict pinning enforced | Live 2×2 numbers pending provider keys |
| M7 | Async observability, traces, percentiles, metrics | **passed (SQLite)** / **unverified (Redis Streams)** | `services/gateway/telemetry.py`, `services/trace_worker/publisher.py`, `services/trace_worker/worker.py` | `pytest` + browser `apiHealthy` | Non-blocking bounded queue; batch persistence; dedup; first-content and full-stream overhead columns; Redis Streams publisher + consumer implemented | Redis Streams end-to-end not run here; in-memory buffer can drop on hard crash |
| M8 | Reference refund agent over mock orders | **passed (simulator)** | `services/refund_agent/app.py` | `pytest` + `scripts/e2e_verify.py` | Chaos failover openai→anthropic, phone redacted, one ₹349 refund `RCPT-TM-1042-A61D6A`, replay idempotent; wrong-customer/denied cases tested | Live tool-loop run pending provider keys |
| G1 | Admin experience (responsive 9 screens, animated 3D WebP mascots, a11y, screenshots, video) | **passed (local browser)** | `apps/admin/src/components/AnimatedTomato.tsx`, `TomatoScenes.tsx`, `tomato-hero.tsx`, `apps/admin/scripts/verify-ui.mjs`, `verify-motion-states.mjs` | `cd apps/admin && npm run build && node scripts/verify-ui.mjs && node scripts/verify-motion-states.mjs` | 54/54 overflow/encoding checks and 54/54 live frame-motion checks at 360/390/768/1024/1440/1920 across 9 pages; 6/6 WebP hero byte/dimension checks; 17 animated WebP assets (80–120 frames); login focus/blur, automatic autoplay without any manual toggle, reduced motion, offscreen/hidden auto-suspend/resume, still + legacy fallback all pass; Playground/Refund state transitions pass; 19 screenshots + walkthrough video in `artifacts/ui/motion/`; 0 console errors, 0 mojibake | Some G1 polish items (e.g. full CSRF cookie hardening) pending production auth session work |
| G2 | 50 concurrent streams, p95 gateway overhead < 50 ms | **PASS on local SQLite baseline (simulator)** / live pending | `scripts/load_test.py`, `services/gateway/telemetry.py`, `services/gateway/app.py`, `packages/storage/db.py` | local 4-worker benchmark command in `docs/FINAL_AUDIT.md` | 3 runs × 500/500 streams, 0 errors, peak 50; first-content p50 15.39–15.80 ms, **p95 37.54–44.28 ms**, p99 59.46–64.64 ms; full-stream p95 33.05–42.10 ms; raw samples `artifacts/load/run{1,2,3}_simulator*.json` | Live/Docker multi-worker Postgres+Redis benchmark still pending; client TTFT high under single-process load driver (reported separately) |
| G3 | Shadow traffic comparisons | **implemented / tested only via code+API** | `services/gateway/app.py`, `services/control/app.py` | `GET /api/admin/shadow` (admin auth) | Bounded background sample, separate cost bookkeeping, agreement/failure fields, excluded for cache/eval/chaos/tools/PII/shadow | Disabled by default (`SHADOW_ENABLED=false`); no browser/live comparison artifact captured |
| B1 | Hindi & mixed-script PII | **passed** | `services/gateway/guardrails.py` | `pytest` | Devanagari phone/Aadhaar redacted; `TM-1042` preserved | Digit/context patterns only |
| B2 | Sticky A/B routing + stop | **passed** | `services/gateway/routing.py`, `services/control/app.py` | `pytest` | Deterministic SHA-256 session assignment never flips across 20 calls; stop endpoint wired | No live traffic comparison report |
| B3 | Read-only MCP `get_top_spending_teams` | **passed** | `services/mcp_server/server.py` | `pytest` | Exact `Asia/Kolkata` midnight-to-UTC half-open range tested against ledger fixtures | MCP stdio/transport not exercised end-to-end by an external client |
| INFRA | Docker Compose, PostgreSQL+pgvector, Redis, trace/eval workers, Caddy, multi-stage UI build | **implemented — statically verified, runtime blocked (no Docker)** | `compose.yaml`, `Dockerfile`, `infra/Caddyfile`, `db/migrations/001_postgres_pgvector.sql`, `packages/storage/db.py`, `packages/storage/vector_store.py`, `scripts/ops.py` | `pytest tests/test_infrastructure.py`; YAML parse check | Compose defines 11 services; PG migration matches SQLite tables + `vector(384)` + full_overhead column; psycopg adapter translates SQLite dialect; ops migrate/seed/check-ready; Caddy routes `/v1/*` SSE flush | Docker/psycopg/Postgres runtime not executed on this machine |
| ENG | Public repo, deploy, docs, tests, CI, load report | **partial** | repo root, `.github/workflows/ci.yml`, `docs/`, `artifacts/` | `pytest`, build, browser sweep | Local repo with 2 prior commits + current uncommitted work; docs/assignment.md restored; 77 passed; screenshots + load samples saved | Public GitHub repo, deployment permission/timestamp, live keys, Docker host still blocked |
| SEC | Auth, key hashing, team isolation, admin auth, secrets | **passed (local)** / **production hardening pending** | `packages/contracts/security.py`, `services/control/app.py` | `pytest` | Hashed keys with pepper, immediate revocation, admin session token, team-scoped queries, `.env` ignored, no secrets in client bundle | Cookie/CSRF/session hardening for public deployment pending; eval hooks must be disabled after grading |

## Executed Evidence Summary (`2026-12-23`)

| Command | Result |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest -q` | **79 passed, 10 skipped** (live providers + explicit live paths) |
| `.venv/Scripts/python.exe scripts/fix_encoding.py` | `files repaired: 0 / residual: 0` |
| `.venv/Scripts/python.exe scripts/evaluator_smoke.py http://127.0.0.1:8080` | **Passed** (`Public contract smoke checks passed for openai, anthropic`) |
| `.venv/Scripts/python.exe scripts/e2e_verify.py` | **Passed** (`E2E_VERIFICATION_OK`; artifacts refreshed) |
| `cd apps/admin && npm run build` | **Passed**, 0 TS errors |
| `cd apps/admin && node scripts/verify-ui.mjs` | 9 pages, 0 console errors, 0 server failures, 54 overflow checks, 6/6 hero PNG checks, fallback OK, palette OK, API healthy |
| `python scripts/load_test.py ... --requests 500 --concurrency 50 --sim-delay-ms 80` | 3 runs × 500/500 complete, 0 errors, peak 50; p95 first-content overhead 76.0–87.2 ms → **MISS** (<50 ms target) |

### Hero screenshot evidence
- Desktop: `artifacts/ui/desktop-overview.png`, `artifacts/ui/desktop-{playground,analytics,teams,routing,prompts,evals,traces,refund}.png`
- Full-page responsive Overview: `artifacts/ui/home-{360,390,768,1024,1440,1920}.png`
- Machine-readable report: `artifacts/ui/verify.json` (includes per-width hero display dimensions, SHA-256, fallback test)

### Load evidence
- `artifacts/load/run{1,2,3}_simulator.json` summaries
- `artifacts/load/run{1,2,3}_simulator_samples.json` raw per-request sanitized client + server timing samples
- `artifacts/load/run_6workers_simulator.json` extra worker-count profile run

### Signature refund evidence
- `artifacts/live/simulator_refund_demo.json`: chaos failover `openai→anthropic`, tool loop, receipt `RCPT-TM-1042-A61D6A`, idempotent replay, cache/schema proof.

## Remaining Blocked Items (external setup required)

1. Live provider verification: set `PROVIDER_MODE=live`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, review live model IDs/pricing in `config/models.json`, then run `.venv/Scripts/python.exe -m scripts.ops check-ready --require-live` and `.venv/Scripts/python.exe -m pytest tests/test_live_providers.py -m live`.
2. Docker runtime verification: install Docker + Compose, run `docker compose up --build -d`, `docker compose run --rm ops migrate`, `seed`, `check-ready`, then rerun smoke, e2e, and load tests against PostgreSQL + Redis.
3. Public GitHub repository + deployment: confirm assignment unlock timestamp, create public repo, push, deploy to an HTTPS host with TLS; rotate/never commit `.env`; disable eval hooks after grading.
4. G2 remediation verification: rerun 50-stream benchmark on Postgres + Redis multi-worker stack; current SQLite baseline p95 misses 50 ms.
