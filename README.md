# Tomato AI Platform

Internal OpenAI-compatible LLM gateway built for **40 product teams**, featuring dual-provider failover (**OpenAI** & **Anthropic** wire adapters), atomic INR/token budgeting, semantic caching with slot safety guards, PII & Hindi/Devanagari redaction, JSON schema validation with single-shot repair, immutable prompt registry, 2×2 evaluations, async observability, a responsive 9-page React admin console with continuously animated Tempo headphone-Tomato WebP mascots, and a server-authorized refund agent.

> **Live public deployment (Vercel Services, single origin):** https://tomato-ai-platform-59ya.vercel.app (`READY`, `dpl_5wnkyuYLZoxanEbjMrNrX2WdSNkK`, public/no SSO wall, `GET /api/eval/providers` → `{"providers":["gemini"]}`, **14/14** external evaluator smoke checks PASS in [`artifacts/deployment/vercel_smoke.json`](artifacts/deployment/vercel_smoke.json), live refund agent **PASS** w/ receipt `RCPT-TM-1042-9B1AA1` & `3/3` linked traces in [`artifacts/deployment/refund_live.json`](artifacts/deployment/refund_live.json)).
> *Deployment transparency:* The Vercel deployment runs `admin` (Vite SPA) + `api` (Python 3.12 FastAPI on Fluid Compute with SSE) on one origin using **ephemeral `/tmp/tomato.db`**, `REDIS_BACKEND=memory`, `EMBEDDING_BACKEND=hash-384-fallback`, and in-process async trace batching (`api/index.py` auto-switches to PostgreSQL whenever `DATABASE_URL`/`POSTGRES_URL` is attached, e.g. Neon Free). The full 11-service persistent stack (`postgres`/`pgvector` + Redis Streams + dedicated `trace_worker`/`eval_worker` + MiniLM ONNX) is in [`compose.yaml`](compose.yaml) / [`compose.prod.yaml`](compose.prod.yaml).
> **Public repository**: https://github.com/sameer727/tomato-ai-platform (`PUBLIC`, created `2026-12-23T17:46:05Z`) · **CI**: GitHub Actions run [`51531450918`](https://github.com/sameer727/tomato-ai-platform/actions/runs/51531450918) passed all 4 jobs (`frontend-build`, `backend-tests`, `postgres-redis-integration` incl. 3×500 benchmarks, `docker-compose-smoke` incl. Gemini-only prod config & `ports={80,443}`).
> **Evidence transparency**:
> - **Live Gemini-only verification (real API, `$0` unpaid free tier, `ALLOW_SINGLE_PROVIDER_LIVE=true`, `config/models.gemini_only.json`)**: **10/10** strict adapter checks passed across two distinct live models (`gemini-3.1-flash-lite` & `gemini-3-flash-preview`), **12/12** live HTTP gateway checks passed, **5/5** live single-provider `pytest` checks passed (`test_live_failover_both_directions` skipped), and **5/5** live refund-resolution agent scenarios passed (`RCPT-TM-1042-4A5240`, PII redacted, replay idempotent). **Paused resumable 2×2 matrix (`eval_gem_80820d33`)**: **`48/80` completed (`60.0%`, `48/48 = 100.0%` accuracy on completed, `0` incorrect, `0` transport failures)** — `gemini-lite` finished **`40/40`** (`v1`: `20/20`, `645` tokens; `v2`: `20/20`, `1,325` tokens) while `gemini-flash` paused on Google's `20 RPD` cap (`8/40` completed, `1` quota-blocked `v1/c03` + `31` unattempted = `32` resumable after `08:00 UTC`). Truthful readiness flags: `live_operational=true`, `configured_provider_count=1`, `available_model_count=2`, `independent_provider_redundancy=false`, `assignment_provider_requirement_met=false`.
> - **Simulator verification**: All 50-stream load benchmarks, dual-provider chaos failover, and full unthrottled 4×20 eval comparisons ran against the deterministic simulator (`PROVIDER_MODE=simulator`) and are kept strictly separate from live evidence. No fabricated second provider is claimed.

## Architecture

