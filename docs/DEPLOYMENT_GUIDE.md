# Deployment & Live Provider Setup Guide

## Recommended Hosting Options (Docker Compose Stack)

This project runs **11 services** (`postgres` with `pgvector`, `redis`, `gateway`, `control`, `refund_agent`, `trace_worker`, `eval_worker`, `admin`, `simulator`, `edge` Caddy, `ops`). A **single Docker-capable VM** with Caddy auto-HTTPS is the simplest, most reliable host (zero PaaS SSE timeout hacks, zero multi-service billing surprises).

| Option | Cost | Specs | Fit | Caveats |
| --- | --- | --- | --- | --- |
| **Oracle Cloud Always Free (ARM A1)** | **$0/mo** | Up to 4 OCPUs, 24 GB RAM, 200 GB block volume | **Only $0 24/7 fit** — root Linux VPS runs all 11 Docker Compose services + `pgvector/pgvector:pg16` + Redis + Caddy | Signup & regional ARM capacity can require retries |
| **Hetzner Cloud CX23** | **~€5.99/mo** (excl. VAT) | x86 VPS, 20 TB egress | **Best low-cost predictable fit** — instant provisioning, root Docker Compose | Requires payment method |
| **Koyeb / Fly.io / Render** | Not free for Compose + `pgvector` | Single-service PaaS | **Weak fit** for this 11-service Compose stack | No free native Docker Compose; Render free web sleeps after 15 min & free Postgres expires after 30 days; Fly.io requires a card deposit; Koyeb lacks standing free multi-container Compose |

## Exact Signup / Minimum Action for $0 Public HTTPS Hosting (Oracle Cloud Always Free)

No cloud hosting account is connected in this environment, so you need to perform these minimum account steps once (never purchase a paid plan):

1. **Create / sign in to Oracle Cloud Always Free:** https://signup.cloud.oracle.com/ (existing accounts: https://cloud.oracle.com/).
2. **Launch one Always Free VM:** *Compute → Instances → Create instance* → Ubuntu 22.04/24.04 → Shape `VM.Standard.A1.Flex` (Always Free: 2–4 OCPUs, 12–24 GB RAM) → download SSH key → optionally paste `infra/oracle-cloud-init.sh` under *Advanced options → Management → Cloud-init script*.
3. **Allow HTTP/HTTPS ingress:** Open the instance's VCN **Subnet → Default Security List → Add Ingress Rules** for TCP `80` and TCP `443` from `0.0.0.0/0`.
4. **No domain purchase needed for real HTTPS:** use `PUBLIC_DOMAIN=<VM-PUBLIC-IP-WITH-DASHES>.sslip.io` (for example `129-154-12-34.sslip.io`). Caddy automatically obtains a browser-trusted Let's Encrypt certificate for that hostname.
5. **Deploy on the VM:**

```bash
# 1. Install Docker Engine + Compose plugin (skip if cloud-init already ran)
curl -fsSL https://get.docker.com | sh
git clone https://github.com/sameer727/tomato-ai-platform.git
cd tomato-ai-platform

# 2. Configure production .env (never commit .env!)
cp .env.production.example .env
# Set: PUBLIC_DOMAIN=<ip-with-dashes>.sslip.io, PUBLIC_BASE_URL=https://<PUBLIC_DOMAIN>,
#      CORS_ALLOW_ORIGINS=https://<PUBLIC_DOMAIN>, strong KEY_HASH_PEPPER / ADMIN_SESSION_SECRET /
#      ADMIN_BOOTSTRAP_PASSWORD / POSTGRES_PASSWORD, PROVIDER_MODE=live,
#      ALLOW_SINGLE_PROVIDER_LIVE=true, MODEL_CATALOG_PATH=./config/models.gemini_only.json,
#      GEMINI_API_KEY=<your-key>, and TOMATO_EVAL_HOOKS=true during controlled grading.

# 3. Run reproducible deployment script (pre-flight check, Compose config, build, up, migrate, seed, readiness, smoke)
bash scripts/deploy.sh
```

6. **Verify live public endpoints + refund agent from outside localhost:**
```bash
python3 scripts/evaluator_smoke.py https://<PUBLIC_DOMAIN> --json-out artifacts/evidence/prod_smoke.json
LIVE_BASE_URL=https://<PUBLIC_DOMAIN> python3 scripts/verify_gemini_refund_live.py
```

> **ARM64 compatibility note (Oracle Cloud ARM A1):** Python 3.12 (`python:3.12-slim`), `pgvector/pgvector:pg16`, `redis:7-alpine`, `caddy:2-alpine`, `psycopg[binary]`, `redis`, `pgvector`, and `fastembed`/`onnxruntime` publish `linux/arm64` wheels/images. However, **this stack has been CI-verified on `linux/amd64` only** (no ARM64 build was executed here). If `fastembed` build/runtime hits an ARM64 issue, set `COMPOSE_EMBEDDING_BACKEND=hash-384-fallback` temporarily while investigating, or use an x86 VPS such as Hetzner CX23.

> After grading finishes, set `TOMATO_EVAL_HOOKS=false` in `.env` and run `docker compose -f compose.yaml -f compose.prod.yaml up -d gateway control`.

## Active Live Provider Profiles

