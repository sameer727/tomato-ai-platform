# Tomato AI Platform

Internal OpenAI-compatible LLM gateway built for **40 product teams**, featuring dual-provider failover (**OpenAI** & **Anthropic**), atomic INR/token budgeting, semantic caching with slot safety guards, PII & Hindi/Devanagari redaction, JSON schema validation with single-shot repair, immutable prompt registry, 2×2 evaluations, async observability, a responsive 9-page React admin console with continuously animated 3D WebP tomato mascots, and a server-authorized refund agent.

> **Evaluation transparency**: Every automated test, smoke check, 2×2 evaluation and load benchmark below was executed against the **deterministic local provider simulator** (`PROVIDER_MODE=simulator`) because `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` are not configured in this environment. Docker is not installed on this machine, so Compose/PostgreSQL/Redis configuration is implemented and statically checked but **not runtime-verified here**. No live provider, live deployment, or Postgres runtime claim is made.

## Architecture

```mermaid
flowchart TD
    C["Team client / OpenAI SDK"] --> E["Public edge (Caddy -> :8080, or single-origin edge app)"]
    U["Admin UI (React + TS)"] --> E
    E --> G["Gateway (/v1/*)"]
    E --> A["Control API (/api/admin/*, /api/eval/*)"]
    E --> R["Refund agent (/api/agent/*)"]
    R --> G
    G --> P1["OpenAI adapter / simulator"]
    G --> P2["Anthropic adapter / simulator"]
    G --> D[("SQLite WAL (local) / PostgreSQL + pgvector (Compose)")]
    G --> L[("In-process atomic RPM / Redis Lua RPM + breaker")]
    G -.-> B["Bounded non-blocking trace queue"]
    B --> S["Redis Streams (Compose) or SQL batch writer (local)"]
    S --> W["Trace worker"]
    W --> D
    A --> D
    A --> J["Eval worker"]
```

## Quick Start (zero-Docker local)

```powershell
# 1. Install Python dependencies
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Bootstrap local .env (generates random secrets; enables evaluator hooks)
.\.venv\Scripts\python.exe scripts\bootstrap.py --mode simulator --enable-eval-hooks

# 3. Build the 9-page admin console
cd apps/admin && npm install && npm run build && cd ..\..

# 4. Start simulator + single-origin edge app (UI + gateway + control + agent)
.\.venv\Scripts\python.exe -m uvicorn services.simulator.app:app --host 127.0.0.1 --port 8005
.\.venv\Scripts\python.exe -m uvicorn services.edge.app:app --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080` (local demo admin password: `tomato-admin-local`, override with `ADMIN_BOOTSTRAP_PASSWORD`).

## Docker Compose (PostgreSQL + pgvector + Redis + Caddy + workers)

`compose.yaml` defines **postgres (pgvector/pgvector:pg16)**, **redis**, **simulator**, **gateway**, **control**, **refund_agent**, **trace_worker**, **eval_worker**, **admin**, **edge (Caddy)** and **ops**. Only the gateway service receives provider credentials. The Dockerfile is multi-stage (Node builds the admin console, Python installs `requirements.txt` + `requirements-prod.txt` with psycopg/redis/fastembed).

```bash
python scripts/bootstrap.py --mode simulator --enable-eval-hooks
docker compose up --build -d
docker compose run --rm ops migrate
docker compose run --rm ops seed
docker compose run --rm ops check-ready
python scripts/evaluator_smoke.py http://localhost:8080
```

Local verification commands (work without Docker):

```bash
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe scripts/fix_encoding.py
.venv/Scripts/python.exe scripts/evaluator_smoke.py http://127.0.0.1:8080
.venv/Scripts/python.exe scripts/e2e_verify.py
cd apps/admin && node scripts/verify-ui.mjs
```

> **Docker status**: `docker` and `docker compose` are not available in this environment, so the Compose stack, psycopg PostgreSQL adapter, pgvector query path and Redis Streams worker were **not** run here. They are implemented and covered by static unit checks (`tests/test_infrastructure.py`). The SQLite + memory mode is the fully exercised local path.

## Public Evaluator Contract

When `TOMATO_EVAL_HOOKS=true`:
- `POST /api/eval/team` — accepts empty body, `{}`, or subset of `rpm`, `budget_inr`, `blocked_topics` → HTTP 200 `{"api_key":"..."}` with `Cache-Control: no-store`.
- `GET /api/eval/providers` → `{"providers":["openai","anthropic"]}` from configured adapters.
- `POST /v1/chat/completions` — Bearer key auth, OpenAI JSON & SSE streaming, tool-call round trips, diagnostic headers `X-Request-Id`, `X-Tomato-Provider`, `X-Tomato-Cache`, `X-Tomato-Fallback`.
- `X-Tomato-Chaos: fail-provider=<name>` — request-local injected failure with zero upstream I/O, zero cost, zero breaker penalty, cache bypass and never forwarded upstream.

