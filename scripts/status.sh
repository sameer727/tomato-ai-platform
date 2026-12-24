#!/usr/bin/env bash
# Print service health, readiness JSON, and resource usage (never prints secrets).
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

docker compose -f compose.yaml -f compose.prod.yaml ps
BASE_URL="${PUBLIC_BASE_URL:-$(grep -E '^PUBLIC_BASE_URL=' .env 2>/dev/null | tail -n 1 | cut -d= -f2- | tr -d '\r' || echo http://127.0.0.1:8080)}"
echo "--- /health/ready ---"
curl -fsS "${BASE_URL}/health/ready" || true
echo ""
df -h .
free -m || true
