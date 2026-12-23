# Operations Runbook

## Health Endpoints
- `GET /health/live` — Liveness probe (no DB or provider call).
- `GET /health/ready` — Readiness probe on the edge/gateway: `provider_mode`, configured providers, disclosure flags, eval hook state, trace pipeline destination/backlog/dropped/persisted counts, rate limiter backend/health, embedding backend status and circuit breaker states.

## Local Startup (zero-Docker, fully exercised here)
```bash
.venv/Scripts/python.exe scripts/bootstrap.py --mode simulator --enable-eval-hooks
.venv/Scripts/python.exe -m uvicorn services.simulator.app:app --host 127.0.0.1 --port 8005
.venv/Scripts/python.exe -m uvicorn services.edge.app:app --host 127.0.0.1 --port 8080
```
Default local admin password: tomato-admin-localoverride via `ADMIN_BOOTSTRAP_PASSWORD` in `.env`).

## Docker Compose Startup (PostgreSQL + pgvector + Redis + Caddy + workers)
> Status: configuration is complete and YAML-valid, but **not runtime-verified** in this environment because Docker is not installed. The PostgreSQL adapter (`packages/storage/db.py`), pgvector store (`packages/storage/vector_store.py`), Redis rate limiter (`services/gateway/limits.py`) and Redis Streams trace pipeline/worker are implemented behind the same interfaces.

```bash
python scripts/bootstrap.py --mode simulator --enable-eval-hooks
docker compose up --build -d
docker compose run --rm ops python -m scripts.ops migrate
docker compose run --rm ops python -m scripts.ops seed
docker compose run --rm ops python -m scripts.ops check-ready
python scripts/evaluator_smoke.py http://localhost:8080
```
Services: `postgres` (pgvector/pgvector:pg16, migration mounted at `/docker-entrypoint-initdb.d`), `redis`, `simulator`, `gateway` (only service receiving provider credentials), `control`, `refund_agent`, `trace_worker` (XREADGROUP + XACK + XAUTOCLAIM + DLQ), `eval_worker` (durable job lease), `admin` (built React dist), `edge` (Caddy on :8080 with SSE flush), `ops` (migrate/seed/reset-orders/check-ready/test/test-live/test-ui).

The multi-stage `Dockerfile` builds the admin console with Node 22 and installs `requirements.txt` + `requirements-prod.txt` (psycopg, redis, pgvector, fastembed) in the Python 3.12 runtime.

## Switching to Live Providers
1. Set `PROVIDER_MODE=live`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` in `.env` (never commit).
2. Verify `config/models.json` live entries: actual accessible model IDs, feature flags, context/output limits, dated source URL and pricing; set a dated `USD_INR`.
3. Run `.venv/Scripts/python.exe -m scripts.ops check-ready --require-live`.
4. Run `.venv/Scripts/python.exe -m pytest tests/test_live_providers.py -m live` and `python scripts/evaluator_smoke.py http://localhost:8080`.

## Evaluator Hook Safety
- `TOMATO_EVAL_HOOKS=true` enables `POST /api/eval/team`, `GET /api/eval/providers`, and `X-Tomato-Chaos`.
- When `TOMATO_EVAL_HOOKS=false` (default in `.env.example`) both hook routes return 404 and the chaos header has no effect.
- Eval teams expire after `EVAL_TEAM_TTL_HOURS`; global eval spend cap is `EVAL_GLOBAL_BUDGET_INR`.
- Disable hooks and revoke temporary keys immediately after the grading window.

## PostgreSQL / Redis Notes
- `STORAGE_BACKEND=postgres` requires `DATABASE_URL`; startup applies `db/migrations/001_postgres_pgvector.sql` idempotently.
- SQLite-dialect statements used by the repository (`?` placeholders, `INSERT OR IGNORE`) are translated by `translate_postgres_sql()`.
- Budget admission uses a conditional atomic UPDATE (`spent + held + hold <= cap`) so concurrent replicas cannot overspend; settlement is idempotent per `attempt_id`.
- When `REDIS_BACKEND=redis`, RPM uses one Lua sorted-set script with Redis server time and fails closed with 503 if Redis is unavailable. Trace events are published to stream `tomato:traces`; the worker persists batches and ACKs only after commit.
- **Unverified risk**: the psycopg adapter, pgvector SQL and Redis worker path have only static checks here. Exercise them on a Docker host and rerun the concurrency + load tests before production use.

## Load and Telemetry
- Hot path offers sanitized traces through a bounded `put_nowait` queue; trace destination stalls never await inside chat handling.
- Tune `TRACE_BUFFER_SIZE`, `TRACE_BATCH_SIZE`, `SHADOW_ENABLED`, `SHADOW_SAMPLE_RATE`.
- G2 benchmark: see `README.md` and `artifacts/load/`. Local SQLite baseline p95 first-content overhead is 76–87 ms (MISS vs 50 ms) across 3×500 streams at 50 concurrency with 0 errors; profile and re-measure on PostgreSQL + Redis before claiming the threshold.

## Backup / Rollback / Incident Basics
- Persistent data: Postgres volume `pgdata` (Compose) or `data/tomato.db` (local, ignored by git). Back up before migrations.
- App rollback: redeploy previous image/commit; migrations are additive `IF NOT EXISTS` and compatible with the prior schema.
- Reset synthetic demo orders only: `.venv/Scripts/python.exe -m scripts.ops reset-orders` (local/demo only; never real customer data).
- Secret rotation: regenerate `KEY_HASH_PEPPER` invalidates existing chat keys (re-issue); rotate `ADMIN_SESSION_SECRET` invalidates admin sessions; rotate provider keys in the gateway environment only.
- Trace backlog recovery: trace worker uses `XAUTOCLAIM` for idle pending entries and dead-letters after repeated failures; check `/health/ready` telemetry fields and `artifacts` evidence.
- Cost protection: `EVAL_GLOBAL_BUDGET_INR`, team `budget_inr=0` blocks paid dispatch, token/INR reservations release on definitively unbilled attempts, unknown stream usage becomes a provisional hold for reconciliation.
