# Tomato AI Platform — Architecture

This document summarizes the system architecture, data model, runtime boundaries, and key engineering trade-offs for the Tomato AI Platform. For live verification evidence, see [`README.md`](README.md) and [`docs/FINAL_SUBMISSION.md`](docs/FINAL_SUBMISSION.md).

---

## 1. System Diagram

```mermaid
flowchart TD
    subgraph Clients
        SDK["Product Team / OpenAI SDK"]
        EVAL["Automated Evaluator"]
        OPS["Operator Browser"]
    end

    subgraph Edge["Single-Origin Public Edge"]
        EDGE["Caddy (Compose VM) / Vercel Services (api/index.py + apps/admin)"]
    end

    subgraph App["Application Services"]
        UI["Admin Console (React + Vite, 9 pages, Tempo mascot)"]
        GW["Gateway (services/gateway) /v1/*"]
        CTRL["Control API (services/control) /api/admin/* /api/eval/*"]
        AGT["Refund Agent (services/refund_agent) /api/agent/*"]
        MCP["Read-Only MCP Server (services/mcp_server)"]
        EW["Eval Worker (services/eval_worker)"]
        TW["Trace Worker (services/trace_worker)"]
    end

    subgraph Upstreams["LLM Providers"]
        P1["OpenAI / Gemini / Groq / Cerebras / FreePi adapters"]
        P2["Anthropic adapter"]
        SIM["Deterministic Simulator (services/simulator)"]
    end

    subgraph Data["Storage & Messaging"]
        DB[("PostgreSQL + pgvector / SQLite WAL")]
        REDIS[("Redis Lua RPM + Streams / In-Process")]
    end

    SDK --> EDGE
    EVAL --> EDGE
    OPS --> EDGE
    EDGE --> UI
    EDGE --> GW
    EDGE --> CTRL
    EDGE --> AGT
    AGT -->|"ONLY /v1/chat/completions"| GW
    EW -->|"Pinned eval requests"| GW
    GW --> P1
    GW --> P2
    P1 -.->|"PROVIDER_MODE=simulator"| SIM
    P2 -.->|"PROVIDER_MODE=simulator"| SIM
    GW --> DB
    GW --> REDIS
    GW -.->|"Non-blocking put_nowait"| REDIS
    REDIS -->|"XREADGROUP / XACK / DLQ"| TW
    TW --> DB
    CTRL --> DB
    MCP -->|"Read-only parameterized SQL"| DB
```

### Request Hot Path vs. Asynchronous Path

```mermaid
sequenceDiagram
    participant C as Client
    participant G as Gateway
    participant L as Rate Limiter
    participant D as Budget & Cache DB
    participant P as Provider / Simulator
    participant T as Trace Pipeline

    C->>G: POST /v1/chat/completions (Bearer key)
    G->>G: Auth (peppered SHA-256 key lookup) + route policy
    G->>L: Check per-key RPM (1-RTT Redis Lua / in-process)
    G->>G: Validate body, redact PII/Hindi digits, blocked topics
    G->>D: Semantic cache lookup (384-d cosine + slot_hash + scope_hash)
    alt Cache miss / bypass
        G->>D: Atomic budget reservation (spent + held + hold <= cap)
        G->>P: Dispatch redacted payload (upstream time excluded from overhead)
        P-->>G: First content / tool event (or SSE chunks)
        G-->>C: Response headers + stream chunks
        G->>D: Idempotent settlement + usage_ledger write (before [DONE])
    end
    G-)T: Enqueue sanitized trace via put_nowait (never awaited)
    G-->>C: Optional usage chunk + [DONE]
```

**Where the gateway hot path ends:** once the client receives its JSON response (or the final SSE `[DONE]` frame after settlement), request handling is complete. Trace persistence, shadow comparison dispatch, and evaluation scoring run strictly off the request path.

---

## 2. Deployment Topologies

| Topology | Files | Backing Stores | Intended Use |
| --- | --- | --- | --- |
| **Vercel Services (live public demo)** | `vercel.json`, `api/index.py`, `apps/admin/` | Ephemeral `/tmp/tomato.db` (auto-switches to PostgreSQL if `DATABASE_URL`/`POSTGRES_URL` is set, e.g. Neon Free), in-process RPM, `hash-384-fallback` vectors, in-process async trace writer | Zero-cost public single-origin demo (`admin` Vite SPA + Python 3.12 FastAPI Fluid Compute w/ SSE) |
| **11-Service Docker Compose (full stack)** | `compose.yaml`, `compose.prod.yaml`, `infra/Caddyfile.prod`, `Dockerfile` | `pgvector/pgvector:pg16`, `redis:7-alpine`, dedicated `trace_worker`, `eval_worker`, `gateway`, `control`, `refund_agent`, `admin`, `edge` (Caddy auto-HTTPS), `ops` | Full persistent multi-worker production deployment & CI verification |
| **Local Zero-Docker** | `services/edge/app.py`, `services/simulator/app.py` | SQLite WAL (`data/tomato.db`), in-process RPM, local MiniLM / hash-384 | Fast local development & offline Playwright/pytest checks |

