# Tomato AI Platform — Final Submission Summary

## 1. Identity & Status
- **Repository:** https://github.com/sameer727/tomato-ai-platform (`PUBLIC`, created `2026-12-23T17:46:05Z`)
- **CI Workflow:** GitHub Actions (`.github/workflows/ci.yml`) — all 4 jobs (`frontend-build`, `backend-tests`, `postgres-redis-integration`, `docker-compose-smoke`) verified passing on every push.
- **Public Deployment URL:** https://tomato-ai-platform-59ya.vercel.app (Vercel Services, `dpl_5wnkyuYLZoxanEbjMrNrX2WdSNkK`, `READY`, public/no SSO wall). Verified externally: `GET /` 200 (Tempo mascot & live env badge, 0 console errors), `GET /health/ready` 200 (`live_operational=true`), `GET /api/eval/providers` → `{"providers":["gemini"]}`, **14/14** evaluator smoke checks PASS ([`vercel_smoke.json`](../artifacts/deployment/vercel_smoke.json)), live refund agent **PASS** (`RCPT-TM-1042-9B1AA1`, PII redacted, `3/3` linked traces in [`refund_live.json`](../artifacts/deployment/refund_live.json)). *Architecture note:* Vercel serverless currently runs ephemeral `/tmp/tomato.db` + `REDIS_BACKEND=memory` + `EMBEDDING_BACKEND=hash-384-fallback` + in-process tracing (`api/index.py` auto-switches to PostgreSQL if `DATABASE_URL`/`POSTGRES_URL` is connected, e.g. Neon Free). Full 11-service persistent Docker Compose (`compose.yaml` + `compose.prod.yaml` + `infra/Caddyfile.prod`), isolated verification venv (`requirements-verification.txt`), Oracle Cloud bootstrap (`infra/oracle-cloud-init.sh`), and ops scripts (`scripts/deploy.sh`, `status.sh`, `backup.sh`, `restore.sh`, `update.sh`) are ready and CI-validated.
- **Live Provider Mode:** `PROVIDER_MODE=live`, `ALLOW_SINGLE_PROVIDER_LIVE=true`, `MODEL_CATALOG_PATH=./config/models.gemini_only.json` (`gemini-3.1-flash-lite` + `gemini-3-flash-preview`, `$0` unpaid free tier).
- **Honest Compliance Verdict:** **PARTIALLY READY — EXTERNAL BLOCKERS REMAIN** (`live_operational=true`, `configured_provider_count=1`, `available_model_count=2`, `independent_provider_redundancy=false`, `assignment_provider_requirement_met=false`).

## 2. Verified Evidence Summary
- **Live Gemini adapter & gateway:** 10/10 strict adapter checks ([`gemini_live.json`](../artifacts/live/providers/gemini_live.json)), 12/12 HTTP gateway checks ([`gemini_gateway_verification.json`](../artifacts/live/gemini_gateway_verification.json)), 5/5 live single-provider `pytest` checks (`test_live_failover_both_directions` skipped).
- **Live refund-resolution agent:** 5/5 scenarios passed through `/v1/chat/completions` only ([`gemini_refund_agent.json`](../artifacts/live/gemini_refund_agent.json), receipt `RCPT-TM-1042-4A5240`, duplicate replay idempotent, phone redacted in trace).
- **Evaluations:** See [`EVALUATION_REPORT.md`](EVALUATION_REPORT.md) — `eval_gem_80820d33` at **48/80 completed (`48/48 = 100.0%`, `gemini-lite` 40/40 complete, `gemini-flash` 8/40 paused at `08:00 UTC` daily reset)**; separate 40/40 `gemini-lite` comparison complete; simulator 4×20 baseline complete.
- **UI & Tempo mascot:** 9 responsive pages, 54/54 overflow checks, 54/54 motion checks, 17 animated WebP assets, 0 console errors, 0 manual toggles ([`verify.json`](../artifacts/ui/verify.json), [`walkthrough.mp4`](../artifacts/ui/motion/walkthrough.mp4)).
- **PostgreSQL + Redis + Compose:** Integration tests (`pgvector` cosine + tenant/slot/TTL isolation, multi-replica Redis Lua RPM, 100-thread Postgres budget race, Redis Streams `XADD→XREADGROUP→Postgres→XACK` dedup) and 11-service Compose build/smoke/restart-recovery pass in CI.
- **Benchmarks:** See [`PERFORMANCE.md`](PERFORMANCE.md) and `artifacts/load/` — SQLite clean baseline 3/3 PASS (`37.54–44.28 ms` p95), post-fix SQLite 2/5 PASS, CI Postgres+Redis 500/500 with `0` errors and `500/500` traces (up to `192.29 req/s`, client TTFT p95 `218.62–425.83 ms`, server p95 `127.94–357.79 ms` `MISS` `<50 ms` due to single-team hot-row `budget_periods` contention on shared 4-vCPU runner).

## 3. Documentation Map (all GitHub-compatible relative links)
- [`README.md`](../README.md) · [`REQUIREMENT_MATRIX.md`](REQUIREMENT_MATRIX.md) · [`FINAL_AUDIT.md`](FINAL_AUDIT.md)
- [`DEPLOYMENT_GUIDE.md`](DEPLOYMENT_GUIDE.md) · [`EVALUATION_REPORT.md`](EVALUATION_REPORT.md) · [`PERFORMANCE.md`](PERFORMANCE.md)
- [`CIRCUIT_BREAKER.md`](CIRCUIT_BREAKER.md) · [`CACHE_SAFETY.md`](CACHE_SAFETY.md) · [`PRIVACY.md`](PRIVACY.md) · [`OBSERVABILITY.md`](OBSERVABILITY.md) · [`SECURITY.md`](SECURITY.md) · [`SHADOW_REPORT.md`](SHADOW_REPORT.md)
- [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) · [`INTERVIEW_PREPARATION.md`](INTERVIEW_PREPARATION.md)

## 4. Remaining External Actions
1. **Provision free VM & run deploy:** Create an Oracle Cloud Always Free ARM A1 VM at https://signup.cloud.oracle.com/, open TCP `80`/`443`, configure `.env` (`PUBLIC_DOMAIN=<ip-with-dashes>.sslip.io`, strong secrets, rotated `GEMINI_API_KEY`, `ALLOW_SINGLE_PROVIDER_LIVE=true`, `MODEL_CATALOG_PATH=./config/models.gemini_only.json`, `TOMATO_EVAL_HOOKS=true`), and run `bash scripts/deploy.sh`.
2. **Verify public endpoints & refund agent:** Run `.venv-verify/bin/python scripts/evaluator_smoke.py https://<domain> --allow-single-provider` and `LIVE_BASE_URL=https://<domain> .venv-verify/bin/python scripts/verify_gemini_refund_live.py`.
3. **Resume paused 2×2 eval:** After `08:00 UTC` (two daily windows for `gemini-3-flash-preview` 20 RPD free tier), run `python scripts/run_paced_gemini_eval.py --resume eval_gem_80820d33 --rpm 5 --concurrency 1 --max-retries 4 --retry-base 5.0`.
4. **Rotate `GEMINI_API_KEY`** before public deployment (previously pasted in chat).
5. **Two-provider compliance:** Requires adding a second independent live provider credential (`config/models.json` or `config/models.free_tier.json`).