When `TOMATO_EVAL_HOOKS=false`, both hook routes return 404 and the chaos header is ignored. Unknown/`"auto"` models route through the team policy and never reach upstream as a raw string.

## Admin Console & Animated 3D Tomato Mascots

- 9 pages: Overview, Playground, Analytics, Teams & API Keys, Routing & Providers, Prompt Registry, Evaluations, Traces, Refund Agent.
- Every visible mascot uses the supplied transparent animated 3D WebP kit under `apps/admin/public/tomato-motion/` (17 actions, 80–120 frames each, ~4 s loops) through `AnimatedTomato` + scene components. The old static `tomato-hero-3d.png` was removed; original SVG assets remain only as the last-resort fallback when both animated and still WebPs fail.
- Placement mapping:
  - Sign-in poster: `LoginTomato` (wave/turn/blink loop; swaps to `privacy` hands-over-eyes while the password field is focused).
  - Overview hero: `GatewayTomato` (marching shoes + gold cube toss/catch). Module cards use `cache`, `guardrails`, `evals`, `prompts`, `refund`, `routing`, `teams`, `playground`, plus `budget` on Settled spend and `traces` on Recent activity.
  - Playground: large juggling `PlaygroundTomato` in the empty state; a persistent smaller status mascot switches only between `thinking` (waiting/streaming), `success` (complete) and `error` (failed).
  - Refund agent: large headset `RefundTomato` in the empty state and a smaller instance beside the conversation title once messages arrive; states `ready`, `checking`, `confirming`, `needs_confirmation`, `new_refund`, `already_refunded`, `review`, `error`. A replay/already-refunded result never shows the success jump and free-form assistant text cannot trigger it. Stale confirmations from earlier turns are ignored.
  - Other pages: Analytics and Traces use `traces` (Analytics also `routing`), Teams uses `teams`, Routing uses `routing` + `guardrails`, Prompts uses `prompts`, Evals uses `evals`; Empty placeholders/dialogs use `idle`.
- Motion policy: all figures are `<img>` WebP sprites that auto-play without hover/click; the supplied pause toggle appears once per shell (login + authenticated console), `prefers-reduced-motion: reduce` forces still companions and hides the toggle, offscreen figures and hidden tabs switch to still companions, and failures fall back `animated WebP -> still WebP -> legacy SVG` with bounded requests.
- `apps/admin/scripts/verify-ui.mjs` now runs **54 page/width live frame-motion checks** (screenshots compared over time), **54 overflow/encoding checks**, 6 WebP hero byte/dimension checks, login focus/blur checks, pause/resume, offscreen/hidden tab, reduced-motion context, and both fallback tiers. `apps/admin/scripts/verify-motion-states.mjs` exercises real Playground and Refund transitions, writes 19 screenshots under `artifacts/ui/motion/`, and records the walkthrough video (`artifacts/ui/motion/walkthrough.webm` + `.mp4`).

## Executed Verification Summary (2026-12-23, simulator mode)

| Check | Command | Result |
| --- | --- | --- |
| Python suite (unit, HTTP contract, concurrency, infra) | `.venv/Scripts/python.exe -m pytest -q` | **77 passed, 8 skipped** (live tests skipped: no credentials) |
| Encoding scan | `.venv/Scripts/python.exe scripts/fix_encoding.py` | `files repaired: 0 / residual: 0` |
| Evaluator smoke test | `.venv/Scripts/python.exe scripts/evaluator_smoke.py http://127.0.0.1:8080` | **Passed** (`Public contract smoke checks passed for openai, anthropic`) |
| E2E M4/M5/M6/M8 suite | `.venv/Scripts/python.exe scripts/e2e_verify.py` | **Passed** (`E2E_VERIFICATION_OK`) |
| Admin production build | `cd apps/admin && npm run build` | **Passed** (0 TS errors) |
| Browser sweep | `cd apps/admin && node scripts/verify-ui.mjs` | **54/54** overflow/encoding checks, **54/54** live mascot-motion checks, **6/6** hero WebP checks, login focus/blur OK, pause/reduced-motion/offscreen/hidden OK, still + legacy fallback OK, 0 console errors, 0 server failures |
| Motion states + video | `cd apps/admin && node scripts/verify-motion-states.mjs` | **Passed** — Playground empty/waiting/streaming/complete/error, Refund confirmation/already-refunded/greeting/review/error; 19 screenshots + `artifacts/ui/motion/walkthrough.{webm,mp4}` |
| Live provider suite | `pytest tests/test_live_providers.py -m live` | **Skipped / blocked** — `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` missing |

### 2×2 Evaluation Results (simulator, `ds_support_triage_v1`, 20 cases/cell)

