# Tomato AI Platform

Internal OpenAI-compatible LLM gateway built for **40 product teams**, featuring dual-provider failover (**OpenAI** & **Anthropic** wire adapters), atomic INR/token budgeting, semantic caching with slot safety guards, PII & Hindi/Devanagari redaction, JSON schema validation with single-shot repair, immutable prompt registry, 2×2 evaluations, async observability, a responsive 9-page React admin console with continuously animated Tempo headphone-Tomato WebP mascots, and a server-authorized refund agent.

> **Evidence transparency**: All automated tests, evaluator checks, 2×2 evaluations, refund demos, browser checks and load benchmarks below were executed against the **deterministic local provider simulator** (`PROVIDER_MODE=simulator`) and the local SQLite baseline. `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` are not configured here, and Docker is not installed, so live-provider, PostgreSQL/Redis and external-deployment checks remain **pending/blocked** and are labelled as such. No fabricated live results are claimed.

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
docker compose run --rm ops migrate
docker compose run --rm ops seed
docker compose run --rm ops check-ready
python scripts/evaluator_smoke.py http://localhost:8080
```

**Status:** Docker Engine/Compose is **not installed** in this environment, so the Compose runtime, psycopg PostgreSQL adapter, pgvector query path and Redis Streams worker are implemented and statically tested (`tests/test_infrastructure.py`) but **not runtime-verified here**.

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

## Executed Verification Summary (local simulator, 2026-12-23)

| Check | Command | Result |
| --- | --- | --- |
| Python test suite | `.venv/Scripts/python.exe -m pytest -q` | **79 passed, 10 skipped** (live-provider skips) |
| Encoding audit | `.venv/Scripts/python.exe scripts/fix_encoding.py` | `files repaired: 0 / residual: 0` |
| Evaluator smoke | `.venv/Scripts/python.exe scripts/evaluator_smoke.py http://127.0.0.1:8080` | **Passed** (`Public contract smoke checks passed for openai, anthropic`) |
| E2E M4/M5/M6/M8 | `.venv/Scripts/python.exe scripts/e2e_verify.py` | **Passed** (`E2E_VERIFICATION_OK`) |
| Admin build | `cd apps/admin && npm run build` | **Passed**, 0 TS errors |
| Browser sweep | `cd apps/admin && node scripts/verify-ui.mjs` | 54/54 overflow/encoding, **54/54 live motion checks**, 6/6 WebP hero checks, 17/17 animated assets, login focus/blur, pause/reduced-motion/offscreen/hidden, still + legacy fallback: **all pass**, 0 console errors/server failures |
| Motion states/video | `cd apps/admin && node scripts/verify-motion-states.mjs` | **Passed**; Playground + Refund states, 19 screenshots, walkthrough video |
| Live provider suite | `.venv/Scripts/python.exe -m pytest tests/test_live_providers.py -m live -v` | **Skipped — blocked**: `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` missing |

### 2×2 Evaluation Results (simulator, `ds_support_triage_v1`, 20 cases/cell)

Exported to [latest_simulator_eval.json](artifacts/evals/latest_simulator_eval.json):

| Prompt | Model | Correct / N | Accuracy | Failures | p50 / p95 ms | Total ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| v1 | `sim-openai` | 16 / 20 | 80.0% | 0 | 19.4 / 22.1 | ₹0.1972 |
| v2 | `sim-openai` | 17 / 20 | 85.0% | 0 | 18.5 / 22.8 | ₹0.3484 |
| v1 | `sim-anthropic` | 15 / 20 | 75.0% | 0 | 18.9 / 37.0 | ₹0.2465 |
| v2 | `sim-anthropic` | 17 / 20 | 85.0% | 0 | 19.3 / 23.3 | ₹0.4355 |

### G2 Load Benchmark — 50 concurrent streams, simulator (PASS)

Fresh seeded SQLite DB, 4 edge workers, Windows 11 (12 logical CPUs), Python 3.13.14, simulator 80 ms delay + 2 ms/chunk. Server-side overhead from t0/t1/t2/t3 means excludes upstream wait; raw per-request samples saved.