---

## 3. Data Model

The canonical schema lives in [`db/migrations/001_postgres_pgvector.sql`](db/migrations/001_postgres_pgvector.sql) and stays type-compatible with the SQLite WAL fallback (TEXT ISO timestamps/JSON, DOUBLE PRECISION money, INTEGER booleans, plus `vector(384)` on PostgreSQL).

### Core Entity Relationship Diagram

```mermaid
erDiagram
    teams ||--o{ api_keys : owns
    teams ||--o{ route_policies : configures
    teams ||--o{ budget_periods : tracks
    teams ||--o{ reservations : holds
    teams ||--o{ usage_ledger : records
    teams ||--o{ semantic_cache : isolates
    teams ||--o{ prompts : owns
    prompts ||--o{ prompt_versions : versions
    datasets ||--o{ dataset_cases : contains
    datasets ||--o{ eval_runs : evaluates
    eval_runs ||--o{ eval_results : stores
    traces ||--o{ trace_attempts : logs
    orders ||--o| refunds : settles
    orders ||--o{ confirmations : gates
    teams ||--o{ ab_experiments : runs
```

### Table Catalog

| Domain | Tables | Key Design Notes |
| --- | --- | --- |
| **Identity & Routing** | `teams`, `api_keys`, `route_policies` | Keys store peppered digests (`key_digest`) and `lookup_id` only; plaintext returned once (`Cache-Control: no-store`). `route_policies` are revisioned per `(team_id, route_name, revision)` supporting `cheapest`, `fastest`, and `best_quality`. |
| **Budgets & Billing** | `budget_periods`, `reservations`, `usage_ledger` | Atomic conditional `UPDATE` on `budget_periods (team_id, period)` prevents concurrent overspend across workers. `reservations` track in-flight holds per `attempt_id`; settlement writes idempotently to `usage_ledger` (tracking `cached_prompt_tokens`, `cache_creation_tokens`, `cache_read_tokens`, `cost_inr`, `usd_inr`, `injected`, `is_shadow`). |
| **Semantic Cache** | `semantic_cache` | Stores `vector(384)` embedding (PostgreSQL `pgvector` `<=>` cosine), `scope_hash` (tenant + model + prompt revision + tool/policy scope), `slot_hash` (order IDs, currency/numbers, names, negation/antonym tokens), and TTL `expires_at`. Indexed on `(team_id, scope_hash, slot_hash, expires_at)`. |
| **Prompts & Evals** | `prompts`, `prompt_versions`, `datasets`, `dataset_cases`, `eval_runs`, `eval_results` | `prompt_versions` are immutable with checksums; promotion updates `prompts.active_version` without redeployment. `eval_results` enforces `UNIQUE (run_id, prompt_version, model_alias, case_key)` and records `error_kind` so quota pauses resume cleanly without repeating successful cases. |
| **Observability** | `traces`, `trace_attempts`, `shadow_comparisons`, `audit_events` | One `traces` row per gateway request (latency split into `total_latency_ms`, `first_content_ms`, `overhead_ms`, `full_overhead_ms`, redacted counts in `redactions_json`, cache/fallback/chaos metadata, `session_id`, `eval_run_id`, `ab_variant`). Each upstream attempt (including zero-cost chaos exclusions) logs in `trace_attempts`. |
| **Refund Agent** | `orders`, `refunds`, `confirmations`, `support_tickets` | `refunds.order_id` and `refunds.idempotency_key` are `UNIQUE`, guaranteeing at most one refund per order even under replays. `confirmations` bind a short-lived server token to `(session_id, customer_id, order_id, order_version, amount_paise)`. |
| **Experimentation** | `ab_experiments`, `shadow_comparisons` | Sticky SHA-256 session bucketing across `variant_a_provider` / `variant_b_provider`; non-blocking shadow comparisons exclude PII/tools/eval/chaos traffic. |

---

## 4. Key Architectural Trade-offs

