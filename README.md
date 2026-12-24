# Tomato AI Platform

Internal OpenAI-compatible LLM gateway built for **40 product teams**, featuring multi-provider routing and failover, atomic INR/token budgeting, slot-safe semantic caching, PII & Hindi/Devanagari redaction, JSON schema validation with single-shot repair, an immutable prompt registry, 2×2 evaluations, async observability, a responsive 9-page React admin console with continuously animated Tempo headphone-Tomato WebP mascots, and a server-authorized refund agent.

**[Live Demo](https://tomato-ai-platform-59ya.vercel.app)** · **[Architecture](ARCHITECTURE.md)** · **[GitHub Repository](https://github.com/sameer727/tomato-ai-platform)** · **[CI (`51533437882` — 4/4 PASS)](https://github.com/sameer727/tomato-ai-platform/actions/runs/51533437882)** · **[Final Submission](docs/FINAL_SUBMISSION.md)** · **[Requirement Matrix](docs/REQUIREMENT_MATRIX.md)** · **[Evaluation Report](docs/EVALUATION_REPORT.md)** · **[Performance](docs/PERFORMANCE.md)**

---

## Live Status & Evidence Transparency

| Surface | Status | Details |
| --- | --- | --- |
| **Live Public Deployment (Vercel Services)** | **READY** | [tomato-ai-platform-59ya.vercel.app](https://tomato-ai-platform-59ya.vercel.app) — public (no SSO wall), single origin (`admin` Vite SPA + `api/index.py` Python 3.12 FastAPI on Fluid Compute with SSE, 300s timeout). `GET /api/eval/providers` → `{"providers":["gemini"]}`. **14/14** external evaluator smoke checks PASS ([`vercel_smoke.json`](artifacts/deployment/vercel_smoke.json)). Live refund agent **PASS** (`RCPT-TM-1042-9B1AA1`, PII redacted, **3/3** linked traces in [`refund_live.json`](artifacts/deployment/refund_live.json)). |
| **Live Provider Mode (Gemini-only)** | **Operational (1 provider)** | Real API on Google's `$0` unpaid free tier (`PROVIDER_MODE=live`, `ALLOW_SINGLE_PROVIDER_LIVE=true`, [`config/models.gemini_only.json`](config/models.gemini_only.json)) across two distinct models (`gemini-3.1-flash-lite` & `gemini-3-flash-preview`): **10/10** strict adapter checks, **12/12** HTTP gateway checks, **5/5** live single-provider `pytest` checks (`test_live_failover_both_directions` skipped), **5/5** local refund agent scenarios (`RCPT-TM-1042-4A5240`). Honest flags: `live_operational=true`, `configured_provider_count=1`, `available_model_count=2`, `independent_provider_redundancy=false`, `assignment_provider_requirement_met=false`. |
| **GitHub Actions CI** | **4 / 4 PASS** | Run [`51533437882`](https://github.com/sameer727/tomato-ai-platform/actions/runs/51533437882): `frontend-build`, `backend-tests`, `postgres-redis-integration`, `docker-compose-smoke` (incl. `free_tier` & `gemini_only` prod Compose config, `ports={80,443}`, restart recovery). |
| **UI & Tempo Mascot** | **PASS** | 9 responsive pages, **54/54** overflow/encoding checks, **54/54** live motion checks, 17 animated WebP assets, autoplay with 0 manual toggles, 0 console errors ([`verify.json`](artifacts/ui/verify.json), [`walkthrough.mp4`](artifacts/ui/motion/walkthrough.mp4)). |
| **Public Repo** | **PUBLIC** | [`sameer727/tomato-ai-platform`](https://github.com/sameer727/tomato-ai-platform) (`createdAt: 2026-12-23T17:46:05Z`), zero secrets in git history. |

> **Architecture disclosure on Vercel:** The Vercel serverless deployment currently runs ephemeral `/tmp/tomato.db`, `REDIS_BACKEND=memory`, `EMBEDDING_BACKEND=hash-384-fallback`, and in-process async trace batching / agent sessions (`api/index.py` automatically switches to persistent PostgreSQL whenever `DATABASE_URL` or `POSTGRES_URL` is attached, e.g. Neon Free Postgres). The full 11-service persistent stack (`postgres`/`pgvector` + Redis Streams + dedicated `trace_worker`/`eval_worker` + MiniLM ONNX) lives in [`compose.yaml`](compose.yaml) / [`compose.prod.yaml`](compose.prod.yaml).
>
> **Simulator vs. live separation:** All 50-stream load benchmarks, dual-provider chaos failover, and full unthrottled 4×20 eval comparisons ran against the deterministic simulator (`PROVIDER_MODE=simulator`) and are strictly separated from live Gemini evidence. No fabricated second provider is claimed.

---

## Architecture

```mermaid
flowchart TD
    C["Team client / OpenAI SDK"] --> E["Public edge (Caddy :8080 / Vercel Services)"]
    U["Admin UI (React + TS, animated Tempo mascot)"] --> E
    E --> G["Gateway /v1/*"]
    E --> A["Control API /api/admin/* /api/eval/*"]
    E --> R["Refund agent /api/agent/*"]
    R --> G
    G --> P1["OpenAI / Gemini / Groq / Cerebras / FreePi adapters"]
    G --> P2["Anthropic adapter"]
    P1 --> SIM["Simulator in simulator mode"]
    P2 --> SIM
    G --> D[("SQLite WAL / PostgreSQL + pgvector")]
    G --> L[("In-process RPM / Redis Lua RPM")]
    G -.-> B["Non-blocking bounded trace queue"]
    B --> S["SQL batch writer / Redis Streams"]
    S --> W["Trace worker"]
    W --> D
    A --> D
    A --> J["Eval worker"]
    G --> CACHE["Semantic cache: slot-safe 384-d vectors"]
```

```mermaid
sequenceDiagram
    participant C as Client
    participant G as Gateway
    participant D as Budget/Ledger
    participant P as Provider/Simulator
    participant T as Trace pipeline
    C->>G: POST /v1/chat/completions (Bearer key)
    G->>G: Auth + key/team + route policy + RPM
    G->>G: Validate + redact PII + blocked topics
    G->>D: Atomic reserve (spent + held + hold <= cap)
    G->>P: Dispatch redacted request (upstream wait excluded from overhead)
    P-->>G: First content/tool event
    G-->>C: SSE headers + chunks
    G->>D: Idempotent settlement + usage_ledger (before [DONE])
    G-)T: put_nowait sanitized trace (never awaited)
    G-->>C: usage chunk (optional) + [DONE]
```

## Components

| Path | Responsibility |
| --- | --- |
| `services/gateway/` | OpenAI-compatible API, provider adapters, routing/circuit breaker, budgets, semantic cache, guardrails, async telemetry |
| `services/control/` | Eval hooks, admin teams/keys/routes, prompt registry, evals API, metrics, traces |
| `services/refund_agent/` | Tool-loop refund service with mock orders, server-side confirmation & idempotency (calls gateway only) |
| `services/trace_worker/` | Redis Streams consumer with `XREADGROUP`/`XACK`/`XAUTOCLAIM`/DLQ |
| `services/eval_worker/` | Quota-aware durable eval worker with job leases, per-model daily-quota pause, and clean resume |
| `services/mcp_server/` | Read-only MCP server with 5 parameterized spend & ops tools |
| `services/simulator/` | Deterministic provider simulator (OpenAI & Anthropic wire formats) |
| `api/index.py`, `vercel.json` | Single-origin Vercel Services entrypoint (`admin` Vite SPA + FastAPI serverless API) |
| `packages/contracts/` | Settings, catalog loader, startup validation, typed models, security helpers |
| `packages/storage/` | SQLite WAL + PostgreSQL (`psycopg_pool`) + `pgvector` repository layer |
| `apps/admin/` | 9-page React/TS/Vite admin console, animated WebP Tempo mascot kit, Playwright checks |
| `db/migrations/`, `db/seed/` | `pgvector` schema and idempotent 40-team/dataset/order seed |
| `infra/`, `scripts/`, `compose.yaml` | Caddy HTTPS edge, ops CLI, bootstrap, deploy/backup/restore, smoke/e2e/load drivers |

---

## Quick Start

### 1. Local Zero-Docker (Simulator Mode)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\bootstrap.py --mode simulator --enable-eval-hooks

cd apps/admin
npm install
npm run build
cd ..\..

# Terminal 1 — deterministic provider simulator
.\.venv\Scripts\python.exe -m uvicorn services.simulator.app:app --host 127.0.0.1 --port 8005
# Terminal 2 — single-origin edge (UI + gateway + control + refund agent)
.\.venv\Scripts\python.exe -m uvicorn services.edge.app:app --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080`. The local simulator bootstrap password is `ADMIN_BOOTSTRAP_PASSWORD` in `.env` (dev default `tomato-admin-local`; rejected in `APP_ENV=production`). `.env` is git-ignored and never committed.

### 2. Full 11-Service Docker Compose (PostgreSQL + pgvector + Redis + Caddy + Workers)

```bash
python scripts/bootstrap.py --mode simulator --enable-eval-hooks
docker compose up --build -d
docker compose run --rm ops python -m scripts.ops migrate
docker compose run --rm ops python -m scripts.ops seed
docker compose run --rm ops python -m scripts.ops check-ready
python scripts/evaluator_smoke.py http://localhost:8080
```

Production VM deployment (`compose.prod.yaml` + `infra/Caddyfile.prod` + `infra/oracle-cloud-init.sh` + `scripts/deploy.sh`) is documented in [`docs/DEPLOYMENT_GUIDE.md`](docs/DEPLOYMENT_GUIDE.md) and validated in GitHub Actions `docker-compose-smoke`.

### 3. Live Gemini-Only Mode

```bash
PROVIDER_MODE=live
ALLOW_SINGLE_PROVIDER_LIVE=true
MODEL_CATALOG_PATH=./config/models.gemini_only.json
GEMINI_API_KEY=<your-gemini-key>
GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
```

See [`.env.example`](.env.example) and [`.env.production.example`](.env.production.example) for the complete variable reference. `config/models.json` holds native OpenAI + Anthropic entries, `config/models.free_tier.json` holds Gemini/Groq/Cerebras, and `config/models.freepi.json` is retained only as an optional disclosed shared-account profile (never counted as independent redundancy).

---

## Public Evaluator Contract

When `TOMATO_EVAL_HOOKS=true` (returns `404` and ignores chaos header when `false`):

- `POST /api/eval/team` — accepts no body, `{}`, or `{rpm, budget_inr, blocked_topics}` → `200 {"api_key":"<new-key>"}` (`Cache-Control: no-store`; invalid types → `400`).
- `GET /api/eval/providers` → active provider names matching the chaos header (`{"providers":["gemini"]}` on the live Gemini-only Vercel deployment; `{"providers":["openai","anthropic"]}` in simulator/dual-provider mode).
- `POST /v1/chat/completions` — Bearer auth; OpenAI JSON or SSE (`stream: true`, `stream_options.include_usage`), tool calls, JSON schema repair; unknown/`"auto"` models route via team policy.
- `X-Tomato-Chaos: fail-provider=<name>` — request-local injected failure with zero upstream I/O, zero cost, zero breaker penalty, and cache bypass.

Response headers on successful chat completions: `X-Request-Id`, `X-Tomato-Provider`, `X-Tomato-Cache` (`hit`/`miss`/`bypass`), `X-Tomato-Fallback` (`true`/`false`).

```bash
BASE="https://tomato-ai-platform-59ya.vercel.app"

curl -fsS "$BASE/api/eval/providers"

KEY=$(curl -fsS -X POST "$BASE/api/eval/team" \
  -H 'Content-Type: application/json' \
  -d '{"rpm":30,"budget_inr":25.5,"blocked_topics":["gambling"]}' | jq -r .api_key)

curl -fsS "$BASE/v1/chat/completions" \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"model":"auto","messages":[{"role":"user","content":"Reply with OK."}]}'

curl -fsSN "$BASE/v1/chat/completions" \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"model":"unknown-model-123","stream":true,"stream_options":{"include_usage":true},"messages":[{"role":"user","content":"Give one short tip for a support agent."}]}'
```

*(Note: optional landing-page demo password hint is disabled by default; set `SHOW_DEMO_PASSWORD_HINT=true` only on intentionally public non-production sandboxes — never commit real passwords to git.)*

---

## Animated Admin Console

- **9 pages:** Overview, Gateway Playground, Analytics, Teams & API Keys, Routing & Providers, Prompt Registry, Evaluations, Traces, Refund Agent.
- **Tempo mascot kit:** 17 transparent animated WebP actions (`apps/admin/public/tomato-motion/`, 80–120 frames, ~4 s loops) autoplaying continuously without hover/click or manual toggles. `LoginTomato` waves and covers its eyes while the password field is focused; `prefers-reduced-motion` switches to still companions automatically.
- **Evidence:** [`artifacts/ui/verify.json`](artifacts/ui/verify.json), [`artifacts/ui/motion/walkthrough.mp4`](artifacts/ui/motion/walkthrough.mp4), [`artifacts/ui/motion/states.json`](artifacts/ui/motion/states.json).

---

## Verification Summary

| Check | Source | Result |
| --- | --- | --- |
| Live Vercel evaluator smoke | [`artifacts/deployment/vercel_smoke.json`](artifacts/deployment/vercel_smoke.json) | **14 / 14 PASS**, 0 failed |
| Live Vercel refund agent | [`artifacts/deployment/refund_live.json`](artifacts/deployment/refund_live.json) | **PASS** — `RCPT-TM-1042-9B1AA1`, replay idempotent, phone redacted, **3/3** linked traces (`overhead_ms: 6.371`) |
| Live Gemini adapter & gateway | [`gemini_live.json`](artifacts/live/providers/gemini_live.json), [`gemini_gateway_verification.json`](artifacts/live/gemini_gateway_verification.json) | **10 / 10** adapter + **12 / 12** HTTP gateway PASS |
| Live Gemini pytest suite | `pytest tests/test_live_providers.py -m live -v` | **5 passed, 1 skipped** (`test_live_failover_both_directions` requires 2nd provider) |
| Local + CI non-live tests | Local `pytest -m "not live"` (`95 passed, 5 skipped`) + CI `postgres-redis-integration` (`5 passed`) | **100 combined unique non-live passed, 0 failed** |
| GitHub Actions CI | Run [`51533437882`](https://github.com/sameer727/tomato-ai-platform/actions/runs/51533437882) | **4 / 4 PASS** (`frontend-build`, `backend-tests`, `postgres-redis-integration`, `docker-compose-smoke`) |
| Admin UI browser sweep | `node apps/admin/scripts/verify-ui.mjs` | **54/54** overflow/encoding, **54/54** motion checks, 17/17 animated WebP assets, 0 console errors |
| Encoding audit | `python scripts/fix_encoding.py` | `files repaired: 0 / residual: 0` |

### Live Gemini Evaluation Results (`₹0.00` unpaid free tier)

**A. Completed single-model prompt comparison — `gemini-3.1-flash-lite` (1×2, [`live_gemini_lite_prompt_eval.json`](artifacts/evals/live_gemini_lite_prompt_eval.json), 10 RPM):**

| Prompt | Model | Completed / Planned | Accuracy (completed) | Failures | p50 / p95 ms | Tokens | Billed ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| v1 | `gemini-lite` (`gemini-3.1-flash-lite`) | 20 / 20 (100%) | **20 / 20 (100.0%)** | 0 | 862.0 / 6,582.0 | **612** | ₹0.00 |
| v2 | `gemini-lite` (`gemini-3.1-flash-lite`) | 20 / 20 (100%) | **20 / 20 (100.0%)** | 0 | 920.3 / 10,971.5 | 1,325 | ₹0.00 |

- **Provisional winner:** **Prompt V1** — tied accuracy (`20/20 = 100.0%`), **53.8% fewer tokens** (`612` vs `1,325`), and lower `p50` / `p95` latency. Kept provisional until the paused 2×2 matrix finishes.

**B. Paused resumable 2×2 matrix — `eval_gem_80820d33` ([`live_gemini_eval.json`](artifacts/evals/live_gemini_eval.json), 5 RPM, per-model daily-quota pause):**

| Prompt | Model | Completed / Planned | Accuracy (completed) | Quota-blocked | Unattempted | p50 / p95 ms | Tokens | Billed ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v1 | `gemini-lite` (`gemini-3.1-flash-lite`) | **20 / 20 (100%)** | **20 / 20 (100.0%)** | 0 | 0 | 1,106.0 / 4,843.4 | **645** | ₹0.00 |
| v2 | `gemini-lite` (`gemini-3.1-flash-lite`) | **20 / 20 (100%)** | **20 / 20 (100.0%)** | 0 | 0 | 1,155.7 / 6,756.2 | 1,325 | ₹0.00 |
| v1 | `gemini-flash` (`gemini-3-flash-preview`) | 6 / 20 (30%) | 6 / 6 (100.0%) | 1 (`c03`) | 13 | 1,179.2 / 1,781.7 | 186 | ₹0.00 |
| v2 | `gemini-flash` (`gemini-3-flash-preview`) | 2 / 20 (10%) | 2 / 2 (100.0%) | 0 | 18 | 1,512.1 / 1,815.0 | 141 | ₹0.00 |

- Exact accounting (`accounting_balanced: true`): **48 completed** (`48/48 = 100.0%`, `0` incorrect) + **1 quota-blocked** (`v1/gemini-flash/c03`, resets `08:00 UTC` / `13:30 IST`) + **31 unattempted** = **80 planned** (**32 remaining resumable**).
- Resume after `08:00 UTC`: `python scripts/run_paced_gemini_eval.py --resume eval_gem_80820d33 --rpm 5 --concurrency 1 --max-retries 4 --retry-base 5.0`
- Historical unthrottled run preserved: [`live_gemini_eval_v1_unthrottled.json`](artifacts/evals/live_gemini_eval_v1_unthrottled.json) (`18/80` completed, `62` HTTP 429).

### Simulator 2×2 Evaluation ([`latest_simulator_eval.json`](artifacts/evals/latest_simulator_eval.json))

| Prompt | Model | Correct / N | Accuracy | Failures | p50 / p95 ms | Total ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| v1 | `sim-openai` | 16 / 20 | 80.0% | 0 | 20.1 / 26.2 | ₹0.1972 |
| v2 | `sim-openai` | 17 / 20 | 85.0% | 0 | 20.0 / 23.5 | ₹0.3484 |
| v1 | `sim-anthropic` | 15 / 20 | 75.0% | 0 | 20.9 / 44.7 | ₹0.2465 |
| v2 | `sim-anthropic` | 17 / 20 | 85.0% | 0 | 19.8 / 25.8 | ₹0.4355 |

### Load Benchmark — 50 Concurrent Streams (Simulator)

**SQLite WAL (Windows, 4 uvicorn workers, `sim_delay_ms=80`, 5 repetitions in [`artifacts/load/final_5runs/`](artifacts/load/final_5runs/)):**

| Run | Completed | Errors | Throughput | First-content p50 / p95 / p99 | Full-stream p50 / p95 / p99 | Traces | Verdict (<50 ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 492 / 500 | 8 (`ReadTimeout`) | 10.86 req/s | 23.02 / 102.99 / 158.26 ms | 20.97 / 71.19 / 113.33 ms | 496/500 | MISS |
| 2 | 500 / 500 | 0 | 34.86 req/s | 20.68 / **48.66** / 77.69 ms | 19.34 / **43.70** / 75.23 ms | 500/500 | **PASS** |
| 3 | 500 / 500 | 0 | 34.16 req/s | 22.92 / 59.99 / 83.64 ms | 21.23 / 55.65 / 79.43 ms | 500/500 | MISS |
| 4 | 500 / 500 | 0 | 34.57 req/s | 22.69 / 64.03 / 87.71 ms | 20.95 / **45.84** / 75.87 ms | 500/500 | MISS |
| 5 | 500 / 500 | 0 | 62.98 req/s | 11.03 / **47.58** / 76.19 ms | 10.32 / **46.29** / 75.50 ms | 500/500 | **PASS** |

- **Trace reconciliation ([`trace_reconciliation.json`](artifacts/evidence/trace_reconciliation.json)):** 2,496 / 2,496 requests with `X-Request-Id` persisted (**0 server drops**).
- **CI PostgreSQL + Redis (4-vCPU `ubuntu-latest`, 4 workers, `sim_delay_ms=80`, 500/500 completed, 0 errors, 500/500 Redis Streams→Postgres traces in every run):**
  - Baseline `4f32d9c`: `149.99 req/s`, TTFT p95 `717.72 ms`, server p95 `168.28 ms` (`MISS`).
  - Attempt 1 `c4d5e36` (pool=12, 8 shared threads — regression preserved): `109.15–135.35 req/s`, server p95 `271.83–308.04 ms` (`MISS`).
  - Attempt 2 `207410b` (pool=6, read=4/write=1 executors, 1-RTT Redis Lua): **`177.63–192.29 req/s` (+28% peak)**, TTFT p95 **`218.62–425.83 ms`**, server p95 **`127.94–340.6 ms`** (`MISS` `<50 ms` due to single-team hot-row `budget_periods` lock contention). Full breakdown in [`docs/PERFORMANCE.md`](docs/PERFORMANCE.md).

### Signature Refund Demo

- **Live Gemini (Vercel):** [`artifacts/deployment/refund_live.json`](artifacts/deployment/refund_live.json) — `TM-1042` confirmed (`RCPT-TM-1042-9B1AA1`), replay idempotent, `TM-1044` already refunded, `TM-9999` invalid, phone redacted, **3/3** linked traces (`overhead_ms: 6.371`).
- **Dual-provider simulator failover:** [`artifacts/live/simulator_refund_demo.json`](artifacts/live/simulator_refund_demo.json) — `X-Tomato-Chaos: fail-provider=openai` failed over to **Anthropic** (`fallback: true`, `RCPT-TM-1042-904223`).

---

## Test Logins & Demo Accounts

| Surface | Credentials / Access | Notes |
| --- | --- | --- |
| **Live Admin Console (Vercel)** | Open [tomato-ai-platform-59ya.vercel.app](https://tomato-ai-platform-59ya.vercel.app) — the demo password is displayed directly on the login card below `Environment: Live providers` | Driven by `SHOW_DEMO_PASSWORD_HINT=true` via `/api/admin/meta` (zero passwords committed to git). Disable and rotate after grading. |
| **Local Simulator Admin Console** | `ADMIN_BOOTSTRAP_PASSWORD` in `.env` (dev bootstrap default: `tomato-admin-local`) | Rejected automatically when `APP_ENV=production`. |
| **Gateway API Keys (Evaluator)** | `POST /api/eval/team` returns `{"api_key":"<new-key>"}` (when `TOMATO_EVAL_HOOKS=true`) | Isolated per-call team key, returned once with `Cache-Control: no-store`. |
| **Refund Agent Customers & Orders** | `demo-A` (`TM-1042` eligible cancelled paid ₹349, `TM-1043` delivered ₹499, `TM-1044` already refunded ₹199, `TM-1046` unpaid ₹249) · `demo-B` (`TM-1045` cross-customer ₹799) | Synthetic mock data only. Tools: `get_order`, `check_refund_eligibility`, `create_support_ticket`; mutation requires `POST /api/agent/sessions/{id}/confirm`. |

---

## Feature Status (M1–M8, G1–G3, Bonus)

| ID | Feature | Status | Notes |
| --- | --- | --- | --- |
| **M1** | OpenAI-compatible gateway, streaming, tools, 2 independent providers | **PARTIAL** (`PASS — LIVE`, 1 provider) | Live verified on `gemini` (2 distinct models); 2nd independent provider pending |
| **M2** | Routing policies (`cheapest`/`fastest`/`best_quality`), retries, breaker, chaos | **PASS — SIMULATOR** | Full dual-direction chaos & breaker lifecycle tested; live single-provider chaos returns honest `503` |
| **M3** | Per-key RPM, per-team token/INR budgets, atomic concurrency safety | **PASS — INTEGRATION** | 100-thread Postgres race & multi-replica Redis Lua RPM pass in CI |
| **M4** | Semantic cache (MiniLM + `pgvector`), slot guards, tenant isolation | **PASS — INTEGRATION** | `pgvector` cosine + slot/tenant/TTL isolation tested in CI; Vercel uses `hash-384-fallback` |
| **M5** | PII & Hindi/Devanagari redaction, blocked topics, 1× schema repair | **PASS — SIMULATOR** | Verified in outbound captures & live Vercel refund trace (`redactions: {"PHONE": 1}`) |
| **M6** | Immutable prompt registry, 2×2 evals, promotion/rollback w/o redeploy | **PARTIAL** (`gemini-lite` 40/40, `gemini-flash` 8/40 paused) | Simulator 4×20 PASS; resume `eval_gem_80820d33` after `08:00 UTC` |
| **M7** | Async trace pipeline (Redis Streams), dashboard metrics, recovery | **PASS — INTEGRATION** | `XADD→XREADGROUP→Postgres→XACK` in CI; `0` server drops across 2,496 benchmark traces |
| **M8** | Refund agent through gateway only, confirmation, idempotency | **PASS — LIVE (1 provider)** | 5/5 local live + 3/3 Vercel live scenarios PASS (`RCPT-TM-1042-9B1AA1`, `3/3` linked traces) |
| **G1** | Responsive 9-page admin UI + animated Tempo felt mascot | **PASS — INTEGRATION** | 54/54 overflow, 54/54 motion, 17 animated WebP assets, 0 console errors |
| **G2** | 50 concurrent streams, p95 gateway overhead < 50 ms | **PARTIAL** | Clean SQLite 3/3 PASS; post-fix SQLite 2/5 PASS; CI Postgres+Redis `177–192 req/s`, p95 `127–340 ms` |
| **G3** | Shadow traffic comparison w/ privacy & budget controls | **PARTIAL** (`PASS — SIMULATOR`) | Live candidate comparison awaits 2nd independent provider |
| **B1** | Read-only MCP server (5 parameterized spend/ops tools) | **PASS — INTEGRATION** | `get_top_spending_teams`, `get_provider_error_rates`, `get_lowest_remaining_budgets`, `get_cache_hit_rate`, `get_model_latency_stats` |
| **B2** | Sticky A/B routing & admin metrics | **PASS — SIMULATOR** | Deterministic SHA-256 session bucketing |
| **B3** | Hindi & Devanagari PII redaction | **PASS — SIMULATOR** | Devanagari phone & Aadhaar redacted; order IDs preserved |

Full details and evidence links in [`docs/REQUIREMENT_MATRIX.md`](docs/REQUIREMENT_MATRIX.md).

---

## Remaining External Blockers

1. **Second independent live provider:** Gemini-only mode is live (`2` distinct models), so `independent_provider_redundancy=false` and `assignment_provider_requirement_met=false` until a second independent provider key is added (`config/models.json` or `config/models.free_tier.json`).
2. **Paused 2×2 live Gemini eval quota:** `48/80` completed (`32` remaining on `gemini-3-flash-preview`, capped at `5 RPM / 20 RPD`; resumes cleanly after `08:00 UTC`).
3. **Commit date spread:** `37` commits span **3 calendar days** (`2026-12-22` to `2026-12-24`), not 5 separate days (history is preserved faithfully without rewriting timestamps).
4. **Persistent storage on Vercel:** Currently uses ephemeral `/tmp/tomato.db` + memory RPM; attach the team's Neon Free Postgres integration in Vercel Dashboard so `api/index.py` auto-switches to persistent PostgreSQL (or deploy full 11-service `compose.yaml` + `compose.prod.yaml` on a VM).
5. **Assignment unlock timestamp:** Compare manually against repo `createdAt` (`2026-12-23T17:46:05Z`).
6. **G3 live shadow traffic:** Simulator comparison complete; live comparison awaits a second independent provider.

---

## AI Usage Log

This repository was developed with **Antigravity** (AI coding assistant) under developer direction and review:

- **Scaffolding & implementation:** Service layout (`services/gateway`, `services/control`, `services/refund_agent`, `services/trace_worker`, `services/eval_worker`, `services/mcp_server`), PostgreSQL/`pgvector` migrations, quota-aware eval pacing, Vercel Services config (`api/index.py`, `vercel.json`), Docker Compose production overrides, and documentation.
- **Debugging & optimization:** Diagnosed and fixed PostgreSQL `psycopg_pool` restart recovery (`AdminShutdown` retry loop), executor contention (`read=4` / `write=1`), 1-RTT Redis Lua RPM, per-model Gemini daily-quota pausing, `compose.prod.yaml` `ports: !override`, and `oracle-cloud-init.sh` venv/ownership handling.
- **Independent verification (all claims backed by executed tool output):** GitHub Actions CI (`frontend-build`, `backend-tests`, `postgres-redis-integration`, `docker-compose-smoke`), local `pytest` suites, live Gemini HTTP/adapter/refund checks, external Vercel smoke checks (`14/14`), Playwright responsive & motion sweeps (`54/54` each), and secret-pattern scans across HEAD and git history.
- **Human actions & disclosures:** Gemini API key supply/rotation, Vercel project/account ownership, Tempo Motion Kit assets, and final submission review. Skipped tests and single-provider limitations are kept explicitly separated from verified passes.

---

## Documentation Map

- [Architecture](ARCHITECTURE.md) · [Final submission](docs/FINAL_SUBMISSION.md) · [Requirement matrix](docs/REQUIREMENT_MATRIX.md) · [Final audit](docs/FINAL_AUDIT.md) · [Assignment brief](docs/assignment.md) · [Acceptance matrix](docs/acceptance.md)
- [Deployment guide](docs/DEPLOYMENT_GUIDE.md) · [Evaluation report](docs/EVALUATION_REPORT.md) · [Performance report](docs/PERFORMANCE.md) · [Observability](docs/OBSERVABILITY.md)
- [Circuit breaker & routing](docs/CIRCUIT_BREAKER.md) · [Semantic cache safety](docs/CACHE_SAFETY.md) · [Privacy & guardrails](docs/PRIVACY.md) · [Security](docs/SECURITY.md) · [Shadow report](docs/SHADOW_REPORT.md)
- [Demo script](docs/DEMO_SCRIPT.md) · [Interview preparation](docs/INTERVIEW_PREPARATION.md) · [Architecture decisions](docs/decisions.md) · [Operations runbook](docs/operations.md)
