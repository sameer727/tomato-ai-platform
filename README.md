# Tomato AI Platform

Internal OpenAI-compatible LLM gateway built for **40 product teams**, featuring dual-provider failover (**OpenAI** & **Anthropic**), atomic INR/token budgeting, semantic caching with slot safety guards, PII & Hindi/Devanagari redaction, JSON schema validation with single-shot repair, immutable prompt registry, 2×2 evaluations, async observability, a responsive React admin console, and a server-authorized refund agent.

> **Evaluation transparency**: All automated checks, smoke tests, 2×2 evals, and load benchmarks below were executed against the **deterministic local provider simulator** (`PROVIDER_MODE=simulator`) because `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` were not present in the build environment. No live provider responses, live deployments, or fabricated metrics are claimed.

## Architecture

```mermaid
flowchart TD
    C["Product Team Client / OpenAI SDK"] --> E["Single-Origin Edge (:8080)"]
    U["Admin Console (React + TS)"] --> E
    E --> G["Gateway (/v1/*)"]
    E --> A["Control API (/api/admin/*, /api/eval/*)"]
    E --> R["Refund Agent (/api/agent/*)"]
    R --> G
    G --> P1["OpenAI / Simulator"]
    G --> P2["Anthropic / Simulator"]
    G --> D[("SQLite WAL (local) / Postgres + pgvector (Docker)")]
    A --> D
    G -.-> B["Bounded Async Trace Queue (put_nowait)"]
    B --> W["Background Batch Writer"]
    W --> D
```

## Quick Start (Zero-Docker Local)

```powershell
# 1. Install dependencies
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 2. Bootstrap local .env (generates random secrets, enables eval hooks)
.\.venv\Scripts\python.exe scripts/bootstrap.py --mode simulator --enable-eval-hooks

# 3. Build Admin Console
cd apps/admin && npm install && npm run build && cd ../..

# 4. Start simulator + single-origin edge server
.\.venv\Scripts\python.exe -m uvicorn services.simulator.app:app --host 127.0.0.1 --port 8005
.\.venv\Scripts\python.exe -m uvicorn services.edge.app:app --host 127.0.0.1 --port 8080
```

Open `http://127.0.0.1:8080` (default local admin password: `tomato-admin-local`).

## Docker Compose (PostgreSQL + pgvector + Redis + Caddy)

```bash
python scripts/bootstrap.py --mode simulator --enable-eval-hooks
docker compose --profile simulator up --build -d
```

## Public Evaluator Contract

When `TOMATO_EVAL_HOOKS=true`:
- `POST /api/eval/team` — accepts empty body, `{}`, or subset of `rpm`, `budget_inr`, `blocked_topics` → returns `{"api_key":"..."}` with `Cache-Control: no-store`.
- `GET /api/eval/providers` → returns `{"providers":["openai","anthropic"]}`.
- `POST /v1/chat/completions` — Bearer key auth, OpenAI JSON & SSE streaming, tool-call round trips.
- `X-Tomato-Chaos: fail-provider=<name>` — request-local injected failure with zero upstream I/O, zero cost, and zero breaker penalty.

When `TOMATO_EVAL_HOOKS=false`, both hook routes return HTTP 404 and the chaos header is ignored.

## Executed Verification Summary (`2026-12-22`)

| Check | Command | Result |
| --- | --- | --- |
| Unit & concurrency suite | `.\.venv\Scripts\python.exe -m pytest -v` | **15 passed** in 1.15s (includes ₹1 / 20-thread race, circuit breaker, Hindi PII, semantic cache, refund idempotency, MCP IST boundary) |
| Evaluator smoke test | `.\.venv\Scripts\python.exe scripts/evaluator_smoke.py http://127.0.0.1:8080` | **Passed** (`Public contract smoke checks passed for openai, anthropic`) |
| E2E M4/M5/M6/M8 suite | `.\.venv\Scripts\python.exe scripts/e2e_verify.py` | **Passed** (`E2E_VERIFICATION_OK`; cache hit/miss, schema repair 200/502, 2×2 eval, TM-1042 chaos failover + refund replay) |
| Admin UI production build | `cd apps/admin && npm run build` | **Passed** (`dist/assets/index-D1pg-SLr.js` 176.96 kB, 0 TS errors) |

### 2×2 Evaluation Results (Simulator Mode, `ds_support_triage_v1`, 20 cases/cell)

Exported to [latest_simulator_eval.json](artifacts/evals/latest_simulator_eval.json):

| Prompt | Model | Correct / N | Accuracy | Failures | p50 / p95 ms | Total ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| v1 | `sim-openai` | 16 / 20 | 80.0% | 0 | 14.6 / 17.4 | ₹0.1972 |
| v2 | `sim-openai` | 17 / 20 | 85.0% | 0 | 15.4 / 17.8 | ₹0.3484 |
| v1 | `sim-anthropic` | 15 / 20 | 75.0% | 0 | 14.8 / 34.4 | ₹0.2465 |
| v2 | `sim-anthropic` | 17 / 20 | 85.0% | 0 | 16.3 / 20.7 | ₹0.4355 |

### Load Test Results — G2 (50 Concurrent Streams, Simulator Mode)

Exported to [latest_simulator.json](artifacts/load/latest_simulator.json):

| Run | Upstream | Peak concurrent | Completed / attempted | Server `overhead_ms` p50 / p95 | Client TTFT p95 | Errors | Verdict |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| Baseline (SQLite, 1 worker) | Simulator (80ms delay) | 50 | 500 / 500 | 18.52 / 139.36 ms | 3805.25 ms | 0 | **MISS** (>50 ms target) |
| Live | Real APIs | — | — | — | — | — | Pending API keys |

**Measured bottleneck**: Single-process synchronous SQLite `BEGIN IMMEDIATE` reservation/settlement locks serialize concurrent bursts on one event loop. Moving to PostgreSQL (`asyncpg` pool) + Redis Lua RPM scripts + multiple workers is the documented remediation path.

## Signature Refund Demo Evidence (Simulator Mode)

Saved in [simulator_refund_demo.json](artifacts/live/simulator_refund_demo.json):
- `chaos_fail_provider: "openai"` triggered failover to **Anthropic** (`fallback: true`).
- Anthropic tool calling invoked `get_order("TM-1042")` → `check_refund_eligibility("TM-1042")`.
- Confirming once recorded **one** ₹349 refund (`RCPT-TM-1042-9F39DC`). Replaying the confirmation returned `idempotent_replay: true` with the same receipt.

## Remaining Items Requiring Credentials / External Setup

1. **Live Provider Verification**: Set `PROVIDER_MODE=live`, `OPENAI_API_KEY`, and `ANTHROPIC_API_KEY` in `.env`, then re-run `scripts/evaluator_smoke.py`, `scripts/e2e_verify.py`, and live 2×2 evals.
2. **External HTTPS Deployment**: Deploy `compose.yaml` + `infra/Caddyfile` to a host with Postgres+pgvector and Redis, keeping `TOMATO_EVAL_HOOKS=true` during the grading window only.
3. **Public GitHub Repo**: Local git history is initialized; publish with `gh repo create` once you confirm the repository name and unlock timestamp.

## Documentation Index

- [Acceptance Matrix](docs/acceptance.md)
- [Architecture Decisions](docs/decisions.md)
- [Operations Runbook](docs/operations.md)