```mermaid
flowchart TD
    C["Team client / OpenAI SDK"] --> E["Public edge (Caddy :8080, or single-origin edge app)"]
    U["Admin UI (React + TS, animated mascots)"] --> E
    E --> G["Gateway /v1/*"]
    E --> A["Control API /api/admin/* /api/eval/*"]
    E --> R["Refund agent /api/agent/*"]
    R --> G
    G --> P1["OpenAI adapter (api.openai.com)"]
    G --> P2["Anthropic adapter (api.anthropic.com)"]
    P1 --> SIM["Simulator in simulator mode"]
    P2 --> SIM
    G --> D[("SQLite WAL (local) / PostgreSQL + pgvector (Compose)")]
    G --> L[("In-process RPM / Redis Lua RPM + breaker")]
    G -.-> B["Non-blocking bounded trace queue"]
    B --> S["SQL batch writer (local) / Redis Streams (Compose)"]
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
| `services/gateway/` | OpenAI-compatible API, adapters, routing/breaker, budgets, cache, guardrails, telemetry |
| `services/control/` | Eval hooks, admin teams/keys/routes, prompt registry, evals API, metrics, traces |
| `services/refund_agent/` | Tool-loop refund service with mock orders, server-side confirmation/idempotency |
| `services/trace_worker/` | Redis Streams consumer with XREADGROUP/XACK/XAUTOCLAIM/DLQ |
| `services/eval_worker/` | Durable eval worker with job leases |
| `services/simulator/` | Deterministic provider simulator (OpenAI & Anthropic wire formats) |
| `packages/contracts/` | Settings, typed models, errors, security helpers |
| `packages/storage/` | SQLite + PostgreSQL repository layer and pgvector store |
| `apps/admin/` | 9-page React/TS/Vite admin console, animated WebP mascot kit, browser tests |
| `db/migrations/`, `db/seed/` | pgvector schema and idempotent 40-team/dataset/order seed |
| `infra/`, `scripts/`, `compose.yaml` | Caddy edge, ops CLI, bootstrap, smoke/e2e/load drivers |

## Installation — zero-Docker local (fully exercised here)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\bootstrap.py --mode simulator --enable-eval-hooks

cd apps/admin
npm install
npm run build
cd ..\..

# terminal 1 — simulator
.\.venv\Scripts\python.exe -m uvicorn services.simulator.app:app --host 127.0.0.1 --port 8005
# terminal 2 — single-origin edge (UI + API + agent)
.\.venv\Scripts\python.exe -m uvicorn services.edge.app:app --host 127.0.0.1 --port 8080
```
Open `http://127.0.0.1:8080` (local demo admin password is in `.env` as `ADMIN_BOOTSTRAP_PASSWORD`; local bootstrap default `tomato-admin-local`). `.env` is git-ignored and never committed.

### Docker Compose (PostgreSQL + pgvector + Redis + Caddy + workers)

`compose.yaml` defines 11 services: `postgres`, `redis`, `simulator`, `gateway`, `control`, `refund_agent`, `trace_worker`, `eval_worker`, `admin`, `edge`, `ops`. The multi-stage `Dockerfile` builds the admin console in Node 22 and installs `requirements.txt` + `requirements-prod.txt` in Python 3.12. Only the gateway/ops services receive provider env vars.

```bash
python scripts/bootstrap.py --mode simulator --enable-eval-hooks
docker compose up --build -d
docker compose run --rm ops python -m scripts.ops migrate
docker compose run --rm ops python -m scripts.ops seed
docker compose run --rm ops python -m scripts.ops check-ready
python scripts/evaluator_smoke.py http://localhost:8080
```

