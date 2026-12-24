#!/usr/bin/env bash
# Reproducible single-VM production deployment for Tomato AI Platform.
# Safe to re-run (idempotent migrations/seed; preserves existing data and secrets).
# Usage: bash scripts/deploy.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
  echo "ERROR: .env not found. Copy .env.production.example to .env and configure PUBLIC_DOMAIN + provider key." >&2
  exit 1
fi
chmod 600 .env || true

command -v docker >/dev/null 2>&1 || { echo "ERROR: docker is not installed." >&2; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "ERROR: docker compose plugin (v2) is not available." >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "ERROR: python3 is not installed." >&2; exit 1; }

# Warn on low disk/memory without printing secrets
AVAIL_KB="$(df -Pk . | awk 'NR==2 {print $4}')"
MEM_MB="$(awk '/MemTotal:/ {print int($2/1024)}' /proc/meminfo 2>/dev/null || echo 0)"
if [[ "${AVAIL_KB:-0}" -lt 5242880 ]]; then
  echo "WARNING: less than 5 GB free disk space (${AVAIL_KB} KB)." >&2
fi
if [[ "${MEM_MB:-0}" -gt 0 && "${MEM_MB}" -lt 1800 ]]; then
  echo "WARNING: less than 2 GB RAM detected (${MEM_MB} MB); consider COMPOSE_EMBEDDING_BACKEND=hash-384-fallback." >&2
fi

# Isolated venv for host verification scripts (PEP 668 safe on Ubuntu 22.04/24.04)
if [[ ! -x .venv-verify/bin/python ]]; then
  echo "==> 0. Creating isolated .venv-verify for host verification scripts"
  python3 -m venv .venv-verify
fi
VERIFY_PY="$ROOT_DIR/.venv-verify/bin/python"
"$VERIFY_PY" -m pip install -q -r requirements-verification.txt

# Generate strong missing non-provider secrets in .env (never overwrites existing values, never prints them)
"$VERIFY_PY" - <<'PY'
import secrets
from pathlib import Path

env_path = Path(".env")
lines = env_path.read_text(encoding="utf-8").splitlines()
defaults = {
    "KEY_HASH_PEPPER": lambda: secrets.token_urlsafe(32),
    "ADMIN_SESSION_SECRET": lambda: secrets.token_urlsafe(32),
    "ADMIN_BOOTSTRAP_PASSWORD": lambda: secrets.token_urlsafe(18),
    "POSTGRES_PASSWORD": lambda: secrets.token_hex(20),
}
present = {}
for i, ln in enumerate(lines):
    if "=" in ln and not ln.lstrip().startswith("#"):
        k, v = ln.split("=", 1)
        present[k.strip()] = (i, v.strip())

changed = []
for k, gen in defaults.items():
    if k not in present:
        lines.append(f"{k}={gen()}")
        changed.append(k)
    elif not present[k][1] or present[k][1] in ("tomato-admin-local",) or "change-in-production" in present[k][1]:
        idx = present[k][0]
        lines[idx] = f"{k}={gen()}"
        changed.append(k)

if changed:
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Generated missing/default secrets for:", ", ".join(changed))
PY

echo "==> 1. Running secret-safe pre-flight config check"
"$VERIFY_PY" scripts/production_check.py

echo "==> 2. Validating merged Docker Compose configuration"
docker compose -f compose.yaml -f compose.prod.yaml config --quiet

echo "==> 3. Building images and starting database services"
docker compose -f compose.yaml -f compose.prod.yaml build
docker compose -f compose.yaml -f compose.prod.yaml up -d postgres redis

echo "==> 4. Waiting for PostgreSQL and Redis health"
docker compose -f compose.yaml -f compose.prod.yaml up -d --wait postgres redis

echo "==> 5. Running idempotent migrations and initial seed"
docker compose -f compose.yaml -f compose.prod.yaml run --rm ops python -m scripts.ops migrate
docker compose -f compose.yaml -f compose.prod.yaml run --rm ops python -m scripts.ops seed

echo "==> 6. Starting all application services with Caddy auto-HTTPS"
docker compose -f compose.yaml -f compose.prod.yaml up -d

echo "==> 7. Checking live readiness"
docker compose -f compose.yaml -f compose.prod.yaml run --rm ops python -m scripts.ops check-ready --require-live

# CLI-supplied PUBLIC_BASE_URL / TOMATO_EVAL_HOOKS / ALLOW_SINGLE_PROVIDER_LIVE take precedence over .env
_read_env() { grep -E "^$1=" .env | tail -n 1 | cut -d= -f2- | tr -d '\r' || true; }
BASE_URL="${PUBLIC_BASE_URL:-$(_read_env PUBLIC_BASE_URL)}"
EVAL_HOOKS="${TOMATO_EVAL_HOOKS:-$(_read_env TOMATO_EVAL_HOOKS)}"
SINGLE_PROV="${ALLOW_SINGLE_PROVIDER_LIVE:-$(_read_env ALLOW_SINGLE_PROVIDER_LIVE)}"

echo "==> 8. Verifying public HTTPS endpoint: ${BASE_URL}/health/ready"
for i in $(seq 1 40); do
  if curl -fsS "${BASE_URL}/health/ready" >/dev/null 2>&1; then
    echo "HTTPS endpoint is ready."
    break
  fi
  if [[ "$i" -eq 40 ]]; then
    echo "ERROR: ${BASE_URL}/health/ready did not respond in time." >&2
    docker compose -f compose.yaml -f compose.prod.yaml ps
    exit 1
  fi
  sleep 3
done

if [[ "${EVAL_HOOKS,,}" == "true" ]]; then
  SMOKE_FLAGS=""
  if [[ "${SINGLE_PROV,,}" == "true" ]]; then
    SMOKE_FLAGS="--allow-single-provider"
  fi
  echo "==> 9. Running evaluator smoke test against ${BASE_URL} ${SMOKE_FLAGS}"
  "$VERIFY_PY" scripts/evaluator_smoke.py "${BASE_URL}" ${SMOKE_FLAGS} --json-out artifacts/deployment/prod_smoke.json
else
  echo "==> 9. Skipping evaluator smoke test (TOMATO_EVAL_HOOKS is false)."
fi

echo "==> Deployment summary:"
docker compose -f compose.yaml -f compose.prod.yaml ps
echo "Public URL: ${BASE_URL}"
