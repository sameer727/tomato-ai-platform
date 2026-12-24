#!/usr/bin/env bash
# Reproducible single-VM production deployment for Tomato AI Platform.
# Usage: bash scripts/deploy.sh
set -euo pipefail

if [[ ! -f .env ]]; then
  echo "ERROR: .env not found. Copy .env.production.example to .env and fill real values first." >&2
  exit 1
fi

command -v docker >/dev/null 2>&1 || { echo "ERROR: docker is not installed." >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "ERROR: python3 is not installed." >&2; exit 1; }

echo "==> 1. Running secret-safe pre-flight config check"
python3 scripts/production_check.py

echo "==> 2. Validating merged Docker Compose configuration"
docker compose -f compose.yaml -f compose.prod.yaml config --quiet

echo "==> 3. Building and starting full 11-service stack with auto-HTTPS"
docker compose -f compose.yaml -f compose.prod.yaml up --build -d

echo "==> 4. Running idempotent migrations and initial seed"
docker compose -f compose.yaml -f compose.prod.yaml run --rm ops python -m scripts.ops migrate
docker compose -f compose.yaml -f compose.prod.yaml run --rm ops python -m scripts.ops seed

echo "==> 5. Checking readiness"
docker compose -f compose.yaml -f compose.prod.yaml run --rm ops python -m scripts.ops check-ready --require-live

BASE_URL="$(grep -E '^PUBLIC_BASE_URL=' .env | cut -d= -f2- | tr -d '\r')"
echo "==> 6. Verifying HTTPS endpoint: ${BASE_URL}/health/ready"
for i in $(seq 1 30); do
  if curl -fsS "${BASE_URL}/health/ready" >/dev/null; then
    echo "HTTPS endpoint is ready."
    break
  fi
  if [[ "$i" -eq 30 ]]; then
    echo "ERROR: ${BASE_URL}/health/ready did not respond in time." >&2
    docker compose -f compose.yaml -f compose.prod.yaml ps
    exit 1
  fi
  sleep 2
done

EVAL_HOOKS="$(grep -E '^TOMATO_EVAL_HOOKS=' .env | cut -d= -f2- | tr -d '\r' || true)"
SINGLE_PROV="$(grep -E '^ALLOW_SINGLE_PROVIDER_LIVE=' .env | cut -d= -f2- | tr -d '\r' || true)"
if [[ "${EVAL_HOOKS,,}" == "true" ]]; then
  SMOKE_FLAGS=""
  if [[ "${SINGLE_PROV,,}" == "true" ]]; then
    SMOKE_FLAGS="--allow-single-provider"
  fi
  echo "==> 7. Running evaluator smoke test against ${BASE_URL} ${SMOKE_FLAGS}"
  python3 scripts/evaluator_smoke.py "${BASE_URL}" ${SMOKE_FLAGS} --json-out artifacts/evidence/prod_smoke.json
else
  echo "==> 7. Skipping evaluator smoke test (TOMATO_EVAL_HOOKS is false)."
fi

echo "==> Deployment complete: ${BASE_URL}"
