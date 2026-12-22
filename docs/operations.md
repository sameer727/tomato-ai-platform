# Operations Runbook

## Health Endpoints
- `GET /health/live` — Liveness probe (no DB or provider call).
- `GET /health/ready` — Readiness probe showing `provider_mode`, configured providers, `eval_hooks`, trace pipeline backlog/dropped/persisted counts, and circuit breaker states.

## Local Startup (Zero-Docker)
```bash
python scripts/bootstrap.py --mode simulator --enable-eval-hooks
python -m uvicorn services.simulator.app:app --host 127.0.0.1 --port 8005
python -m uvicorn services.edge.app:app --host 127.0.0.1 --port 8080
```
Default local admin password: `tomato-admin-local` (override via `ADMIN_BOOTSTRAP_PASSWORD` in `.env`).

## Docker Compose Startup (PostgreSQL + pgvector + Redis + Caddy)
```bash
python scripts/bootstrap.py --mode simulator --enable-eval-hooks
docker compose --profile simulator up --build -d
```

## Switching to Live Providers
1. Set `PROVIDER_MODE=live`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, and verify `OPENAI_MODEL` / `ANTHROPIC_MODEL` in `.env`.
2. Verify catalog entries and dated `USD_INR` rate in `config/models.json`.
3. Restart the gateway/edge process and run:
   ```bash
   python scripts/evaluator_smoke.py http://localhost:8080
   ```

## Evaluator Hook Safety
- `TOMATO_EVAL_HOOKS=true` enables `POST /api/eval/team`, `GET /api/eval/providers`, and `X-Tomato-Chaos`.
- When `TOMATO_EVAL_HOOKS=false` (default in `.env.example`), both hook routes return HTTP 404 and the chaos header is ignored.
- Always disable `TOMATO_EVAL_HOOKS` after grading and revoke temporary keys.
