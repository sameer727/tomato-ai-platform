#!/usr/bin/env bash
# Fast-forward update and idempotent redeploy without destroying database volumes.
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

git pull --ff-only origin main
bash scripts/deploy.sh
