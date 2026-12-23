# Tomato AI Platform

**AI Engineer · Scale | Implementation brief for Antigravity**

Build an internal LLM gateway that 40 product teams can use through one OpenAI-compatible API. The strongest demonstration is a customer asking for a refund during a provider outage. The second provider takes over, the agent checks a mock order, exactly one refund is recorded, and the operator can follow the prompt version, routing decision, token counts and rupee charge without seeing the customer's phone number.

> **Document status** — This is the build specification. It contains proposed defaults, test inputs and acceptance criteria. No deployment, provider availability, benchmark or passing test is claimed. The assignment requires at least two real providers. The five providers in the business scenario describe the starting problem.

## Start here, Antigravity

Read the whole file, including the acceptance checks. Act as the engineer responsible for implementation, testing, deployment preparation and the walkthrough. Build the working system in the selected project directory. Keep going after the initial plan and after each milestone.

1. Inspect the directory, Git history, project instructions, installed tools and available credentials by **name only**. Preserve existing work. If this is a fresh directory, initialize the monorepo described below. Use straightforward code that a student can explain in an interview.
2. Save this brief under `docs/assignment.md`. Create a separate root `README.md` for reviewers. Keep actual setup commands, test results, diagrams, screenshots and limitations there. Never replace an existing project README without first preserving useful content.
3. Record M1–M8, G1–G3 and the bonuses in `docs/acceptance.md`. For each item track status, implementation path, test command, evidence and remaining risk. Start at **unverified**. A screen with sample data alone cannot pass a requirement.
4. Implement in the order below. Use small, reviewable commits. Run each phase's checks, diagnose failures and rerun. Avoid asking for ordinary design decisions. If a credential is missing, complete all independent work, leave the live check pending and name the precise missing variable. Never paste secrets into chat, source files, screenshots or reports.
5. Use deterministic upstream simulators for repeatable failure tests. Keep them separate from live operation. A missing or invalid provider key must never silently select a simulator. Exercise both real providers before declaring M1 or the live demo complete.
6. Prepare the required **new public GitHub repository created after the brief unlocked**. Verify the actual unlock time and repository `created_at` in a common timezone. Preserve genuine history. Use an authorized account for publication and deployment. If permission or the timestamp is missing, prepare the local work and report the gap. Never fabricate dates, change the visibility of an unrelated repo or publish secrets.
7. Finish by running the clean-install, evaluator, live-provider, agent, eval, security and load checks. Report exact commands and outcomes. Use **passed**, **failed**, **blocked** or **not run** and distinguish simulator runs from live runs.

### First demo to get working

With one disposable team and two provider adapters, send a normal request, capture its selected provider, then repeat with that provider forced to fail. Confirm a different provider answered, the two request IDs differ, the injected attempt cost ₹0 and both requests appear in the trace view. This small test connects the public contract, routing, billing and observability before the larger refund workflow.

### Reading map

