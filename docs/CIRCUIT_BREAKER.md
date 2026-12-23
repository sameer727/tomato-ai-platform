# Circuit Breaker & Routing Resilience

Implementation: `services/gateway/breaker.py`, `services/gateway/routing.py`, `services/gateway/app.py`.
Evidence: `artifacts/evidence/routing/breaker_and_routing.json`.

## Configuration defaults

| Environment variable | Default | Purpose |
| --- | ---: | --- |
| `BREAKER_FAILURE_THRESHOLD` | `5` | Qualifying retryable failures inside rolling window before opening |
| `BREAKER_WINDOW_SECONDS` | `30` | Rolling failure-counting window |
| `BREAKER_OPEN_SECONDS` | `30` | Cooldown duration while rejecting calls to the open candidate |
| `probe_lease_seconds` | `15` | Exclusive half-open probe lease duration (`CircuitBreaker`) |
| `REQUEST_DEADLINE_MS` | `45000` | End-to-end request deadline across retries and fallback |
| `FIRST_EVENT_TIMEOUT_MS` | `8000` | Streaming first-content deadline before pre-header failover |
| `STREAM_IDLE_TIMEOUT_MS` | `12000` | Per-chunk streaming idle timeout |

## State machine

```mermaid
stateDiagram-v2
    [*] --> closed
    closed --> open: 5 failures in 30s window
    open --> half_open: cooldown elapsed (30s)
    half_open --> closed: exclusive probe succeeds
    half_open --> open: exclusive probe fails / lease expires
```

- Keys are scoped per `provider:upstream_model` so an OpenAI incident does not open Anthropic's circuit.
- During `half_open`, exactly one request receives a unique `probe_token` lease; concurrent requests continue onto healthy fallback providers.
- Stale tokens cannot close or reopen a newer generation.
- `X-Tomato-Chaos: fail-provider=<name>` is a **request-local pre-dispatch exclusion**: zero upstream I/O, zero INR cost, and **never** calls `record_failure()` or poisons the breaker.
- Streaming failover happens strictly **before** client-visible content is yielded, preventing duplicate or concatenated provider responses.

## Known limitation

Breaker state is currently **in-process per worker**. Across multi-replica deployments, moving breaker state into Redis (`SET/INCR` with TTL + Lua probe lease) is a planned scaling improvement.