Exported to [latest_simulator_eval.json](artifacts/evals/latest_simulator_eval.json):

| Prompt | Model | Correct / N | Accuracy | Failures | p50 / p95 ms | Total ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| v1 | `sim-openai` | 16 / 20 | 80.0% | 0 | 19.4 / 22.1 | ₹0.1972 |
| v2 | `sim-openai` | 17 / 20 | 85.0% | 0 | 18.5 / 22.8 | ₹0.3484 |
| v1 | `sim-anthropic` | 15 / 20 | 75.0% | 0 | 18.9 / 37.0 | ₹0.2465 |
| v2 | `sim-anthropic` | 17 / 20 | 85.0% | 0 | 19.3 / 23.3 | ₹0.4355 |

### Load Test Results — G2 (50 concurrent streams, simulator, 500 measured streams/run)

Four edge workers (`uvicorn --workers 4`), Windows 11, 12 logical CPUs, Python 3.13.14, simulator delay 80 ms + 2 ms/chunk, 20-stream warm-up wave before measurement. Raw sample files: `artifacts/load/run{1,2,3}_simulator_samples.json`; summaries: `run{1,2,3}_simulator.json`.

| Run | Upstream | Peak concurrent | Completed / attempted | First-content overhead p50 / p95 | Full-stream overhead p50 / p95 | Client TTFT p95 | Errors | Verdict |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | Simulator | 50 | 500 / 500 | 33.77 / 84.25 ms | 31.13 / 82.89 ms | 750.15 ms | 0 | **MISS** (>50 ms target) |
| 2 | Simulator | 50 | 500 / 500 | 36.51 / 75.98 ms | 33.58 / 73.97 ms | 603.64 ms | 0 | **MISS** |
| 3 | Simulator | 50 | 500 / 500 | 36.38 / 87.18 ms | 33.51 / 84.02 ms | 646.77 ms | 0 | **MISS** |
| Live | Real APIs | — | — | — | — | — | — | Pending API keys and Docker/Postgres |

**Measured bottleneck**: the local SQLite single-writer budget/ledger path plus 50-way single-event-loop local CPU work. p50 is under 50 ms (33–37 ms) and 500/500 streams complete with zero errors, but p95 is 76–87 ms. The p95 tail is caused by serialized SQLite write transactions (`BEGIN IMMEDIATE` reservations/settlements) across workers contending for the same database file; the Compose PostgreSQL + Redis path is the intended remediation but could not be executed here because Docker is unavailable. Earlier single-worker and 6/8-worker runs are retained in `artifacts/load/run_6workers_simulator.json` (p95 ≈ 76 ms; 8-worker SQLite showed cross-process lock spikes).

## Signature Refund Demo Evidence (simulator mode)

Saved in [simulator_refund_demo.json](artifacts/live/simulator_refund_demo.json):
- `chaos_fail_provider: "openai"` on the preferred provider produced failover to **Anthropic** (`fallback: true`), trace `req_e50563c2373d4caa`.
- Anthropic tool loop invoked `get_order("TM-1042")` → `check_refund_eligibility("TM-1042")`, phone number redacted before upstream.
- Confirming once recorded **one** ₹349 refund (`RCPT-TM-1042-B2EC46`); replay returned `idempotent_replay: true` with the same receipt.

## Remaining Blockers / Configuration Needed

1. **Live provider verification** — set `PROVIDER_MODE=live`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` (and review `config/models.json` live IDs/pricing), then run:
   `.venv/Scripts/python.exe -m scripts.ops check-ready --require-live` and `.venv/Scripts/python.exe -m pytest tests/test_live_providers.py -m live`.
2. **Docker stack runtime verification** — install Docker Desktop/Engine, then run `docker compose up --build -d`, migrate/seed/check-ready and repeat smoke/load tests against Postgres + Redis. The PostgreSQL adapter, pgvector query path, Redis rate limiter, Redis Streams publisher/consumer and worker entrypoints are implemented but unverified at runtime.
3. **Public GitHub repository** — local git history exists (2 commits plus uncommitted work); `gh` CLI is installed but no repository has been created/pushed, and the assignment unlock timestamp/repo `created_at` must be confirmed before publishing. Never commit `.env`.
4. **External HTTPS deployment** — compose + Caddyfile ready; requires a host and domain/TLS. Keep `TOMATO_EVAL_HOOKS=true` only for the grading window.
5. **G2 50 ms target** — currently MISS at p95 on SQLite (see table). Needs Postgres + Redis runtime to verify the remediation.

## Documentation Index

- [Assignment brief](docs/assignment.md)
- [Acceptance matrix](docs/acceptance.md)
- [Architecture decisions](docs/decisions.md)
- [Operations runbook](docs/operations.md)
- [Tomato Motion Kit integration notes](START_HERE.md)