| For | Read |
| --- | --- |
| What the evaluator calls first | [Public contract](#public-contract) · [Executable smoke test](#executable-smoke-test) |
| How to build and run it | [Implementation order](#implementation-order) · [Architecture](#architecture) · [Local setup](#local-setup) |
| Gateway correctness | [Streaming and tools](#streaming-and-tools) · [Resilience](#resilience) · [Accounting](#accounting) · [Cache](#cache) · [Guardrails](#guardrails) |
| Product features | [Prompts and evals](#prompts-and-evals) · [Tracing and dashboard](#tracing-and-dashboard) · [Refund agent](#refund-agent) · [Administration](#administration) |
| Proof and submission | [Test matrix](#test-matrix) · [Load test](#load-test) · [Extensions](#extensions) · [Deployment](#deployment) · [Walkthrough](#walkthrough) |

## Implementation order

| Phase | Build | Exit condition |
| --- | --- | --- |
| 0 · Foundation | Compose, service entrypoints, migrations, config validation, typed API contracts, seed data, provider simulator and CI | Fresh checkout boots. Seed runs twice without duplicate teams or orders. |
| 1 · First vertical slice | Team/key creation, exact test hooks, input redaction, basic accounting, both provider adapters, text, SSE and tool messages | An unmodified OpenAI client works through the gateway. Both adapters pass individual text, stream and tool round trips. |
| 2 · Failure handling | Per-route ranking, timeouts, bounded retries, fallback, circuit breaker, chaos injection | Take each provider down independently. The same client still receives a valid answer and a trace explains why. |
| 3 · Safe use | Shared RPM, concurrent ₹ and token reservations, full PII/topic rules, structured output, semantic cache | Races, cross-team isolation, near-miss cache pairs and invalid JSON checks pass. |
| 4 · Operator workflow | Trace consumer, metrics, admin controls, prompt versioning, background evals, promotion and rollback | An operator can compare four cells, promote v2, see v2 in the next trace and roll back. |
| 5 · Reference app | Mock orders, refund tools, server-side authorization and idempotency, linked timeline | One eligible refund, one denied case and one repeated request are demonstrated through the gateway. |
| 6 · Delivery | Live deployment, 50-stream benchmark, accessibility checks, README, evidence and walkthrough | Smoke test passes against the deployed URL. Evidence clearly identifies any unmet criteria. |
| 7 · Extra credit | Shadow comparison, Hindi coverage, A/B metrics and read-only MCP | Each claimed extra has a live example and an automated check. Protect the mandatory path first. |

### Scorecard

| ID | Weight | Evidence the reviewer should be able to inspect |
| --- | ---: | --- |
| M1 · Gateway API | 15 | Bearer key, two actual providers, SSE frames and tool-call round trips |
| M2 · Routing and resilience | 15 | Three policies, both chaos directions, 429/5xx/timeout tests and a breaker recovery timeline |
| M3 · Budgets and limits | 10 | Provider usage reconciliation, concurrent reservation test and distinct 429 reasons |
| M4 · Semantic cache | 8 | Actual embeddings, safe paraphrase hit, similar-but-wrong miss, tenant isolation and hit rate |
| M5 · Guardrails | 12 | Sanitized provider capture, clean logs, blocked topic, one repair and terminal invalid case |
| M6 · Registry and evals | 12 | Version history, variables, dataset, 2 × 2 comparison, live promotion and rollback |
| M7 · Observability | 10 | Async pipeline, per-request trace, latency percentiles, error rate and team spend |
| M8 · Reference agent | 8 | Real tool loop through the gateway, mock DB state before and after, linked traces |
| Engineering | 10 | Public repo, deployment, reproducible setup, tests, measured load report and docs |
| Bonus | Up to +30 | Working extras with evidence. The brief gives no per-feature split. |

G1 is the admin experience, G2 is the load test and G3 is shadow traffic. Build the basic control plane and operator screens even if advanced G1 polish is deferred.

## Public contract

Treat the following wire formats as fixed. Use one HTTPS origin for the evaluator. Route `/v1/*` to the gateway and `/api/eval/*` to the control plane. Preserve the full paths, bodies and headers through the proxy. Do not require a browser session, redirect or additional secret for the enabled evaluator hooks.

| Method and path | Request | Success |
| --- | --- | --- |
| `POST /api/eval/team` | No body, `{}` or any subset of `rpm`, `budget_inr` and `blocked_topics` | HTTP 200 with exactly `{"api_key":"<new-key>"}` |
| `GET /api/eval/providers` | No body | HTTP 200 with exactly `{"providers":["openai","anthropic"]}` for this two-provider configuration |
| `POST /v1/chat/completions` | `Authorization: Bearer <api_key>` and JSON | HTTP 200 with OpenAI chat completion JSON or SSE when `stream: true` |
| `X-Tomato-Chaos: fail-provider=<name>` | Header on a chat request, using one name returned above | Treat that provider as failed for this request. Continue on another compatible, healthy provider. |

**Environment switch** — Implement `TOMATO_EVAL_HOOKS=true` on the deployed evaluation instance for the grading window. When false, both hook routes return 404 and the chaos header has no effect. Keep it false on ordinary deployments. Do not gate the normal chat endpoint behind this flag.

### Evaluator behavior

- Generate an isolated team and one cryptographically random, immediately usable key on each successful call. Return the plaintext key once with `Cache-Control: no-store`. A newly minted key must work across gateway replicas without sleeping or restarting.
- Accept a positive integer `rpm`, non-negative numeric `budget_inr` including zero and fractional values, and an array of strings `blocked_topics`. Reject invalid types with HTTP 400. Apply defaults only to missing fields. A zero budget must block a paid request before provider dispatch.
- Suggested evaluation defaults are 60 RPM, ₹100 for the current UTC month, 250,000 combined tokens, no blocked topics and both providers enabled. Use a separate global evaluation spend cap, creation-rate control and automatic test-team expiry. Publish the defaults and avoid caps that defeat legitimate grading.
- The array returned by `GET /api/eval/providers` must come from configured real adapters. Never return aliases, vendor model IDs, mock names or transient circuit states. In live evaluation mode require at least two configured, tested providers.
- Treat **every unknown model** as a request for the team's current policy, including `"auto"`, `"unknown-model-123"` and future-looking strings. Never send an unknown string upstream. Do not interpret it as a URL, a credential, a provider override or a reason to reject a valid request.
- A recognized, allowed model is preferred, with compatible fallback still enabled for normal clients. A known forbidden model cannot override the team allowlist. Reserve strict model pinning for authenticated internal eval jobs.
- Under chaos, bypass cache reads and writes. When the target would have run, record an injected failure with no upstream call, cost or global breaker penalty. If the target was already secondary, exclude it and record the exclusion. Do not claim fallback when the healthy first choice served normally. Never forward the chaos header upstream.

### Minimal manual check

These commands target the **finished** deployment. Use a shell with `curl` and `jq` or run the Python check below. The key stays in the current shell. Keep shell tracing disabled.

```bash
set -euo pipefail
BASE_URL="http://localhost:8080"
TEAM_KEY="$(curl -fsS -X POST "$BASE_URL/api/eval/team" \
  -H 'Content-Type: application/json' \
  -d '{"rpm":30,"budget_inr":25.5,"blocked_topics":["gambling"]}' | jq -er '.api_key')"
PROVIDER="$(curl -fsS "$BASE_URL/api/eval/providers" | jq -er '.providers[0]')"

curl -fsS "$BASE_URL/v1/chat/completions" \
  -H "Authorization: Bearer $TEAM_KEY" -H 'Content-Type: application/json' \
  -d '{"model":"auto","messages":[{"role":"user","content":"Reply with OK."}]}'

curl -fsSN "$BASE_URL/v1/chat/completions" \
  -H "Authorization: Bearer $TEAM_KEY" -H 'Content-Type: application/json' \
  -H "X-Tomato-Chaos: fail-provider=$PROVIDER" \
  -d '{"model":"unknown-model-123","stream":true,"stream_options":{"include_usage":true},"messages":[{"role":"user","content":"Give one short tip for a support agent."}]}'
unset TEAM_KEY
```

### Errors and response metadata

Return a stable OpenAI-style error envelope before streaming starts. Adopt these codes for the implementation. The brief fixes clear 429s and does not prescribe the other codes.

```json
{
  "error": {
    "message": "This API key has reached its requests-per-minute limit.",
    "type": "rate_limit_error",
    "param": null,
    "code": "rpm_exceeded"
  }
}
```

| HTTP | Code | Required behavior |
| --- | --- | --- |
| 400 | `invalid_request`, `unsupported_parameter` or `topic_blocked` | Point to a safe field or policy identifier. Do not echo the offending text. |
| 401 / 403 | `invalid_api_key` / `access_denied` | Handle missing, invalid, expired, revoked keys and forbidden scope. |
| 413 | `payload_too_large` | Apply a bounded body size at ingress and in the application. |
| 429 | `rpm_exceeded`, `token_budget_exceeded` or `budget_exceeded` | Include a useful reason and `Retry-After` when a reset time is known. No new upstream call. |
| 502 | `schema_validation_failed` | Initial output and one repair both failed. Return no invalid model content. |
| 503 / 504 | `providers_unavailable` / `gateway_timeout` | All eligible candidates failed or the overall deadline elapsed. Return sanitized details. |

Set `X-Request-Id` on all responses. On successful chats also expose `X-Tomato-Provider`, `X-Tomato-Cache` (`hit`, `miss`, `bypass`) and `X-Tomato-Fallback` (`true` or `false`). These are project diagnostics. Preserve the standard JSON shape for SDKs. On hits identify the original answer's provider and mark the absence of a new upstream call in the trace.

## Architecture

Use this concrete baseline unless the existing project supplies an equivalent. Keep a single repository and independent service processes. Reuse common contracts and tests.

| Component | Suggested implementation | Responsibility |
| --- | --- | --- |
| Edge | Caddy or Nginx | One public origin, TLS, path routing, immediate SSE flushing, body limits |
| Gateway | Python 3.12, FastAPI, async HTTPX, Pydantic, async PostgreSQL and Redis clients | Key validation, policy, safe input, routing, cache, reservations, provider I/O and SSE |
| Control API | FastAPI, SQLAlchemy, Alembic | Team configuration, key lifecycle, prompt registry, eval jobs, metrics, hook routes |
| Admin UI | React, TypeScript, Vite, accessible charts, Playwright | Operational views, live API forms, trace drill-down, agent demo |
| Trace worker | Python process consuming Redis Streams | Batch insert sanitized trace events, deduplicate, acknowledge, retry |
| Eval worker | Separate Python process and durable job table | Compare fixed prompts and models through the gateway, persist results, resume jobs |
| Refund app | FastAPI backend and a UI route | Order lookup, server-side refund rules, model tool loop through the gateway |
| Data | PostgreSQL with pgvector, Redis | Durable policies, budgets, prompt versions, vectors, traces, orders, rate limits, breaker state and event delivery |
| Embeddings | Local pinned `sentence-transformers/all-MiniLM-L6-v2`, bounded CPU executor | Produce 384-dimensional vectors for short English FAQ questions. Keep inference off the async event loop. |

```mermaid
flowchart TD
    C["Team client"] --> E["Public edge"]
    U["Admin UI"] --> E
    E --> G["Gateway"]
    E --> A["Control API"]
    E --> R["Refund app"]
    R --> O[("Mock orders")]
    R --> G
    A --> D[("Postgres and pgvector")]
    A --> J["Eval worker"]
    J --> G
    J --> D
    G --> D
    G --> L[("Redis limits and breakers")]
    G --> P["OpenAI or Anthropic"]
    G -.-> B["Bounded trace buffer"]
    B --> S["Redis Streams"]
    S --> W["Trace worker"]
    W --> T[("Trace tables")]
    A --> T
```

The control API schedules the eval worker through a durable job table. The diagram separates logical roles. A single PostgreSQL instance with distinct schemas, pools and least-privilege roles is adequate for the demo. Likewise Redis can host separate namespaces for rate limits, breakers and streams. Expose only the edge. Only the gateway holds provider credentials. On local bootstrap, assign simulator traffic its own database namespace or cache revision so a switch to live mode cannot serve a simulated answer. Restrict agent and eval-worker network access to their required internal services.

### Request lifecycle

1. Start a monotonic timer, generate a request ID and initialize a metadata-only trace. Parse bounded JSON, authenticate the team from its key and load the applicable policy revision. Check RPM with a shared atomic operation.
2. Resolve the route and immutable prompt version. Render validated variables. Detect and redact sensitive text, enforce topics and validate messages, tool schemas and response format. Recheck after rendering. Apply these checks even for cache hits and fallbacks.
3. Select eligible candidates by capabilities and policy. For a safe cacheable request check the cache under the effective scope. A hit still consumes RPM. It consumes zero new provider tokens.
4. For each real attempt, reserve tokens and ₹ atomically. Release the DB connection before network I/O. Send the redacted payload. Handle retry, fallback, streaming, validation and repair under one total deadline.
5. Settle usage for every billable attempt, release unused holds and finalize the response. For SSE, deliver chunks as they arrive and reconcile at stream end or disconnect. Persist unresolved holds if usage is unknown. Schedule eligible cache writes outside the response path.
6. In a completion or cancellation handler offer the sanitized trace to a **bounded local queue without waiting**. A publisher sends batches to Redis Streams. The trace consumer persists them. The request never waits for the trace broker, trace store, dashboard, eval run or shadow model.

**Hot path boundary** — Authentication, policy, limits, guardrails, necessary cache lookup, financial reservations, upstream I/O and response processing are on the request path. Protect billing with durable state. Delayed telemetry must never decide whether a team can spend money.

### Suggested repository layout

| Path | Contents |
| --- | --- |
| `services/gateway/` | `api`, `providers`, `routing`, `limits`, `accounting`, `cache`, `guardrails`, `streaming`, `telemetry` |
| `services/control/` | Admin APIs, hook routes, auth, registry, analytics and job scheduling |
| `services/trace_worker/` and `services/eval_worker/` | Independent workers with health and graceful shutdown |
| `services/refund_agent/` | Agent loop, mock tool handlers, order repository and server-side refund rules |
| `apps/admin/` | Dashboard, teams, prompts, evals, trace explorer and refund console |
| `packages/contracts/` | Shared schemas, errors, usage normalization and typed API clients |
| `db/migrations/` and `db/seed/` | pgvector extension, tables, indexes, synthetic data and reproducible seed command |
| `tests/` | Unit, contract, integration, browser, live, load and provider simulator suites |
| `scripts/` and `infra/` | Bootstrap, smoke, benchmarks, reverse proxy, deployment and cleanup |
| `docs/` and `artifacts/` | Decisions, operations, acceptance matrix and sanitized test evidence |
| Root | `README.md`, `compose.yaml`, `.env.example`, `.gitignore`, lockfiles and CI configuration |

## Local setup

Implement these interfaces so the reviewer can run the project with Docker Compose, Git and Python 3.12. Commands in this brief are targets for the finished repository. Test them from a fresh directory and update the public README if actual commands differ.

### Configuration

Commit only safe defaults and empty credential slots. Generate local secrets once, store them in ignored files with restricted permissions and avoid exposing the full environment through logs, container diagnostics or the browser bundle.

```dotenv
APP_ENV=local
PROVIDER_MODE=simulator
TOMATO_EVAL_HOOKS=false
PUBLIC_BASE_URL=http://localhost:8080
INTERNAL_GATEWAY_URL=http://gateway:8000/v1
DATABASE_URL=
REDIS_URL=redis://redis:6379/0
OPENAI_API_KEY=
OPENAI_MODEL=
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=
ANTHROPIC_VERSION=
MODEL_CATALOG_PATH=/app/config/models.json
USD_INR=
KEY_HASH_PEPPER=
ADMIN_SESSION_SECRET=
ADMIN_BOOTSTRAP_PASSWORD=
AGENT_GATEWAY_KEY=
EVAL_GATEWAY_KEY=
DEFAULT_RPM=60
DEFAULT_TOKEN_BUDGET=250000
DEFAULT_BUDGET_INR=100
EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
CACHE_SIMILARITY_THRESHOLD=0.93
CACHE_TTL_SECONDS=900
REQUEST_DEADLINE_MS=45000
FIRST_EVENT_TIMEOUT_MS=8000
STREAM_IDLE_TIMEOUT_MS=12000
BREAKER_FAILURE_THRESHOLD=5
BREAKER_WINDOW_SECONDS=30
BREAKER_OPEN_SECONDS=30
TRACE_BUFFER_SIZE=10000
SHADOW_ENABLED=false
```

- `scripts/bootstrap.py` should create a private local config without overwriting existing credentials. Generate database credentials and app secrets. Provision scoped agent and eval keys via an idempotent init job or mounted secrets after migrations. Pass only the necessary subset to each container.
- Pin dependencies and embedding revision. Fetch and warm model files at image build or startup. Detect a missing model or extension before claiming cache readiness. Show the degradation if vector lookup is unavailable.
- In live mode choose actual model IDs available to the supplied accounts. Verify each supports text, streaming and function tools on its chosen API. Record exact model IDs, API versions, test date and feature flags in a catalog. Never guess pricing or assume the newest model supports Chat Completions.
- Each model entry needs provider, stable public alias, upstream ID, context limit, output cap, supported options, input/output and cache pricing buckets, currency, source URL, effective date and a version. Use a dated, positive INR conversion for foreign currency. Reject an incomplete live catalog. Keep fixture prices separate.
- Make the simulator deliberately emit provider-native events, partial arguments, delayed events, 429s, malformed JSON and interrupted streams. Restrict these controls to the test network. Use distinct simulator identifiers and a visible **Simulated** badge.

### Target commands

```bash
# First run, offline provider simulations
python scripts/bootstrap.py --mode simulator --enable-eval-hooks
docker compose up --build -d
docker compose run --rm ops migrate
docker compose run --rm ops seed
docker compose run --rm ops check-ready
python scripts/evaluator_smoke.py http://localhost:8080
docker compose run --rm ops test
docker compose run --rm ops test-ui

# Live verification after configuring the real keys, models, catalog and exchange rate
python scripts/bootstrap.py --mode live --enable-eval-hooks
docker compose up -d --build
docker compose run --rm ops check-ready --require-live
docker compose run --rm ops test-live
python scripts/evaluator_smoke.py http://localhost:8080

# Stop without deleting persistent data
docker compose down
```

Make migrations safe to rerun and ensure an init job completes before dependent services become ready. The `ops` commands above must work without a host Python project environment. Document `py -3.12` or `python3` equivalents for Windows and Unix. Surface `/health/live` and `/health/ready` with sanitized responses. No paid provider calls on a health probe. Use a separate explicit preflight for live requests.

## Streaming and tools

### M1 · One client API, two real upstream adapters

Support text-only conversations with `system`, `developer`, `user`, `assistant` and `tool` messages, string content and text parts, assistant `tool_calls`, `tool_call_id`, `stream`, `stream_options.include_usage`, `tools`, `tool_choice`, `temperature`, `top_p`, `stop`, `max_tokens`, `max_completion_tokens` and `response_format` where supported. Start with `n=1`. Reject conflicting token caps and unsupported combinations clearly. Preserve ordinary SDK defaults. Document the supported subset.

Define one normalized request, one completion result and one async sequence of events. Adapters own upstream authentication, message conversion, timeout mapping, finish reasons, usage extraction and safe errors. Disable hidden SDK retries so one layer owns the attempt count.

| Concern | OpenAI adapter | Anthropic adapter |
| --- | --- | --- |
| Transport | `POST https://api.openai.com/v1/chat/completions` with provider bearer key | `POST https://api.anthropic.com/v1/messages` with `x-api-key` and supported `anthropic-version` |
| Instruction messages | Map roles according to the chosen Chat Completions model | Convert supported leading system/developer instructions to top-level `system`. Preserve instruction order. Reject unsupported histories safely. |
| Tools | Preserve function name, parameters, arguments string and call ID | Map functions to `name`, `description` and `input_schema`. Convert assistant calls to `tool_use` and matching results to contiguous user `tool_result` blocks. |
| Events | Read `choices[].delta`, tool indices, terminal finish reason and usage-only chunk | Map text deltas and tool block start/partial JSON/stop into OpenAI deltas. Track content-block to tool index mapping. |
| Stop and usage | Preserve `stop`, `length`, `tool_calls` and supported filter outcomes | Map `end_turn` and `stop_sequence` to `stop`, `max_tokens` to `length` and `tool_use` to `tool_calls`. Merge starting usage with cumulative final counts. |

Validate `tool_choice` modes `auto`, `none`, `required` and a named function. Translate them where supported. If an option needs emulation, document and test it. For example, omit tools upstream for `none` if appropriate. Never let an unsupported option silently turn a required call into prose.

### Successful JSON reply

Illustrative values only. Return the actual selected model or documented public alias. Use the same request-linked ID throughout a completion.

```json
{
  "id": "chatcmpl-example",
  "object": "chat.completion",
  "created": 1800000000,
  "model": "support-primary",
  "choices": [
    {"index": 0, "message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}
  ],
  "usage": {"prompt_tokens": 12, "completion_tokens": 1, "total_tokens": 13}
}
```

### SSE success example

Use `Content-Type: text/event-stream` and `Cache-Control: no-cache`. Disable reverse-proxy buffering, compression that delays frames and application-level response buffering. Each event ends in two newlines. Parse complete events across arbitrary network chunks, UTF-8 boundaries and keep-alives.

```text
data: {"id":"chatcmpl-example","object":"chat.completion.chunk","created":1800000000,"model":"support-primary","choices":[{"index":0,"delta":{"role":"assistant"},"finish_reason":null}],"usage":null}

data: {"id":"chatcmpl-example","object":"chat.completion.chunk","created":1800000000,"model":"support-primary","choices":[{"index":0,"delta":{"content":"OK"},"finish_reason":null}],"usage":null}

data: {"id":"chatcmpl-example","object":"chat.completion.chunk","created":1800000000,"model":"support-primary","choices":[{"index":0,"delta":{},"finish_reason":"stop"}],"usage":null}

data: {"id":"chatcmpl-example","object":"chat.completion.chunk","created":1800000000,"model":"support-primary","choices":[],"usage":{"prompt_tokens":12,"completion_tokens":1,"total_tokens":13}}

data: [DONE]

```

- Request upstream usage internally whenever available. Send the final empty-choices usage chunk to the client only when `stream_options.include_usage=true`. Treat a missing final usage event as unknown usage.
- Wait for the first usable upstream content or tool event before committing downstream headers. Buffer role-only starts briefly. Once any downstream event is committed, never splice in another provider's answer. On interruption emit a sanitized SSE error if possible, close the stream and mark the trace incomplete. Do not emit a successful finish reason.
- Propagate cancellation, enforce idle timeouts, release HTTP resources and settle or reconcile holds in a cancellation-safe handler. Bound per-client buffers to handle slow consumers.
- Prove real streaming with a delayed simulator. Assert that the first client content arrives before the provider sends its final event. A single final JSON body split into chunks fails this test for normal text requests.

### Tool round trip

```json
{
  "model": "auto",
  "messages": [{"role": "user", "content": "Check the delivery status of order TM-1042."}],
  "tools": [{
    "type": "function",
    "function": {
      "name": "get_order",
      "description": "Look up a mock order belonging to the signed-in customer.",
      "parameters": {
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
        "additionalProperties": false
      }
    }
  }],
  "tool_choice": {"type": "function", "function": {"name": "get_order"}},
  "stream": true
}
```

1. The assistant returns `tool_calls` with stable IDs and JSON-string arguments. For streams, append `delta.tool_calls[index].function.arguments` fragments by choice and tool index. Preserve IDs and names even when received only on the first event. Finish with `tool_calls`.
2. The application validates the complete argument object against the declared schema. It authorizes and executes the tool. The gateway only transports tool messages.
3. The application appends the original assistant tool-call message and one `role: "tool"` message per ID. Include `tool_call_id` and a JSON-encoded result string. Send the full conversation back through the gateway with an appropriate tool choice for the next step.
4. Test multiple interleaved tool calls, invalid arguments, missing result IDs, no-content assistant messages, Unicode fragments and a change of provider between turns. Preserve the correlation of IDs across conversion.

## Resilience

### M2 · Routing

Resolve the route from an authorized team route alias, a prompt binding or the team's default. Define `default`, `support` and `classification` in the seed. A request with only `model: "auto"` and `messages` must work. Any optional route header must be checked against the authenticated team. Store changes as immutable revisions.

| Policy | Ranking | Cold start and tie handling |
| --- | --- | --- |
| Cheapest | Estimated input cost plus expected output cost in ₹, using current pricing | Use route-level expected output length bounded by the caller's cap. Break ties by configured priority. |
| Fastest | Recent successful time-to-first-content for streams or end-to-end provider latency for JSON | Use rolling estimates by model and route with a minimum sample count. Seed a stable priority until enough samples exist. |
| Best quality | Latest approved validation score for that task and model | Use a named dataset revision and minimum coverage. Fall back to explicit quality ranks until validated. |

Filter first by team allowlist, active model, context window including tool schemas and output cap, required features and breaker state. Keep at least one distinct-provider fallback available for the default grading route. Record the ordered candidates, chosen policy, version and safe exclusion reasons.

### Failure rules

- Use pooled async clients. Start with a 45 s overall deadline, 8 s first-event deadline and 12 s idle timeout. Tune using collected data. Every wait, retry, repair and fallback consumes the same deadline.
- On connection failure, timeout, upstream 429 or 5xx before output, try a healthy alternate provider. Allow at most one same-provider retry for a brief transient failure and at most three transport attempts for the original generation. Keep enough time for fallback. Avoid retrying a 429 immediately.
- Use full-jitter backoff, for example a random delay from 0 to `min(1000 ms, 100 ms × 2^retry_index)`. Respect provider `Retry-After` by delaying that candidate or switching immediately to another eligible one. Never sleep beyond the request deadline.
- Skip actual network I/O for an injected failure. Produce a request-local attempt record with `injected=true`. Bypass all retries for that target. Synthetic failure must never poison shared health, price, latency, A/B or quality statistics.
- Do not retry bad requests, policy denials, invalid tools, client authentication errors or exhausted local limits. Alert on misconfigured provider credentials and remove that adapter from normal service until fixed. Distinguish provider throttling from a local 429.
- Before downstream commitment, release a definitely unbilled attempt or account for any known usage. Retain uncertain holds for reconciliation. Reserve independently before each subsequent paid attempt. Never retry a side-effecting application tool as a transport retry.

### Circuit breaker

Use shared, atomic state per provider, credential pool and upstream model so replicas agree. Record real retryable outcomes in a rolling window. Use a controllable clock in tests.

| State | Behavior | Transition |
| --- | --- | --- |
| Closed | Route normally | Five real qualifying failures within 30 s open the circuit. |
| Open | Skip the unhealthy candidate and serve alternatives | After 30 s allow one probe using a short shared lease. |
| Half-open | Other requests continue to alternatives | A successful probe clears failures and closes. A failed or abandoned probe reopens with a fresh cooldown. |

Expire stale probe leases and prevent a late response from resetting a newer breaker generation. Log transitions as metadata. Test with the upstream simulator independently of the request-local chaos hook.

## Accounting

### M3 · Shared limits

**Key validation** — Generate a random secret with a public lookup ID. Store a keyed digest of the secret with a separately held pepper and compare digests in constant time. Validate enabled state, expiry, revocation, team and allowed scopes before use. Keep a key identifier for usage records after rotation. Never let a caller supply a different team ID in a header or body to change billing.

**RPM per key** — Use a Redis sorted set and one atomic script with Redis server time. Remove entries older than the last 60 seconds, count, admit with a unique request ID and expire the set. On denial compute the wait from the oldest active entry. Requests sharing one team but different keys have separate RPM limits. Retries, repairs and fallbacks share the original admission. Count cache hits. Document whether authenticated policy failures consume RPM.

**Budgets per team** — Use one durable counter row per team and UTC billing period, with separate token and rupee caps. Store costs using fixed-point decimal or integer subunits, with sufficient precision for very cheap calls. Display ₹ with appropriate decimals. Never round each request to whole paise before accumulating it.

| Moment | Atomic operation |
| --- | --- |
| Before dispatch | Estimate conservative input including rendered messages, tool definitions and provider framing. Add an enforced maximum output and billable pricing categories. Lock or conditionally update the budget row. Require both `spent + held + new_hold ≤ cap` checks. Insert a unique attempt reservation and commit. |
| While waiting | Hold no database transaction or row lock across provider I/O. A pending reservation remains visible to all replicas. |
| Terminal usage known | In one short transaction settle once by attempt ID, release the reservation, add actual counts and cost, and append the immutable ledger entry. Duplicate delivery or finalization must have no effect. |
| Definitely unbilled | Release once. Examples include an injected skip and a rejected request with confirmed zero use. |
| Unknown usage | Retain a bounded provisional hold, record its reason and schedule reconciliation. Recover abandoned attempts after crashes. Never silently treat a disconnected stream as free or label estimates as provider-confirmed. |

Use an accurate provider tokenizer or counting API where necessary and include a conservative margin. Set a hard upstream completion cap. If a reliable reservation cannot fit, reduce an **unspecified** output default where safe or return the relevant 429. Never silently shrink an explicit user cap. Reconcile real usage even if it exceeds the estimate, record the discrepancy, alert and prevent further overspend. Explain any remaining uncertainty. Keep attempts attached to the period and pricing revision under which they started.

### Provider counts and cost

Persist the original numeric usage fields in a strict allowlist. Keep normalized input, output, total and priced subcategories. Reconcile non-stream and stream fixtures for both providers.

- OpenAI input details can break down already-counted prompt tokens. Partition counters according to the selected model's pricing. Never add cached prompt tokens to the prompt total a second time.
- Anthropic can return separate normal input, cache creation and cache read counts. Normalize total input as their sum when applicable. Use the final cumulative output value. Avoid summing incremental snapshots as if they were separate requests.
- For each priced bucket use `tokens × price_per_million / 1,000,000`, sum the buckets and apply the recorded exchange rate once. Store catalog version, exchange rate, raw currency and INR cost.
- Example **fixture pricing only** — 1,000 input at $2 per million and 250 output at $8 per million cost $0.004. With a test rate of ₹80 per dollar the ledger must show ₹0.32 and 1,250 tokens.
- A normal client's `usage` reflects the response-producing generation. The trace also shows all billable attempts, including paid failed calls and repairs. Team spend and token enforcement use the full ledger. On local cache hits return zero new usage and keep any saved-token estimate separate.
- When authoritative budget storage is down, fail closed for paid requests with a retriable 503. If RPM storage is unavailable, use an explicitly tested conservative failure policy. Do not fall back to independent per-process counters.

**Race to reproduce** — With a ₹1 fixture cap, fan out 20 simultaneous calls across two replicas and two keys. Each call requires and ultimately spends ₹0.60. Hold the first accepted attempt open until all others compete. Exactly one paid attempt may start. Verify ₹0.60 settled, zero remaining holds, and 19 budget denials. Repeat with token cap as the limiting factor.

## Cache

### M4 · Semantic cache with safe reuse

Build a real embedding-based cache. An exact string hash may be a first-level optimization. Demonstrate at least one non-identical paraphrase that hits through vector similarity, with measured scores and a paired negative test.

1. **Admit safe requests.** Start with short, impersonal single-turn English FAQ requests. Enable a seeded FAQ policy for evaluation teams, including typical `auto` requests with omitted temperature. Restrict that route to deterministic response settings. Bypass tools, agent turns, order-specific queries, PII-bearing inputs, user-specific context, time-sensitive answers, long or truncated inputs, high randomness, structured output, live evals, chaos and shadow runs. Initially bypass SSE and document this choice. Streaming itself must still work.
2. **Bind the scope.** Derive `team_id` exclusively from the key. Require an exact scope match on route and policy revision, system/developer instructions, prompt ID/version, non-query variables, approved knowledge revision, selected model, locale, generation settings, safety policy revision and embedding revision. Canonicalize validated settings. Never include the raw question in the scope hash that must match for a paraphrase.
3. **Protect meaning.** For the approved FAQ domain, require matching intent, entities, numbers, units, currency, dates, polarity and other critical slots. Bypass when uncertain. A strong similarity score cannot override a conflicting amount or negation. Reject questions that mix supported and unsupported intents.
4. **Retrieve.** Run the pinned embedding model locally in a bounded executor. For the suggested model, avoid inputs exceeding its default 256 word-piece limit. Apply team, scope, expiry and slot constraints inside the database query. Retrieve the best two neighbors. Start with cosine similarity ≥ 0.93 and a 900-second TTL. Tune per team on labeled data. If close neighbors disagree, miss.
5. **Validate and store.** Recheck current policy and expiry on access. Only save successful, complete, safe text. Reject generated PII, refusals, malformed output or sensitive content. Keep sanitized answers and minimum metadata. Invalidate by revision on prompt promotion, model, policy or knowledge changes. Expire old rows in the background.
6. **Degrade safely.** When the embedder is cold, overloaded or times out, bypass or miss and call the provider normally. Bound lookup time. Cache failure cannot bypass the RPM or budget checks.

Example pgvector query. Use typed bound parameters and a composite scope index. Start with exact vector search on the filtered set for predictable correctness. Measure before adding approximate search.

```sql
SELECT id, answer, 1 - (embedding <=> $1::vector) AS similarity
FROM semantic_cache
WHERE team_id = $2
  AND scope_hash = $3
  AND slot_hash = $4
  AND expires_at > CURRENT_TIMESTAMP
ORDER BY embedding <=> $1::vector
LIMIT 2;
```

| Seed question | Follow-up | Expected result |
| --- | --- | --- |
| How long does a refund take? | How long will a refund take? | Eligible paraphrase. Demonstrate a measured hit on the selected calibration set. |
| Can I cancel a delivered order? | Can I cancel an undelivered order? | Miss or bypass because order state changed. |
| Is the refund window 7 days? | Is the refund window 30 days? | Miss or bypass because the quantity changed. |
| Can I get a refund? | When will I get a refund? | Miss if eligibility and timing are distinct intents. |
| Where is order TM-1042? | Where is order TM-1043? | Bypass both because the answer is order-specific. |
| Same FAQ, team A | Same FAQ, team B | No cross-team hit, including identical vectors. |
| Same FAQ, version 1 | Same FAQ after promotion or expiry | Miss, even when wording matches exactly. |

Track `hits / (hits + misses)`, eligible request count, bypass reasons, similarity distribution and false positives on a labeled test set. Report an empty denominator as **no eligible requests**. Maintain a held-out set for the final report. Publish the actual threshold and examples that justified it. Never tune for maximum hit rate alone.

## Guardrails

### M5 · Privacy before outbound calls and logs

Disable request and response body logging across the edge, framework, HTTP client, tracing SDK and error reporter. Configure structured logs with allowed fields. Replace default validation errors that echo input. Do not persist bearer tokens, order details, raw prompts from chats, tool argument strings, provider payloads, provider error bodies or model answers in traces. Registry templates and curated synthetic datasets have separate controlled storage.

Run the same sanitizer on every outbound path including fallback, schema repair, embeddings, evals and shadow traffic. Inspect user text, text parts, instructions, rendered variables, tool descriptions and examples, parsed argument string values, tool results and any allowed metadata. Accept only supported fields. Preserve protocol IDs and JSON structure. Reject unexpected sensitive content in structured identifiers that cannot be safely rewritten.

| Type | Detection guidance | Synthetic test input | Safe value |
| --- | --- | --- | --- |
| Phone | Indian 10-digit mobile numbers, optional `+91`, spaces, dashes and parentheses. Add international patterns with context. | `+91 98765 43210` | `[PHONE_1]` |
| Email | Case-insensitive local part, plus tags and subdomains | `buyer+demo@example.test` | `[EMAIL_1]` |
| Aadhaar-like number | 12 digits with optional grouping and separators. Check before shorter phone matches. | `2345 6789 0123` | `[AADHAAR_1]` |
| PAN-like identifier | Five letters, four digits and a final letter, case-insensitive boundaries | `ABCDE1234F` | `[PAN_1]` |
| Hindi or mixed text | Normalize Unicode decimal digits including Devanagari and recognize Hindi context words | `मेरा फोन नंबर ९८७६५ ४३२१० है` | `मेरा फोन नंबर [PHONE_1] है` |

Use these solely as synthetic pattern fixtures. Pattern detection does not verify that a government ID is valid. Resolve overlapping spans deterministically. Scan adjacent text parts together so splitting a phone number across parts cannot evade detection. Sanitize any model-generated content reused in follow-up calls. Keep repeated placeholders consistent only within one request. Do not log the replacement map. Limit matching time and test false positives such as order IDs and dates.

**Blocked topics** — Enforce team-supplied topics even when absent from a predefined catalog. Normalize case, Unicode, whitespace, punctuation and common separators. Match whole terms and multiword phrases with sensible boundaries. Add explicit aliases for seeded topics. Evaluate original input privately and rendered, normalized text before any provider or cache access. On a match, return `400 topic_blocked`, record a safe policy ID, and verify zero outbound calls. Explain the limitations of lexical matching. Treat policy text as data.

### JSON Schema output and one repair

Support OpenAI's `response_format.type = "json_schema"` structure. Accept `json_object` for syntax-only object validation. Use a bounded local validator with remote references disabled. Validate the schema itself before calling a provider. Use native structured output when the selected provider supports it, and enforce the final schema locally for both providers.

```json
{
  "model": "auto",
  "messages": [{"role": "user", "content": "Classify this request. My paid order was cancelled."}],
  "response_format": {
    "type": "json_schema",
    "json_schema": {
      "name": "refund_decision",
      "strict": true,
      "schema": {
        "type": "object",
        "properties": {"decision": {"type": "string", "enum": ["review", "deny", "eligible"]}},
        "required": ["decision"],
        "additionalProperties": false
      }
    }
  }
}
```

- Parse exactly one JSON value. Validate all required fields, enums, types and additional-property rules. Do not coerce a bad response into a pass.
- After the first invalid output, make **one** separately metered repair call within the remaining budget and deadline. Supply the safe schema, bounded sanitized candidate as data and safe validation paths. Disable tools, cache, nested repair and automatic retries on this repair call.
- On success return valid JSON in `message.content`. On second validation failure return `502 schema_validation_failed`. A local budget denial still returns 429. Never repair a content-policy refusal into an answer.
- For `stream: true` plus a schema, buffer and validate the entire candidate before sending any content. Then emit valid SSE and document the first-token delay. Plain text and ordinary tool streaming stay incremental.
- Use simulator scenarios `valid`, `invalid → valid`, `invalid → invalid` and `invalid → budget denied`. Assert actual outbound counts of 1, 2, 2 and 1, respectively. Keep each attempt and its usage linked to the same trace.

## Prompts and evals

### M6 · Registry

Give each prompt a team-scoped slug and immutable versions. Each version stores role-separated template text, a variable schema, author, creation time, change note and checksum. Keep a transactional active-version pointer per environment. Never edit a released version in place.

- Allow simple named substitutions such as `{{customer_message}}`. Use a strict non-executable renderer. Do not evaluate expressions, invoke functions or resolve arbitrary attributes. Validate missing, extra, wrong-type and oversized variables. Never interpret a variable value as another template.
- Separate trusted instructions from user variables. Bind a prompt to a route. Resolve the active version once per request and record its ID. For a multi-turn refund session pin the version at session start to avoid changing the instructions halfway through a refund.
- Offer a Tomato extension through an authenticated prompt invocation endpoint or an SDK `extra_body` field. Keep standard `messages` requests working without it. If using `extra_body`, document the wire form below. Authorize any explicit version and keep pinned eval calls internal.
- Promotions and rollbacks update the pointer and revision atomically, audit the actor and invalidate dependent caches. Use a transactionally read active pointer or a verified invalidation mechanism across replicas. The next new invocation must see the new version without a redeploy.

```json
{
  "model": "auto",
  "messages": [{"role": "user", "content": "My order never arrived."}],
  "tomato_prompt": {
    "slug": "support-triage",
    "variables": {"market": "IN"}
  }
}
```

Here the registry supplies a system instruction with `{{market}}`. The caller supplies the user's message. Avoid including that message twice. Do not forward the extension to providers.

### Reproducible 2 × 2 evaluation

Create a separate, synthetic classification task for a clean accuracy measurement. Example versions for `support-triage` follow.

> **v1** — Classify the customer message for market {{market}}. Return one label from refund, delivery or other.

> **v2** — Classify the customer message for market {{market}}. A request to return money or reverse a charge is refund. A question about arrival or tracking is delivery. When both occur, an explicit request for money back takes priority. Otherwise use other. Return only the lowercase label.

| Example input | Gold label |
| --- | --- |
| Please give me my money back for the cancelled order. | `refund` |
| When will my lunch arrive? | `delivery` |
| My food is late. I want my money back. | `refund` |
| My order was late, but I do not want a refund. Where is it? | `delivery` |
| How do I update my saved address? | `other` |

Seed at least 20 reviewed synthetic examples with stable IDs, expected labels and an immutable dataset revision. Include ambiguity, negation, mixed intent and irrelevant requests. Keep a held-out subset. Do not send gold labels to the models.

1. Admin picks a dataset snapshot, v1, v2 and two actual model IDs from different providers. The API returns `202` and a run ID immediately. Show estimated call count and cost before starting.
2. Worker claims durable jobs with a lease, bounded concurrency and idempotent case keys. Run every case in every cell, giving `4 × N` primary generations. Use identical input and comparable supported sampling settings. Randomize case order reproducibly and record the seed.
3. Send each request through the gateway using scoped job credentials. Disable semantic caching, shadowing and A/B assignment. Pin exactly one model per cell. If it fails, record that failure in the cell. Never score a fallback model as the requested one.
4. Normalize by trimming whitespace and lowercasing. Require an exact allowed label. Count malformed, failed and timed-out outputs as incorrect for primary accuracy. Also show completion rate. Store per-case actual model, prompt version, latency, cost, result and trace ID.
5. Report accuracy, successes, failures, p50/p95 latency, total tokens, total ₹ and ₹ per correct case. Use an em dash for zero denominators. For truncated runs label partial results. Reconcile rollups against the ledger and compare v2 minus v1 by model.
6. Show the cases that changed from wrong to right and right to wrong. The admin chooses whether to promote. Do not auto-promote from a tiny sample or assume v2 wins.

| Prompt version | Target model | Correct / N | Accuracy | Failures | p50 / p95 ms | Total ₹ |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| v1 | OpenAI model | — | — | — | — | — |
| v2 | OpenAI model | — | — | — | — | — |
| v1 | Anthropic model | — | — | — | — | — |
| v2 | Anthropic model | — | — | — | — | — |

Populate this table in the reviewer README from an actual exported run. Save a sanitized JSON or CSV export with model IDs, dataset checksum, version checksums, timing boundaries and run date.

## Tracing and dashboard

### M7 · Asynchronous delivery

Generate one logical trace per gateway request, including denials, cache hits and disconnected streams. Attach all provider attempts as children. For invalid credentials leave the team unknown. Persist only bounded, sanitized metadata.

| Group | Fields |
| --- | --- |
| Identity | Request and trace IDs, internal team/key IDs, start time in UTC, route, policy revision, prompt slug/version, optional agent session ID or eval run ID |
| Routing | Model alias or `unknown`, eligible candidates, actual provider and model, breaker state, chaos target, fallback boolean and reason |
| Performance | Total latency, first content, provider wait, local overhead, streaming flag, outcome, status and sanitized error code |
| Usage | Input, output, total, charge status, price version, cost in ₹, all attempts and repair count |
| Safety and cache | Counts by redaction type, blocked policy ID, hit/miss/bypass, similarity if available, schema result and bypass reason |

1. Offer the final trace via `put_nowait` to a bounded in-process queue. No awaited Redis publish or trace SQL write inside request handling, including error and cancellation paths.
2. An independent publisher uses Redis Streams `XADD`. The consumer group reads with `XREADGROUP`, writes a batch transaction, deduplicates by request ID and attempt ID and calls `XACK` only after commit. Recover abandoned pending entries with `XAUTOCLAIM`. Dead-letter repeated failures with safe reasons.
3. Bound memory, expose backlog, lag, retries and drop counts. Flush with a bounded shutdown interval. A full buffer or process crash can lose telemetry. Alert visibly, reconcile missing paid traces from the durable ledger where possible and label incomplete records. Never claim lossless delivery from an in-memory offer.
4. Give trace consumption its own DB pool. Prove an unavailable **trace destination** does not delay chat by stalling the publisher or consumer independently of the rate-limit Redis path. Confirm recovery and deduplication after restart.

### Dashboard definitions

- Compute request p50 and p95 from individual durations, for example using `percentile_cont` over the filtered time range. Measure time to first useful content separately from full stream duration. Show sample counts and exclude unfinished observations from successful latency percentiles.
- Show error rate as failed requests divided by finalized requests for the selected window. Separate upstream failures recovered by fallback, 4xx policy denials, terminal 5xx and client disconnects. A successful fallback is one successful request.
- Use the settled ledger for spend by team and model. Display current holds and unresolved charges separately. Trace loss must not erase spend. Avoid multiplying charges when joining one request to several attempts.
- Add cache hit rate, fallback rate, RPM denials, budget utilization, circuit health, trace lag and last update. Filter by time, team, route, provider, status and prompt version. Link a selected point to the matching trace list.

## Refund agent

### M8 · A real tool loop over mock orders

The reference application is a backend service using an OpenAI client with `base_url=INTERNAL_GATEWAY_URL` and its own scoped Tomato key. It has **no provider credentials**. Deny outbound model-provider network access from this service. Store synthetic orders separately from administrative data.

Adopt the following **demo business rules** because the brief does not prescribe a refund policy. A paid, cancelled, undelivered order can receive one full mock refund. Delivered orders need human review. Unpaid or already refunded orders cannot receive another refund. Any write requires explicit user confirmation tied to that order and amount. No real payment integration.

| Mock order | Owner | Amount | State | Expected behavior |
| --- | --- | ---: | --- | --- |
| TM-1042 | demo-A | ₹349 | Paid, cancelled, never delivered | Confirm once and record one ₹349 mock refund |
| TM-1043 | demo-A | ₹499 | Paid, delivered | Offer human review without issuing a refund |
| TM-1044 | demo-A | ₹199 | Already refunded | Return the existing result with no new refund |
| TM-1045 | demo-B | ₹799 | Paid, cancelled | A request from demo-A cannot read or refund it |
| TM-1046 | demo-A | ₹249 | Unpaid, cancelled | Explain that no payment was captured |

| Tool | Model-provided arguments | Server-side enforcement |
| --- | --- | --- |
| `get_order` | `order_id` | Bind customer identity to the authenticated session. Select only authorized fields. |
| `check_refund_eligibility` | `order_id` | Load fresh order state. Return a deterministic reason and amount from trusted data. |
| `issue_refund` | `order_id` | Recheck authorization, server-held confirmation and eligibility within a transaction. Derive amount and idempotency key on the server. |
| `create_support_ticket` | `order_id` and enumerated `reason` | Optional escalation with bounded input and duplicate prevention. |

**Agent loop**

1. Start a session as demo-A, choose the approved refund prompt version and send the user's request plus allowed tools to the gateway. Limit an interaction to six model turns, a finite tool-call count and a total deadline.
2. Use the actual returned tool names and arguments. Validate them and reject unknown tools. Execute order lookup, then the eligibility check. Return structured results with matching tool call IDs. Treat order notes and user text as untrusted data.
3. If eligible, display the exact amount and wait for a real confirmation action. Store a short-lived confirmation bound to the session, customer, order, amount and current order version. Text from a model claiming approval cannot create it.
4. On confirmation, permit the write tool. Lock the order, derive the amount, consume confirmation and insert the refund with a unique full-refund constraint per order. Return the same receipt on safe retries. Recheck ownership and prior refund state for every write.
5. Send the tool result through the gateway and display the final answer with the actual receipt. If generation fails after the DB commit, show the authoritative receipt and recover without executing the refund again. Never let free-form model text invent a successful write.
6. Link all turns with a server-created session ID. Show each provider, model, tool, duration, redaction count, cost and trace ID. Keep sensitive arguments off the timeline.

**Signature demo** — Enter “My cancelled order TM-1042 was charged. Please refund it. My phone is +91 98765 43210.” Force a failure of the preferred provider on one gateway request using the enabled demo control. Check the alternate provider, the redaction count and the confirmation step. Confirm once, retry the same action, and query the mock database. Show one ₹349 refund and linked traces. Repeat with TM-1043 for the review path.

## Administration

### G1 · Operator experience

Build a compact, responsive internal console with a persistent navigation rail on desktop, a mobile menu, a team selector, a time-range picker and a clear Live or Simulated environment indicator. Use neutral backgrounds, dark readable text, tabular numbers and tomato-red accents sparingly. Give status chips text and icons. Use keyboard-accessible forms, visible focus, labelled charts and table alternatives. Avoid decorative dashboards with hardcoded totals.

| Screen | Working actions and useful details |
| --- | --- |
| Overview | p50, p95, error rate, ₹ spend, cache hit rate, trend and spend by team. Click through to evidence. |
| Teams and keys | Create a team, set budgets, issue and revoke keys, rotate a key, reveal once, show last-use time and masked prefix. |
| Routing and safety | Choose policy per route, order providers, inspect breaker state, configure topics, cache threshold and TTL. Show the active revision. |
| Prompts | Create a version, validate variables, compare versions, preview safe rendering, promote and roll back. |
| Evaluations | Select dataset and models, see estimated calls, start and track jobs, compare four cells and inspect regressions. |
| Traces | Search by request ID. Expand a row into an ordered timeline of guardrails, cache, attempts, usage and final outcome. |
| Refund lab | Switch between synthetic customers, try preset cases, approve a mock refund, view receipt and open linked traces. |

Show loading, empty, retry, permission-denied and stale-data states. Require explicit confirmation for key revocation and promotion. Test at 360, 768 and 1440 pixels. Keep tables readable on small displays. Never place provider secrets or administrative credentials in frontend JavaScript.

### Suggested control API

Admin routes require authenticated sessions and role checks. Scope reads and writes by team membership. A chat key cannot invoke an admin action. The two evaluator hooks are a distinct surface.

| Routes | Operations |
| --- | --- |
| `GET /api/admin/teams`, `POST /api/admin/teams`, `PATCH /api/admin/teams/{id}` | List, create and update budgets and controls |
| `POST /api/admin/teams/{id}/keys`, `DELETE /api/admin/keys/{id}` | Issue and immediately revoke a key |
| `PUT /api/admin/teams/{id}/routes/{route}` | Validate provider capabilities and activate a new policy revision |
| `POST /api/admin/prompts`, `POST /api/admin/prompts/{id}/versions` | Create a registry entry or append a version |
| `POST /api/admin/prompts/{id}/promote` | Atomically switch to a specified immutable version with an audit entry |
| `POST /api/admin/datasets`, `POST /api/admin/evals`, `GET /api/admin/evals/{id}` | Create a dataset snapshot, enqueue a comparison and read progress or results |
| `GET /api/admin/metrics`, `GET /api/admin/traces`, `GET /api/admin/traces/{id}` | Filter aggregates, paginate traces and retrieve allowed detail |
| `POST /api/agent/sessions`, `POST /api/agent/sessions/{id}/messages`, `POST /api/agent/sessions/{id}/confirm` | Authenticated demo operations bound to the current customer session |

### Database design

Use migrations, UTC timestamps, foreign keys and database-enforced uniqueness. Use a shared repository layer that requires explicit team scope. For tenant-owned references enforce matching team IDs using composite foreign keys or equivalent database constraints. Test isolation with direct IDs as well as list endpoints.

| Tables | Required keys and invariants |
| --- | --- |
| `teams`, `api_keys`, `memberships` | Key ID, unique keyed digest, masked prefix, expiry, revocation, RPM and team ID. Store no recoverable chat key in admin tables. |
| `routes`, `policy_versions`, `model_prices` | Unique revision per route, immutable price rows, allowed provider/model pairs and active pointer |
| `budget_periods`, `reservations`, `usage_ledger` | Unique team-period counter, unique attempt reservation, idempotent settlement and auditable adjustments |
| `semantic_cache` | Scope and slot hashes, team ID, `vector(384)`, sanitized answer, source model, expiry and revision. Index team, scope and expiry. |
| `prompts`, `prompt_versions`, `prompt_bindings` | Unique team/slug, unique version number per prompt, environment pointer and verified ownership |
| `datasets`, `dataset_cases`, `eval_runs`, `eval_results` | Immutable input snapshot and unique run/version/model/case result. Track leases and progress. |
| `traces`, `trace_attempts` | Unique request ID and child attempt IDs. Index team/time, status/time, provider/time and session ID. Define retention. |
| `orders`, `refunds`, `confirmations` | Synthetic customer scope, integer paise amounts, order version, confirmation expiry and one full refund per order |
| `audit_events` | Actor, action, target, timestamp, safe before/after revision IDs. Never store secret values. |

Seed 40 clearly named synthetic teams to demonstrate dashboard scale. Most can have zero usage. Generate chart activity via real gateway requests or clearly labeled simulator traffic. Keep grading teams and their quotas isolated. Provide an idempotent reset command restricted to synthetic demo orders and local test environments.

## Executable smoke test

Save the block below as `scripts/evaluator_smoke.py`. It uses only the Python standard library. It creates disposable teams and sends a small number of potentially billable chat requests. Run against the local simulator first and then against the authorized grading deployment. It checks the public contract and the diagnostic headers specified in this design. It cannot establish that a provider is real by itself.

```python
import json
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

base = sys.argv[1].rstrip("/")
chat = "/v1/chat/completions"


def call(path, body=None, key=None, chaos=None, expect=200):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    if chaos:
        headers["X-Tomato-Chaos"] = "fail-provider=" + chaos
    req = Request(base + path, data=data, headers=headers)
    try:
        res = urlopen(req, timeout=60)
    except HTTPError as err:
        res = err
    with res:
        assert res.status == expect, (path, res.status, expect)
        if res.headers.get_content_type() == "text/event-stream":
            rows = [line[5:].strip() for line in res if line.startswith(b"data:")]
            assert rows and rows[-1] == b"[DONE]" and rows.count(b"[DONE]") == 1
            return [json.loads(row) for row in rows[:-1]], res.headers
        return json.load(res), res.headers


def team(**opts):
    result, _ = call("/api/eval/team", opts)
    assert set(result) == {"api_key"} and result["api_key"]
    return result["api_key"]


def prompt(model="auto", message="Reply with OK."):
    return {"model": model, "messages": [{"role": "user", "content": message}]}


info, _ = call("/api/eval/providers")
names = info["providers"]
assert set(info) == {"providers"} and len(set(names)) >= 2
key = team()
call(chat, prompt(), expect=401)
result, headers = call(chat, prompt(), key)
assert result["object"] == "chat.completion"
assert result["choices"][0]["message"]["content"]
assert headers["X-Request-Id"] and headers["X-Tomato-Provider"] in names

for name in names:
    body = prompt("unrecognized-model-test")
    body.update(stream=True, stream_options={"include_usage": True})
    events, h = call(chat, body, key, chaos=name)
    assert h["X-Tomato-Provider"] in names and h["X-Tomato-Provider"] != name
    assert h["X-Tomato-Cache"] == "bypass"
    assert all(e["object"] == "chat.completion.chunk" for e in events)
    choices = [c for e in events for c in e["choices"]]
    assert any(c["delta"].get("content") for c in choices)
    assert choices[-1]["finish_reason"] == "stop"
    assert events[-1]["choices"] == [] and events[-1]["usage"]["total_tokens"] > 0

limited = team(rpm=1)
call(chat, prompt(), limited)
error, _ = call(chat, prompt(), limited, expect=429)
assert error["error"]["code"] == "rpm_exceeded"
error, _ = call(chat, prompt(), team(budget_inr=0), expect=429)
assert error["error"]["code"] == "budget_exceeded"
blocked = team(blocked_topics=["gambling"])
error, _ = call(chat, prompt(message="Explain gambling."), blocked, expect=400)
assert error["error"]["code"] == "topic_blocked"
print("Public contract smoke checks passed for", ", ".join(names))
```

Run with assertions enabled. Extend the integration suite to POST with an empty body, rotate keys, test `stream: false` and exercise the official OpenAI SDK against `<base-url>/v1`. Use a provider spy and ledger queries to confirm side effects. HTTP status checks alone cannot prove a provider was skipped.

## Test matrix

Use pytest with async fixtures, real disposable PostgreSQL/pgvector and Redis services, HTTP-level provider simulators, a browser suite and a separately authorized live suite. Keep CI credentials out of untrusted pull requests. Use an injectable clock for TTLs, rolling limits and circuit tests.

| Suite | Cases to automate | Evidence of correctness |
| --- | --- | --- |
| Contract | Absent body, empty object, optional fields separately and together, invalid types, flag disabled, unknown model, bad key and revocation | Exact hook envelopes, correct status, immediately usable isolated key |
| M1 | JSON and SSE for each adapter, split UTF-8, fragmented tools, multiple calls, assistant null content, forced tool and follow-up | Official client reconstructs correct text and arguments. Both provider-native fixtures and live tests run. |
| M2 | Each policy selects expected model, unknown model routes, 429, 5xx, timeout, both down, half-open race, target primary and target secondary | Bounded attempts, no chaos leakage, one probe, valid success or clean terminal error |
| M3 | Parallel replicas, separate keys, month boundary, cache hits, priced cache input, repairs, cancellations, duplicate settlement | Exact counters and charge totals match fixture usage. No negative holds or duplicate billing. |
| M4 | Positive paraphrases, false friends, negation, team boundary, revision bump, TTL expiry and vector outage | Measured hit and miss outcomes. No cross-team or stale answers in tests. |
| M5 | Mixed PII in nested fields, provider error echo, malformed JSON, mixed case topics, schema repair, malicious template input | Inspect sanitized upstream capture, stdout, traces, queue and error responses. No raw fixture PII leaks. |
| M6 | Missing variables, concurrent promotion, rollback, four-cell run, failed cases, worker restart and cancellation | Revision sticks across replicas, retry is idempotent, scores and charges recompute correctly |
| M7 | Trace worker offline, broker delay, backlog recovery, duplicate delivery, disabled destination and percentile fixtures | Chat remains responsive. No duplicate rows. Backlog and loss are visible. |
| M8 | Eligible, delivered, unpaid, wrong customer, repeated confirmation, concurrent writes, forged approval and final model failure | Exactly one authorized refund. Other cases have zero unauthorized writes. |
| Admin | Missing admin session, wrong team, key replay, disabled account, CSRF, invalid form, keyboard-only navigation and narrow viewport | Authorization enforced server-side. Screens reflect actual API changes. |
| Live | Both providers individually, real stream, real tool execution, failover in both directions, 2 × 2 eval and refund loop | Sanitized request IDs, selected models, timestamps, usage and links to traces |
| Deployment | Public origin, HTTPS, no redirects on POST, correct proxy headers, timeouts, health and hook behavior | External smoke output and versioned deployment manifest |

CI should run lint, formatting, static types, migrations on an empty DB, unit tests, integration tests, frontend build and browser checks. Use pinned dependencies. Run live tests with explicit credentials and limits. A skipped live job must appear as skipped.

## Load test

### G2 · 50 concurrent streams with p95 gateway overhead below 50 ms

Implement a small async load driver that reads SSE incrementally and records first content, final marker and any errors. Use 50 simultaneous open streams, a barrier at start and enough upstream delay to verify actual overlap. Keep a high-enough dedicated test RPM limit and budget. Do not bypass the normal auth, rate, accounting or guardrail code.

1. Start a deterministic HTTP upstream that emits timed events, then repeat a smaller verification against real upstreams if authorized. Identify the upstream mode in every report. Test cache bypass for the main streaming benchmark.
2. Record four monotonic timestamps **inside the gateway** per simple single-attempt stream. Let `t0` be accepted request, `t1` be upstream dispatch after admission, `t2` be receipt of first usable upstream content and `t3` be the first corresponding downstream send. Instrument the actual send boundary.
3. Compute `first_content_overhead_ms = (t1 - t0) + (t3 - t2)` in milliseconds per request. This removes the observed upstream wait. For retried requests subtract the union of measured upstream waiting intervals and keep backoff and local work visible. Report retries separately.
4. Also measure full-stream overhead from admission to last send less non-overlapping awaited upstream I/O intervals. Retain local processing and downstream backpressure. Report client-observed first-content and end-to-end latencies separately. Never subtract one aggregate p95 from another.
5. Warm up, then target at least 500 measured streams across three or more repeatable runs. Verify peak active streams reached 50. Report successes, failures, disconnects, p50/p95/p99, throughput, CPU, memory and trace loss. Record hardware, region, network placement, worker count, payload, chunk timing, date and commit SHA.
6. Publish the raw sanitized samples, calculation script, percentile method and result table in the reviewer README. Show both overhead measures against the 50 ms threshold. If a measure misses, say so and profile it. Never drop slow successes or hide errors.

| Run | Upstream | Peak concurrent | Completed / attempted | First-content overhead p95 | Full-stream overhead p95 | Client p95 | Errors | Verdict |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Pending | Simulator | — | — | — | — | — | — | Unmeasured |
| Pending | Live, if authorized | — | — | — | — | — | — | Unmeasured |

If slow, inspect pool waits, lock duration, blocking tokenization, event-loop stalls, proxy buffering and accidental synchronous tracing. Measure again with the same workload and keep baseline and follow-up results.

## Extensions

### G3 · Shadow traffic

Sample a small, configurable fraction of eligible sanitized, non-sensitive, read-only requests into a bounded background queue. Use a separate, capped budget and a pinned candidate model through the gateway. Mark internal traffic with verified service identity and disable recursive shadowing. Exclude tools, agent writes, PII, evaluator chaos, cache hits, eval jobs and subjects without an approved policy. Never return a shadow answer to the customer.

Pair the primary and candidate by request ID. Compare exact label agreement where possible, schema validity, latency, incremental ₹ and failure rates. For open-ended text use a declared offline rubric and a reviewed sample. Distinguish agreement from accuracy. Display sample count and excluded cases. Drop excess shadow work before affecting primary traffic.

### Bonus · Suggested priority

1. **Hindi PII.** Extend digit normalization, spacing rules and contextual detection for mixed Hindi and English. Include positive and negative cases such as `मेरा आधार नंबर २३४५ ६७८९ ०१२३ है` and `मेरा ऑर्डर TM-1042 है`. Verify sanitized upstream and log captures. Document that digit coverage alone does not provide complete Hindi entity detection.
2. **A/B routing.** Use a stable keyed assignment from team, experiment and opaque session identifier. Pin the variant for the session. Record assigned and actually served variants separately when fallback occurs. Compare completion rate, task success, latency and ₹ per successful task with sample counts and uncertainty. Include a one-click stop and a test that a session never flips variants.
3. **Read-only MCP server.** Implement a scoped tool such as `get_top_spending_teams(date, timezone, limit)` over the control API. For “Which team spent the most yesterday?” compute yesterday's local midnight boundaries in the requested timezone, defaulting to `Asia/Kolkata`, convert to a half-open UTC range and sum settled INR charges. Enforce team permissions, use bound parameters, cap results and return the date range, currency, team and amount. No arbitrary SQL, secrets or raw chat access. Verify a midnight boundary and a tie with known ledger rows.

## Deployment

### Release checklist

- [ ] Record the actual brief unlock timestamp with timezone and the new public repository creation timestamp. Confirm it is visible without signing in. Verify the selected commit and its CI runs. Never backdate work.
- [ ] Use a host that supports persistent HTTP streaming, independent background workers, private networking, PostgreSQL with pgvector and Redis. A single VM running Compose behind TLS is a reasonable initial deployment. Keep persistent data off ephemeral application filesystems.
- [ ] Use environment-specific secrets. Scan both working tree and history for credentials before publishing. Rotate any exposed credential. Restrict CORS, protect cookie-authenticated writes against CSRF, use secure session cookies, verify team ownership on every operation and put administrative routes behind authentication.
- [ ] Keep provider URLs server-configured and allowlisted. Do not accept an upstream URL from the client. Use prepared SQL, bounded payloads, schema size limits and timeouts. Never use real customer data. Avoid copying secrets into exported browser network captures.
- [ ] Run migrations and seed routines. Check revocation, data isolation, trace worker health and recovery. Back up persistent data before risky migrations. Document application rollback and schema compatibility.
- [ ] Set `PROVIDER_MODE=live` and connect two real providers. Run both model probes and a live tool round trip. Ensure the web client, refund service and eval worker cannot contact providers directly.
- [ ] Enable `TOMATO_EVAL_HOOKS=true` on the grading deployment. Verify both hooks externally and repeat the exact chaos header in both directions. Keep test-team quotas, expiry, alerts, spend ceiling and emergency disablement operational. Disable public hooks after grading and revoke temporary keys.
- [ ] Test plain HTTP clients and the official SDK through the real proxy. Confirm first content arrives incrementally, POST bodies survive routing, headers are preserved and timeouts allow long streams.
- [ ] Save sanitized logs, test summaries, live trace IDs, eval exports, screenshots, load data and exact commands. Remove secrets and synthetic PII strings from screenshots of operational logs. Document remaining limitations honestly.

### Evidence to place in the public repository

| File | Required contents |
| --- | --- |
| `README.md` | Live URLs, short demo path, architecture, install, config, API examples, exact hooks, measured performance, eval results, test commands, supported features and limitations |
| `docs/acceptance.md` | Each scored requirement mapped to code, checks and evidence, with explicit pending items |
| `docs/decisions.md` | Why these adapters, cache constraints, accounting semantics, breaker settings and trace durability choices were selected |
| `docs/operations.md` | Health checks, deployment, migrations, backup, rollback, secret rotation, trace backlog recovery, cost protection and hook shutdown |
| `artifacts/live/` | Sanitized provider proof, both chaos directions, tool results, refund receipt and trace timeline |
| `artifacts/evals/` | Dataset checksum, chosen models, prompt versions, per-case outcomes, four-cell summary and promotion evidence |
| `artifacts/load/` | Raw sanitized timing data, calculation script, exact command, run environment and measured verdict |
| `artifacts/ui/` | Desktop and mobile screenshots of real dashboard, policy editor, prompt diff, trace detail and refund demo |

Every result should include the commit, environment, date and whether providers were real or simulated. Do not publish credentials to make the demo convenient. Provide reviewer access through a restricted demo role or an authorized private handoff.

## Walkthrough

### Five-minute demonstration plan

| Time | Action | What to explain |
| --- | --- | --- |
| 0:00–0:40 | Show the dashboard and create a test team | Team-scoped key, limits, active policy and the compatible endpoint |
| 0:40–1:25 | Stream a normal answer, then fail the preferred provider | Show actual fallback provider and why one request did not trip the global breaker |
| 1:25–2:00 | Ask an FAQ twice with changed wording, then change a critical slot | Show similarity, a safe hit, a deliberate miss and zero new usage on the hit |
| 2:00–2:35 | Try a blocked topic and a synthetic phone number | Show no provider call for the denial and only redaction counts in traces |
| 2:35–3:20 | Open a completed 2 × 2 evaluation and promote a version | Compare cost and accuracy. Start a new request and show the updated version in its trace. |
| 3:20–4:30 | Run the refund scenario and repeat confirmation | Show model tool calls, server-enforced eligibility, one receipt and correlated traces |
| 4:30–5:00 | Show the load results, trace backlog and actual limitations | Explain measured overhead, uncertainty and what would need to change at higher load |

Prepare the dataset run before the demo and disclose that it was run earlier. Keep a recorded fallback demo available if an upstream is unavailable. Label recordings and live operations clearly.

### Four interview questions

**Where does the hot path end?**

Point to the actual request handler. Explain which checks must complete to authorize and price the call, when the first SSE event goes out, and how usage is finalized. The handler makes a non-blocking offer of sanitized metadata. Trace delivery, writes, reporting, evaluation and shadow calls happen independently. Demonstrate this by pausing the trace consumer.

**How does the circuit breaker open and close?**

Show the five-failures-in-30-seconds test, shared open state, cooldown, exclusive probe and recovery on success. Explain why an injected failure affects only its request. Contrast a real upstream 429 with a team's local RPM denial using separate trace codes.

**How do you prevent the cache from serving a wrong answer?**

Show an approved FAQ paraphrase and a dangerous near-match. Start with team and configuration scope, then check meaning-critical slots and similarity. Mention expiry, version invalidation, sensitive-request exclusions and the measured negative set. Similarity alone cannot guarantee correctness. When uncertain, request a fresh answer.

**What breaks first at 10× traffic?**

Present a hypothesis supported by measurements. If one team is hot, budget-row contention may dominate. If many teams ask cacheable FAQs, embedding CPU or vector lookup may saturate. With long streams, connection pools, provider quotas or client backpressure may dominate. Check pool wait, row-lock time, queue depth, CPU, open streams, upstream 429s and event-loop lag. Scale stateless gateways and workers independently, bound concurrency, batch embeddings and move reporting off the primary DB when justified. Preserve shared budget enforcement. Show a measured bottleneck if you have one and label projections as hypotheses.

## Technical references

Check model-specific support, usage fields and pricing again when implementing. These references describe the upstream protocols. The Tomato test paths and scoring rules come from the assignment.

- [OpenAI Chat Completions API](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create/) · [Function calling](https://developers.openai.com/api/docs/guides/function-calling) · [Usage and prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching) · [Pricing](https://developers.openai.com/api/docs/pricing)
- [Anthropic Messages API](https://platform.claude.com/docs/en/api/messages/create) · [Streaming events](https://platform.claude.com/docs/en/build-with-claude/streaming) · [Tool results](https://platform.claude.com/docs/en/agents-and-tools/tool-use/handle-tool-calls) · [Cache accounting](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) · [Pricing](https://platform.claude.com/docs/en/about-claude/pricing)
- [PostgreSQL row locks](https://www.postgresql.org/docs/current/explicit-locking.html) · [pgvector cosine search](https://github.com/pgvector/pgvector) · [Embedding model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)
- [Redis Streams](https://redis.io/docs/latest/develop/data-types/streams/) · [Recovering pending entries](https://redis.io/docs/latest/commands/xautoclaim/) · [OWASP logging guidance](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html) · [MCP server guide](https://modelcontextprotocol.io/docs/develop/build-server)

## Final response expected from Antigravity

Provide a compact handoff with the public repository and deployed URLs if available, the verified commit, local run instructions, live provider names and models, M1–M8 status, G1–G3 and bonus status, test outcomes, measured overhead, the four eval cells, a sample refund trace ID, known limitations and outstanding blockers. State exactly what was executed. If a credential or deployment permission is missing, name the required configuration and the exact verification command still pending.

**Completion rule** — A reviewer should be able to create a team, call the gateway, cause an outage, inspect the resulting trace, compare prompt versions and resolve a mock refund using only the public README and the authorized deployment. Keep every unverified claim visibly pending.