**Status:** Docker Engine is not installed on the local Windows workstation, so full 11-service Compose startup (`docker compose config/build/up`, `ops migrate/seed/check-ready`, `evaluator_smoke.py`, and restart recovery) and real `pgvector/pgvector:pg16` + `redis:7-alpine` integration tests execute in **GitHub Actions CI** (`.github/workflows/ci.yml`). All 4 CI jobs passed in run [`51411086425`](https://github.com/sameer727/tomato-ai-platform/actions/runs/51411086425), including restart recovery after PostgreSQL was restarted (automatic PostgreSQL reconnect fix in `23a5b4b`).

## Configuration (`.env.example`)

Key settings: `PROVIDER_MODE=simulator|live`, `TOMATO_EVAL_HOOKS`, `STORAGE_BACKEND=sqlite|postgres`, `DATABASE_URL`, `REDIS_BACKEND=memory|redis`, `REDIS_URL`, `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL`, `PROVIDER_ACCOUNT_LABEL`, `MODEL_CATALOG_PATH`, `USD_INR`, `KEY_HASH_PEPPER`, `ADMIN_SESSION_SECRET`, `ADMIN_BOOTSTRAP_PASSWORD`, `AGENT_GATEWAY_KEY`, `EVAL_GATEWAY_KEY`, `DEFAULT_RPM`, `DEFAULT_TOKEN_BUDGET`, `DEFAULT_BUDGET_INR`, `EVAL_GLOBAL_BUDGET_INR`, `CACHE_SIMILARITY_THRESHOLD`, `CACHE_TTL_SECONDS`, `REQUEST_DEADLINE_MS`, `FIRST_EVENT_TIMEOUT_MS`, `STREAM_IDLE_TIMEOUT_MS`, `BREAKER_*`, `TRACE_BUFFER_SIZE`, `TRACE_BATCH_SIZE`, `TRACE_FLUSH_INTERVAL_MS`, `SHADOW_*`.

**Provider compliance**: `config/models.json` contains two **distinct official-provider live entries** (OpenAI `gpt-6-luna` and Anthropic `claude-haiku-5-5`) verified against current vendor model/pricing pages on 2026-12-23, with official source URLs/pricing notes and `reasoning_effort=none` for Chat Completions tool compatibility on GPT-6 Luna. FreePi is preserved only as an optional profile in `config/models.freepi.json` and is documented as a shared upstream account, not independent redundancy. `/health/ready` reports disclosure flags (same host/key => `independent_provider_redundancy=false`).

## Public Evaluator Contract

When `TOMATO_EVAL_HOOKS=true`:
- `POST /api/eval/team` — no body, `{}` or `{rpm, budget_inr, blocked_topics}` → `200 {"api_key":"<new-key>"}` with `Cache-Control: no-store`; invalid types → 400.
- `GET /api/eval/providers` → `{"providers":["openai","anthropic"]}` from configured adapters.
- `POST /v1/chat/completions` — Bearer key auth; OpenAI JSON or SSE (`stream: true`, `stream_options.include_usage`), tool calls, response_format schema repair; unknown/`"auto"` models route via team policy and never reach upstream as raw strings.
- `X-Tomato-Chaos: fail-provider=<name>` — request-local injected failure with zero upstream I/O, zero cost, zero breaker penalty, cache bypass, never forwarded upstream.

When `TOMATO_EVAL_HOOKS=false`, both hooks return 404 and the chaos header is ignored. Successful chat responses include `X-Request-Id`, `X-Tomato-Provider`, `X-Tomato-Cache` (`hit`/`miss`/`bypass`), `X-Tomato-Fallback` (`true`/`false`).

### API examples

```bash
curl -fsS http://127.0.0.1:8080/api/eval/providers

KEY=$(curl -fsS -X POST http://127.0.0.1:8080/api/eval/team \
  -H 'Content-Type: application/json' -d '{"rpm":30,"budget_inr":25.5,"blocked_topics":["gambling"]}')

curl -fsS http://127.0.0.1:8080/v1/chat/completions \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -d '{"model":"auto","messages":[{"role":"user","content":"Reply with OK."}]}'

curl -fsSN http://127.0.0.1:8080/v1/chat/completions \
  -H "Authorization: Bearer $KEY" -H 'Content-Type: application/json' \
  -H 'X-Tomato-Chaos: fail-provider=openai' \
  -d '{"model":"unknown-model-123","stream":true,"stream_options":{"include_usage":true},"messages":[{"role":"user","content":"Give one short tip for a support agent."}]}'
```

## Animated Admin Console

- 9 pages: Overview, Playground, Analytics, Teams & API Keys, Routing & Providers, Prompt Registry, Evaluations, Traces, Refund Agent.
- Every visible mascot is a transparent animated Tempo headphone-Tomato WebP (`apps/admin/public/tomato-motion/`, 17 actions, 80–120 frames, ~4 s loops, supplied Tempo Motion Kit verified against its SHA256SUMS) rendered through `AnimatedTomato`/`TomatoScenes`; the old static hero PNG was removed and original SVGs are last-resort fallback only.
- Sign-in: `LoginTomato` (`login` wave, swaps to `privacy` hands-over-eyes while password focused). The approved Tempo headphone-Tomato identity is used across all nine pages; optional promo film: `artifacts/ui/motion/tempo-promo.mp4`. Overview: `GatewayTomato` plus module/card actions (`budget`, `cache`, `guardrails`, `evals`, `prompts`, `refund`, `routing`, `teams`, `playground`, `traces`). Playground states: `empty→playground`, `waiting/streaming→thinking`, `complete→success`, `error→error`. Refund states: `ready/already_refunded→refund`, `checking/confirming→thinking`, `needs_confirmation/review→idle`, `new_refund→success`, `error→error`. Empty states/dialogs use `idle`.
- Motion automatically loops without hover/click or any manual toggle; it starts immediately and resumes on page navigation. `prefers-reduced-motion` forces still companions; offscreen figures and hidden tabs suspend/resume automatically; failure chain is `animated WebP → still WebP → legacy SVG` with bounded requests. Legacy float/hover transforms on artwork parents were removed.
- Evidence: `artifacts/ui/verify.json`, `artifacts/ui/desktop-*.png`, `artifacts/ui/home-{360,390,768,1024,1440,1920}.png`, `artifacts/ui/motion/` (19 screenshots + `walkthrough.mp4`/`.webm`), `artifacts/ui/motion/states.json`.

## Executed Verification Summary (`2026-12-24`)

| Check | Command / Job | Result |
| --- | --- | --- |
| Local + CI combined Python tests | Local `pytest -m "not live"` (`95 passed, 5 skipped`) + CI `postgres-redis-integration` (`5 passed`) | **100 combined unique non-live passed, 0 failed** (plus **5 passed, 1 skipped** in live Gemini-only run of `tests/test_live_providers.py`) |
| CI `backend-tests` | GitHub Actions run [`51521246348`](https://github.com/sameer727/tomato-ai-platform/actions/runs/51521246348) (Python 3.12) | **94 passed, 15 skipped in 10.51s** |
| CI `docker-compose-smoke` | GitHub Actions run [`51521246348`](https://github.com/sameer727/tomato-ai-platform/actions/runs/51521246348) | **Passed (1m42s)** — `free_tier` + `gemini_only` prod Compose config checks, 11-service build/up/ready/migrate/seed/check-ready, 14-check `evaluator_smoke.py`, `restart gateway postgres` recovery, re-smoke |
| CI `postgres-redis-integration` | GitHub Actions run [`51521246348`](https://github.com/sameer727/tomato-ai-platform/actions/runs/51521246348) (`pgvector/pgvector:pg16` + `redis:7-alpine`) | **5 passed** + **50-stream simulator benchmark** (`500/500`, `0` errors, `149.99 req/s`, `500/500` Redis Streams→Postgres traces, server p50 `39.65 ms` / p95 `168.28 ms`, `MISS` `<50 ms`) |
| CI `frontend-build` | GitHub Actions run [`51521246348`](https://github.com/sameer727/tomato-ai-platform/actions/runs/51521246348) (Node 22) | **Passed (19s)** |
| Encoding audit | `.venv/Scripts/python.exe scripts/fix_encoding.py` | `files repaired: 0 / residual: 0` |
| Evaluator smoke | `.venv/Scripts/python.exe scripts/evaluator_smoke.py http://127.0.0.1:8080` | **Passed** (`Public contract smoke checks passed for openai, anthropic`) |
| E2E M4/M5/M6/M8 | `.venv/Scripts/python.exe scripts/e2e_verify.py` | **Passed** (`E2E_VERIFICATION_OK`) |
| Admin build | `cd apps/admin && npm run build` | **Passed**, 0 TS errors (5.04s) |
| Browser sweep | `cd apps/admin && node scripts/verify-ui.mjs` | **54/54 overflow/encoding**, **54/54 live motion checks**, 6/6 WebP hero checks, 17/17 animated assets, `manualToggleCount: 0`, 0 console errors/server failures |
| Motion states/video | `cd apps/admin && node scripts/verify-motion-states.mjs` | **Passed**; Playground + Refund states, 19 screenshots, walkthrough video |
| Live provider suite | `.venv/Scripts/python.exe -m pytest tests/test_live_providers.py -m live -v` | **Skipped — blocked**: `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` missing |

### Live Gemini Evaluation Results (real API, `₹0.00` unpaid free tier)

**A. Completed single-model prompt comparison — `gemini-3.1-flash-lite` (1×2, [live_gemini_lite_prompt_eval.json](artifacts/evals/live_gemini_lite_prompt_eval.json), 10 RPM, NOT a 2×2 matrix):**

| Prompt | Model | Completed / Planned | Accuracy (completed) | Failures | p50 / p95 ms | Total tokens | Billed ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| v1 | `gemini-lite` (`gemini-3.1-flash-lite`) | 20 / 20 (100%) | **20 / 20 (100.0%)** | 0 | 862.0 / 6,582.0 | **612** | ₹0.00 |
| v2 | `gemini-lite` (`gemini-3.1-flash-lite`) | 20 / 20 (100%) | **20 / 20 (100.0%)** | 0 | 920.3 / 10,971.5 | 1,325 | ₹0.00 |

- **Provisional prompt recommendation**: **Prompt V1** is the current preferred candidate based on the completed 40-case single-model `gemini-3.1-flash-lite` dataset — tied accuracy (**`20/20 = 100.0%`** vs `20/20`), **53.8% fewer tokens** (`612` vs `1,325`), lower `p50` (`862.0 ms` vs `920.3 ms`), and lower `p95` (`6,582.0 ms` vs `10,971.5 ms`). **Keep this provisional** until the paused 2×2 matrix (`eval_gem_80820d33`) completes across both models; do **not** merge the separate 1×2 run into the 2×2 matrix.

**B. Paused resumable 2×2 matrix — `eval_gem_80820d33` ([live_gemini_eval.json](artifacts/evals/live_gemini_eval.json), 5 RPM, per-model daily-quota pause):**

| Prompt | Model | Completed / Planned | Accuracy (completed) | Quota-blocked | Unattempted | p50 / p95 ms | Tokens | Billed ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| v1 | `gemini-lite` (`gemini-3.1-flash-lite`) | **20 / 20 (100%)** | **20 / 20 (100.0%)** | 0 | 0 | 1,106.0 / 4,843.4 | **645** | ₹0.00 |
| v2 | `gemini-lite` (`gemini-3.1-flash-lite`) | **20 / 20 (100%)** | **20 / 20 (100.0%)** | 0 | 0 | 1,155.7 / 6,756.2 | 1,325 | ₹0.00 |
| v1 | `gemini-flash` (`gemini-3-flash-preview`) | 6 / 20 (30%) | 6 / 6 (100.0%) | 1 (`c03`) | 13 | 1,179.2 / 1,781.7 | 186 | ₹0.00 |
| v2 | `gemini-flash` (`gemini-3-flash-preview`) | 2 / 20 (10%) | 2 / 2 (100.0%) | 0 | 18 | 1,512.1 / 1,815.0 | 141 | ₹0.00 |

- Exact 80-case reconciliation (`accounting_balanced: true`): **`48` completed (`60.0%` completion, `48/48 = 100.0%` accuracy on completed, `0` incorrect)** + **`1` quota-blocked** (`v1 / gemini-flash / c03`, `free_tier_requests`, `retry_after=6342s` until `08:00 UTC` / midnight PT) + **`0` non-quota rate-limit failures** + **`0` transport failures** + **`31` unattempted** = **`80` planned** (`32` remaining resumable cases on `gemini-flash`, excluded from completed-response accuracy).
- Prior unthrottled run preserved as historical evidence: [live_gemini_eval_v1_unthrottled.json](artifacts/evals/live_gemini_eval_v1_unthrottled.json) (`18/80` completed, `18/18 = 100%`, `62` HTTP 429 failures).
- Resume command after `08:00 UTC`: `python scripts/run_paced_gemini_eval.py --resume eval_gem_80820d33 --rpm 5 --concurrency 1 --max-retries 4 --retry-base 5.0` (skips all 48 already-succeeded calls).

### 2×2 Evaluation Results (simulator, `ds_support_triage_v1`, 20 cases/cell)

Exported to [latest_simulator_eval.json](artifacts/evals/latest_simulator_eval.json):

| Prompt | Model | Correct / N | Accuracy | Failures | p50 / p95 ms | Total ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| v1 | `sim-openai` | 16 / 20 | 80.0% | 0 | 20.1 / 26.2 | ₹0.1972 |
| v2 | `sim-openai` | 17 / 20 | 85.0% | 0 | 20.0 / 23.5 | ₹0.3484 |
| v1 | `sim-anthropic` | 15 / 20 | 75.0% | 0 | 20.9 / 44.7 | ₹0.2465 |
| v2 | `sim-anthropic` | 17 / 20 | 85.0% | 0 | 19.8 / 25.8 | ₹0.4355 |

### G2 Load Benchmark — 50 concurrent streams, simulator

Per-stage uncontended admission micro-profile: **0.366 ms** (`auth+route` 0.100 ms, `json+pydantic` 0.013 ms, `blocked_topics` 0.020 ms, `sanitize_messages` 0.019 ms, `reserve_attempt` 0.214 ms). After moving `reserve_attempt()` off the asyncio event loop (`services/gateway/app.py`), 5 independent repetitions (`artifacts/load/final_5runs/`, 50 concurrent × 500 requests, warm-up separated, 4 uvicorn workers, SQLite WAL, `sim_delay_ms=80`, none discarded):

| Run | Completed / attempted | Errors | Throughput | First-content overhead p50 / p95 / p99 | Full-stream overhead p50 / p95 / p99 | Traces | Verdict (<50 ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 492 / 500 | 8 (`ReadTimeout`) | 10.86 req/s | 23.02 / 102.99 / 158.26 ms | 20.97 / 71.19 / 113.33 ms | 496/500 | MISS |
| 2 | 500 / 500 | 0 | 34.86 req/s | 20.68 / **48.66** / 77.69 ms | 19.34 / **43.70** / 75.23 ms | 500/500 | **PASS** |
| 3 | 500 / 500 | 0 | 34.16 req/s | 22.92 / 59.99 / 83.64 ms | 21.23 / 55.65 / 79.43 ms | 500/500 | MISS |
| 4 | 500 / 500 | 0 | 34.57 req/s | 22.69 / 64.03 / 87.71 ms | 20.95 / **45.84** / 75.87 ms | 500/500 | MISS |
| 5 | 500 / 500 | 0 | 62.98 req/s | 11.03 / **47.58** / 76.19 ms | 10.32 / **46.29** / 75.50 ms | 500/500 | **PASS** |

- **Trace reconciliation ([trace_reconciliation.json](artifacts/evidence/trace_reconciliation.json))**: 2,496 / 2,496 requests that received `X-Request-Id` were persisted (**0 server drops**). The 4 missing entries in Run 1 were client-side `ReadTimeout` errors before response headers arrived (`request_id=None`).
- **CI PostgreSQL + Redis 50-stream simulator benchmarks (4-vCPU `ubuntu-latest`, 4 workers, `sim_delay_ms=80`, 500/500 completed, 0 errors, 500/500 Redis Streams→PostgreSQL traces in every run)**:
  - Baseline `4f32d9c` ([ci_postgres_redis.json](artifacts/load/ci_pg_redis_51521246348/ci_postgres_redis.json), single `psycopg`, 2-RTT Redis, `SELECT 1`/read): `149.99 req/s`, client TTFT p95 `717.72 ms`, server p50 `39.65 ms` / p95 `168.28 ms`, full-stream p95 `162.69 ms` (`MISS`).
  - Attempt 1 `c4d5e36` ([artifacts/load/ci_pg_redis_51522760856/](artifacts/load/ci_pg_redis_51522760856/), pool=12, 8 shared threads, checkout ping — regression in server queue wait, preserved): `109.15–135.35 req/s`, client TTFT p95 `393.0–446.74 ms`, server p50 `150.1–226.13 ms` / p95 `271.83–308.04 ms` (`MISS`).
  - Attempt 2 `207410b` ([artifacts/load/ci_pg_redis_51523167874/](artifacts/load/ci_pg_redis_51523167874/), pool=6, separate read=4/write=1 executors, no checkout ping, 1-RTT Redis Lua): **`177.63–192.29 req/s` (+28% peak)**, client TTFT p95 **`218.62–425.83 ms` (up to 3.3× faster)**, server p50 `79.93–96.28 ms` / p95 **`127.94–340.6 ms`** (full-stream p95 `127.11–338.37 ms`; Run 1 `131.52`, Run 2 `340.6`, Run 3 `127.94`, all `MISS` `<50 ms`).
- **Honest verdict**: 2/5 post-fix SQLite runs passed `< 50 ms` (3/5 missed) due to cross-process SQLite `BEGIN IMMEDIATE` WAL lock contention on Windows; the earlier clean-SQLite 3-run baseline (`artifacts/load/baseline_sqlite/`) passed 3/3 (p95 37.54–44.28 ms); the CI Postgres+Redis run achieved 3–4× higher throughput (`149.99 req/s`, 0 errors, 500/500 traces) but missed `<50 ms` p95 (`168.28 ms`). Full profiling notes in [docs/PERFORMANCE.md](docs/PERFORMANCE.md).

### Signature Refund Demo (simulator)

Saved in [simulator_refund_demo.json](artifacts/live/simulator_refund_demo.json): chaos `fail-provider=openai` failed over to **Anthropic** (`fallback: true`), tool loop `get_order("TM-1042")` → `check_refund_eligibility("TM-1042")`, phone redacted, one ₹349 refund `RCPT-TM-1042-904223`, replay returned `idempotent_replay: true` with same receipt.

## Remaining External Blockers

1. **Second independent live provider**: single-provider Gemini-only mode is verified live (`live_operational=true`, 2 distinct models), but `independent_provider_redundancy=false` and `assignment_provider_requirement_met=false` until a second independent provider is added (`config/models.json` or `config/models.free_tier.json`).
2. **Paused 2×2 live Gemini eval quota**: `gemini-3-flash-preview` free tier is capped at **5 RPM / 20 RPD** (resets `08:00 UTC` / midnight PT). Resume `eval_gem_80820d33` cleanly after reset without repeating the 14 completed calls.
3. **External HTTPS deployment**: **not provisioned** — `compose.yaml` + `compose.prod.yaml` (`infra/Caddyfile.prod`) are CI-validated for both `models.free_tier.json` and Gemini-only `models.gemini_only.json` (`ALLOW_SINGLE_PROVIDER_LIVE=true`), awaiting an authorized VM with DNS and TLS.
4. **Assignment unlock timestamp**: not stored in the repository; compare manually against repo `createdAt` (`2026-12-23T17:46:05Z`).
5. **G3 live shadow traffic**: simulator comparison complete; live shadow comparison awaits a second independent provider.

## Documentation & Evidence

- [Deployment & live provider guide](docs/DEPLOYMENT_GUIDE.md) · [Assignment brief](docs/assignment.md) · [Requirement matrix](docs/REQUIREMENT_MATRIX.md) · [Acceptance matrix](docs/acceptance.md)
- [Final audit](docs/FINAL_AUDIT.md) · [Performance report](docs/PERFORMANCE.md) · [Observability & trace reconciliation](docs/OBSERVABILITY.md)
- [Circuit breaker & routing](docs/CIRCUIT_BREAKER.md) · [Semantic cache safety](docs/CACHE_SAFETY.md) · [Privacy & guardrails](docs/PRIVACY.md) · [Security](docs/SECURITY.md) · [Shadow report](docs/SHADOW_REPORT.md)
- [Demo script](docs/DEMO_SCRIPT.md) · [Interview preparation (35 Q&As)](docs/INTERVIEW_PREPARATION.md) · [Architecture decisions](docs/decisions.md) · [Operations runbook](docs/operations.md)
- [Animated walkthrough video](artifacts/ui/motion/walkthrough.mp4) · [UI verification report](artifacts/ui/verify.json)
- [5-run benchmark evidence](artifacts/load/final_5runs/) · [Clean-SQLite baseline](artifacts/load/baseline_sqlite/) · [All feature evidence](artifacts/evidence/)