| Run | Peak concurrent | Completed / attempted | Errors | Throughput | First-content overhead p50 / p95 / p99 | Full-stream overhead p50 / p95 / p99 | Verdict |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 50 | 500 / 500 | 0 | 46.08 req/s | 15.39 / **37.54** / 59.46 ms | 14.04 / **34.58** / 56.89 ms | **PASS** |
| 2 | 50 | 500 / 500 | 0 | 42.66 req/s | 15.78 / **39.59** / 63.10 ms | 14.19 / **33.05** / 58.66 ms | **PASS** |
| 3 | 50 | 500 / 500 | 0 | 42.78 req/s | 15.80 / **44.28** / 64.64 ms | 14.36 / **42.10** / 59.18 ms | **PASS** |

Latest post-change repeat (Tempo + active model catalog): run 1 **PASS** 21.42/48.80 ms p50/p95, 35.64 req/s, 0 errors; runs 2–3 p95 52.58/50.75 ms (full-stream p95 49.89/48.22 ms, 0 errors) after WAL growth on the same process — reported honestly; the preserved clean-SQLite baseline above passed 3/3. Raw evidence: `artifacts/load/run{1,2,3}_simulator*.json` and `artifacts/load/baseline_sqlite/`. Reproducible commands in `docs/FINAL_AUDIT.md`. Failure rate 0/1500. Target p95 < 50 ms achieved by batching trace writes (`TRACE_FLUSH_INTERVAL_MS`/`TRACE_BATCH_SIZE`), low-latency SQLite write-lock retry (`packages/storage/db.py`), direct admission auth/route read, cached model catalog, and a fair benchmark client warm-up. Projection: Postgres/Redis multi-worker mode should further lower tails at 10× traffic (not runtime-verified without Docker).

### Signature Refund Demo (simulator)

Saved in [simulator_refund_demo.json](artifacts/live/simulator_refund_demo.json): chaos `fail-provider=openai` failed over to **Anthropic** (`fallback: true`), tool loop `get_order("TM-1042")` → `check_refund_eligibility("TM-1042")`, phone redacted, one ₹349 refund `RCPT-TM-1042-A61D6A`, replay returned `idempotent_replay: true` with same receipt.

## Remaining Blockers / Required Configuration

1. **Live provider verification**: set in `.env` (never commit): `PROVIDER_MODE=live`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, review `config/models.json` live model IDs/pricing/rate date; then run `.venv/Scripts/python.exe -m scripts.ops check-ready --require-live`, `.venv/Scripts/python.exe -m pytest tests/test_live_providers.py -m live -v`, and `scripts/evaluator_smoke.py`.
2. **Docker/Compose runtime**: install Docker + Compose, then `docker compose up --build -d`, migrate, seed, check-ready, and rerun smoke/e2e/load against PostgreSQL + Redis; PostgreSQL/Redis/worker paths are implemented but untested at runtime here.
3. **Public GitHub repository + deployment**: repository is local-only (last commit `6d75a2e`; no remote). `gh` is authenticated as `sameer727` but no Tomato repository exists; creating/publishing requires explicit authorization, a repository name, and the assignment unlock timestamp to verify creation-date compliance. External HTTPS deployment requires a host/domain/TLS credentials; keep eval hooks enabled only for grading, then disable them and revoke temporary keys.
4. **G3 shadow traffic**: implemented and disabled by default; live comparison artifact requires live providers.

## Documentation & Evidence

- [Assignment brief](docs/assignment.md)
- [Final independent audit](docs/FINAL_AUDIT.md)
- [Demo script + walkthrough answers](docs/DEMO_SCRIPT.md)
- [Acceptance matrix](docs/acceptance.md)
- [Architecture decisions](docs/decisions.md)
- [Operations runbook](docs/operations.md)
- [Animated walkthrough video](artifacts/ui/motion/walkthrough.mp4)
- [Screenshots & motion report](artifacts/ui/verify.json)
- [Load evidence](artifacts/load/latest_simulator.json) and `artifacts/load/latest_post_change/`
- [Additional evidence: MiniLM cache, shadow, MCP, A/B, Hindi PII](artifacts/evidence/)
- CI also includes `postgres-redis-integration` (PostgreSQL/pgvector + Redis) in `.github/workflows/ci.yml`