| Decision | Chosen Approach | Alternative Considered | Why / Trade-off |
| --- | --- | --- | --- |
| **Atomic Budget Enforcement** | Conditional SQL `UPDATE` on `(team_id, period)` with `reservations` table | In-memory counters or eventual reconciliation | Guarantees zero overspend across concurrent workers/replicas (100-thread race proven in CI). Trade-off: single hot row contention at 50 concurrent streams for the same team (`127–340 ms` p95 on 4-vCPU CI Postgres vs `<50 ms` target). Mitigable at 10× scale by sharding sub-buckets or pre-allocating per-worker leases. |
| **Semantic Cache Safety** | 384-d cosine similarity **plus** `slot_hash` & `scope_hash` + bypass on tools/PII/chaos | Pure vector similarity | Prevents dangerous false positives (e.g., `"Refund TM-1042"` vs `"TM-1043"`, `"Cancel"` vs `"Do not cancel"`, `"Rahul"` vs `"Priya"`). Trade-off: slightly lower hit rate on ambiguous queries, and lexical slot extraction cannot catch every novel phrasing. |
| **Dual Storage Compatibility** | Shared SQL repository supporting both SQLite WAL and PostgreSQL/`pgvector` (`psycopg_pool`) | Postgres-only | Enables zero-Docker local dev, fast unit tests, and Vercel cold-start fallback while preserving full `pgvector` + Redis Streams in Compose/CI. Trade-off: schema avoids Postgres-only types like `TIMESTAMPTZ`/`BOOLEAN` in favor of portable `TEXT`/`INTEGER`. |
| **Async Trace Delivery** | Bounded non-blocking queue (`put_nowait`) → Redis Streams consumer (`trace_worker`) → batched DB writes with `XACK`/`XAUTOCLAIM` | Synchronous DB insert on request completion | Keeps request latency decoupled from analytics storage and recovers pending entries after worker restarts (`0` server drops across 2,496 traced benchmark requests). Trade-off: brief lag before a new trace appears in `/api/admin/traces`; overflow drops are counted explicitly rather than blocking callers. |
| **Single-Provider Transparency** | Explicit `ALLOW_SINGLE_PROVIDER_LIVE=true` flag reporting `independent_provider_redundancy=false` | Silently falling back to simulator or aliasing two models as two providers | Guarantees honest compliance reporting and truthful `X-Tomato-Chaos` `503` responses when no backup provider exists. Trade-off: `assignment_provider_requirement_met` stays `false` until a second independent provider key is supplied. |
| **Quota-Aware Eval Execution** | Shared RPM pacer + `Retry-After` parsing + **per-model** daily-quota pause & DB-backed resume | Parallel unthrottled fire-and-forget evals | Avoids burning free-tier RPD quotas or tripping circuit breakers (`0` wasted retries in resumed `eval_gem_80820d33` run vs `62` HTTP 429s unthrottled). Trade-off: slower wall-clock completion under strict free-tier limits (`gemini-3-flash-preview` `5 RPM / 20 RPD`). |
| **Refund Agent Authorization** | Read/check tools exposed to LLM (`get_order`, `check_refund_eligibility`, `create_support_ticket`); actual refund mutation gated behind server-side `POST /api/agent/sessions/{id}/confirm` | Letting the LLM directly call an `execute_refund` tool | Prevents prompt-injection or hallucinated duplicate refunds. Trade-off: requires an explicit confirmation step in the client UI/API. |
| **Vercel Serverless vs. Compose VM** | Ship **both**: `vercel.json` Services for instant zero-cost public HTTPS + `compose.prod.yaml` for full persistent 11-service deployment | Wait for paid VM provisioning | Gives reviewers a working live HTTPS URL immediately with real Gemini responses, streaming, and Tempo mascot UI. Trade-off: Vercel currently uses ephemeral `/tmp/tomato.db` + memory RPM + `hash-384-fallback` until Neon Postgres is attached. |
| **Opt-in Demo Password Hint** | `SHOW_DEMO_PASSWORD_HINT` env flag served via `/api/admin/meta` (default `false`) | Hardcoding password in React source | Keeps zero secrets in git history while allowing intentional evaluator demo visibility when toggled on Vercel. Trade-off: must be switched to `false` and keys rotated after grading ends. |

---

## 5. Scaling Bottlenecks at 10× Traffic

1. **Hot `budget_periods` row lock** (first bottleneck under high single-team concurrency) — shard per-team active budget leases across replicas and reconcile periodically.
2. **In-process circuit breaker state** — currently per-gateway process; move to Redis so all replicas trip and half-open synchronously.
3. **Single-instance Vercel `/tmp/tomato.db` & memory RPM** — attach Neon/Supabase PostgreSQL (already supported automatically by `api/index.py`) and managed Redis (Upstash/Compose Redis) for multi-instance consistency.
4. **Embedding inference on cache miss** — isolate ONNX MiniLM in a dedicated pooled worker or cache normalized query hashes ahead of vector inference.