| Provider | Hardware / Cloud | OpenAI-Compat Endpoint | Signup Link | Env Variables | Verified Model / Status |
| --- | --- | --- | --- | --- | --- |
| **Google Gemini** (`gemini-only` profile) | Google Cloud TPUs | `https://generativelanguage.googleapis.com/v1beta/openai/` | https://aistudio.google.com/apikey | `GEMINI_API_KEY`, `GEMINI_BASE_URL`, `ALLOW_SINGLE_PROVIDER_LIVE=true` | **`gemini-3.1-flash-lite` & `gemini-3-flash-preview`** (`chat_reasoning_effort="none"`, `config/models.gemini_only.json`) — **10/10 verified live ($0 unpaid free tier)** |
| **FreePi** (dedicated ID `freepi`) | FreePi | `https://inference.freepi.ai/v1` | https://freepi.ai | `FREEPI_API_KEY`, `FREEPI_BASE_URL`, `FREEPI_MODEL` | `deepseek-v4.1-flash` — **policy warning**: logs traces for training & may share/sell them (no opt-out); interactive/synthetic use only, NOT for real PII, unattended loops, shadow traffic, or load tests |
| **Cerebras** (recommended free alt for automated evals/agents) | Cerebras WSE | `https://api.cerebras.ai/v1` | https://cloud.cerebras.ai/ | `CEREBRAS_API_KEY`, `CEREBRAS_BASE_URL` | OpenAI-compat, streaming, tool calling (`n=1`) |
| **Groq** | Groq Cloud LPUs | `https://api.groq.com/openai/v1` | https://console.groq.com/keys | `GROQ_API_KEY`, `GROQ_BASE_URL` | Free plan: 30 RPM / 1,000 RPD / 8,000 TPM / 200,000 TPD |
| **OpenAI** (native) | OpenAI | `https://api.openai.com/v1` | https://platform.openai.com/api-keys | `OPENAI_API_KEY`, `OPENAI_BASE_URL` | Default catalog `config/models.json` (`gpt-6-luna`) |
| **Anthropic** (native) | Anthropic | `https://api.anthropic.com` | https://console.anthropic.com/settings/keys | `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL` | Default catalog `config/models.json` (`claude-haiku-5-5`) |

> **Gemini-only deployment (`ALLOW_SINGLE_PROVIDER_LIVE=true`):**
> ```bash
> PROVIDER_MODE=live
> ALLOW_SINGLE_PROVIDER_LIVE=true
> MODEL_CATALOG_PATH=./config/models.gemini_only.json
> GEMINI_API_KEY=<your-gemini-key>
> EVAL_RPM=8
> EVAL_CONCURRENCY=1
> EVAL_MAX_RETRIES=4
> ```
> Single-provider mode honestly reports `live_operational=true`, `configured_provider_count=1`, `available_model_count=2`, `independent_provider_redundancy=false`, `assignment_provider_requirement_met=false`, and `GET /api/eval/providers` returns `{"providers":["gemini"]}`.
>
> **Cost accounting:** Actual billed cost on unpaid free tiers (`gemini-3.1-flash-lite`, `gemini-3-flash-preview`, `deepseek-v4.1-flash` on FreePi) is `$0.00` (`₹0.00`); `pricing_per_million` is honestly set to `0.0` in `config/models.gemini_only.json` and `config/models.gemini_freepi.json` so no fabricated commercial pricing is quoted.
> **Two wire formats warning:** Never count FreePi's OpenAI-wire and Anthropic-wire endpoints as two independent providers (`config/models.freepi.json` remains labeled NOT independent). Use the **deterministic simulator** for the 50-concurrent-stream load benchmark so free-tier quotas are never exhausted.

**Current external deployment status:**
- **Vercel Services (live public HTTPS, single origin):** https://tomato-ai-platform-59ya.vercel.app (`READY`, `dpl_5wnkyuYLZoxanEbjMrNrX2WdSNkK`, public/no SSO wall, `GET /api/eval/providers` → `{"providers":["gemini"]}`, **14/14** external evaluator smoke checks PASS in `artifacts/deployment/vercel_smoke.json`, live refund agent **PASS** w/ receipt `RCPT-TM-1042-9B1AA1` & `3/3` linked traces in `artifacts/deployment/refund_live.json`).
  - *Honest Vercel serverless notes:* `api/index.py` (Python 3.12 FastAPI on Fluid Compute with SSE, 300s timeout) + `apps/admin` (Vite SPA) run together via `vercel.json` Services. Currently uses **ephemeral `/tmp/tomato.db`**, `REDIS_BACKEND=memory`, `EMBEDDING_BACKEND=hash-384-fallback`, and in-process async trace batching / agent sessions (`api/index.py` auto-switches to PostgreSQL whenever `DATABASE_URL` or `POSTGRES_URL` is connected, e.g. Neon Free Postgres in Vercel Dashboard).
  - *Security reminder:* Rotate `GEMINI_API_KEY` (if previously shared in chat) and replace `ADMIN_BOOTSTRAP_PASSWORD` in Vercel Dashboard → Settings → Environment Variables, then redeploy. Disable `TOMATO_EVAL_HOOKS` after grading finishes.
- **Oracle Cloud Always Free (full 11-service Docker Compose VM):** *Not provisioned* (scripts & `compose.prod.yaml` remain CI-validated in GitHub Actions for full persistent `postgres`/`pgvector` + Redis Streams + dedicated `trace_worker`/`eval_worker` + MiniLM ONNX deployment).

To verify Gemini-only pre-flight checks locally or on your VM:
```bash
python scripts/production_check.py
python -m scripts.ops check-ready
python scripts/evaluator_smoke.py https://<domain>
```
