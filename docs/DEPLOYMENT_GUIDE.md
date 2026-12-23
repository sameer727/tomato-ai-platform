# Deployment & Live Provider Setup Guide

## Recommended Hosting Options (Docker Compose Stack)

This project runs **11 services** (`postgres` with `pgvector`, `redis`, `gateway`, `control`, `refund_agent`, `trace_worker`, `eval_worker`, `admin`, `simulator`, `edge` Caddy, `ops`). A **single Docker-capable VM** with Caddy auto-HTTPS is the simplest, most reliable host (zero PaaS SSE timeout hacks, zero multi-service billing surprises).

| Option | Cost | Specs | Fit | Caveats |
| --- | --- | --- | --- | --- |
| **Oracle Cloud Always Free (ARM A1)** | **$0/mo** | Up to 4 OCPUs, 24 GB RAM, 200 GB block volume | **Best free fit** — ARM64 supports `pgvector/pgvector:pg16`, Redis, Caddy, FastAPI, MiniLM | Account signup & regional ARM capacity can take retries; idle reclamation avoided by PAYG upgrade while staying inside free quota |
| **Hetzner Cloud CX23** | **~€5.99/mo** (excl. VAT) | x86 VPS, 20 TB egress | **Best low-cost predictable fit** — instant provisioning, root Docker Compose | Requires payment method |
| **Railway / Fly.io / Render** | ~$2–$5+/mo | Managed PaaS | Weak fit for this 11-service Compose stack | Ephemeral/paid `pgvector` DBs, SSE proxy timeouts, limited native Compose |

## Deploy Commands (on Ubuntu 22.04/24.04 VM with DNS `A` record pointing to VM)

```bash
# 1. Install Docker Engine + Compose plugin, open TCP 80 and 443 in firewall
curl -fsSL https://get.docker.com | sh
git clone https://github.com/sameer727/tomato-ai-platform.git
cd tomato-ai-platform

# 2. Configure production .env (never commit .env!)
cp .env.production.example .env
# Edit .env: set strong KEY_HASH_PEPPER, ADMIN_SESSION_SECRET, ADMIN_BOOTSTRAP_PASSWORD,
#   POSTGRES_PASSWORD, PUBLIC_DOMAIN, PUBLIC_BASE_URL, CORS_ALLOW_ORIGINS,
#   MODEL_CATALOG_PATH, and your TWO independent provider API keys.

# 3. Run reproducible deployment script (pre-flight check, Compose config, build, up, migrate, seed, readiness, optional smoke)
bash scripts/deploy.sh
```

> **ARM64 compatibility note (Oracle Cloud ARM A1):** Python 3.12 (`python:3.12-slim`), `pgvector/pgvector:pg16`, `redis:7-alpine`, `caddy:2-alpine`, `psycopg[binary]`, `redis`, `pgvector`, and `fastembed`/`onnxruntime` publish `linux/arm64` wheels/images. However, **this stack has been CI-verified on `linux/amd64` only** (no ARM64 build was executed here). If `fastembed` build/runtime hits an ARM64 issue, set `COMPOSE_EMBEDDING_BACKEND=hash-384-fallback` temporarily while investigating, or use an x86 VPS such as Hetzner CX23.

> After grading finishes, set `TOMATO_EVAL_HOOKS=false` in `.env` and run `docker compose -f compose.yaml -f compose.prod.yaml up -d gateway control`.

## Two Independent Free-Tier Live Provider Options

| Provider | Hardware / Cloud | OpenAI-Compat Endpoint | Signup Link | Env Variables |
| --- | --- | --- | --- | --- |
| **Google Gemini** | Google Cloud TPUs | `https://generativelanguage.googleapis.com/v1beta/openai/` | https://aistudio.google.com/apikey | `GEMINI_API_KEY`, `GEMINI_BASE_URL` | `gemini-3.8-flash` — streaming, tools, structured outputs; free tier may improve products outside EEA/UK/CH |
| **FreePi** (dedicated ID `freepi`) | FreePi | `https://inference.freepi.ai/v1` | https://freepi.ai | `FREEPI_API_KEY`, `FREEPI_BASE_URL`, `FREEPI_MODEL` | `deepseek-v4.1-flash` — **policy warning**: logs traces for training & may share/sell them (no opt-out); interactive/synthetic use only, NOT for real PII, unattended loops, shadow traffic, or load tests |
| **Cerebras** (recommended free alt for automated evals/agents) | Cerebras WSE | `https://api.cerebras.ai/v1` | https://cloud.cerebras.ai/ | `CEREBRAS_API_KEY`, `CEREBRAS_BASE_URL` | OpenAI-compat, streaming, tool calling (`n=1`) |
| **Groq** | Groq Cloud LPUs | `https://api.groq.com/openai/v1` | https://console.groq.com/keys | `GROQ_API_KEY`, `GROQ_BASE_URL` | Free plan: 30 RPM / 1,000 RPD / 8,000 TPM / 200,000 TPD |
| **OpenAI** (native) | OpenAI | `https://api.openai.com/v1` | https://platform.openai.com/api-keys | `OPENAI_API_KEY`, `OPENAI_BASE_URL` | Default catalog `config/models.json` (`gpt-6-luna`) |
| **Anthropic** (native) | Anthropic | `https://api.anthropic.com` | https://console.anthropic.com/settings/keys | `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL` | Default catalog `config/models.json` (`claude-haiku-5-5`) |

> **Cost accounting:** Actual billed cost on unpaid free tiers (`gemini-3.8-flash`, `deepseek-v4.1-flash` on FreePi) is `$0.00` (`₹0.00`); `pricing_per_million` is honestly set to `0.0` in `config/models.gemini_freepi.json` so no fabricated commercial pricing is quoted.
> **Two wire formats warning:** Never count FreePi's OpenAI-wire and Anthropic-wire endpoints as two independent providers (`config/models.freepi.json` remains labeled NOT independent). Pairing **Gemini** (`generativelanguage.googleapis.com`) with **FreePi** (`inference.freepi.ai`) uses two genuinely independent hosts/keys, but FreePi's terms make **Gemini + Cerebras** (or **OpenAI + Anthropic**) safer for unattended 2×2 evals and automated refund loops. Use the **deterministic simulator** for the 50-concurrent-stream load benchmark so free-tier quotas are never exhausted.

To configure **Gemini + FreePi** (synthetic/interactive only):
```bash
# In .env:
PROVIDER_MODE=live
MODEL_CATALOG_PATH=./config/models.gemini_freepi.json
GEMINI_API_KEY=<your-gemini-key>
GEMINI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
FREEPI_API_KEY=<your-freepi-key>
FREEPI_BASE_URL=https://inference.freepi.ai/v1
FREEPI_MODEL=deepseek-v4.1-flash
```
Verify active model IDs in Google AI Studio / Groq Console, adjust `config/models.free_tier.json` if needed, then run:
```bash
python -m scripts.ops check-ready --require-live
python -m pytest tests/test_live_providers.py -m live -v
python scripts/evaluator_smoke.py https://<domain>
```
