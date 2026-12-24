#!/usr/bin/env bash
# Create a timestamped compressed PostgreSQL backup under backups/ (git-ignored).
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

mkdir -p backups
chmod 700 backups
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="backups/tomato_${STAMP}.sql.gz"
docker compose -f compose.yaml -f compose.prod.yaml exec -T postgres pg_dump -U tomato tomato | gzip > "$OUT"
chmod 600 "$OUT"
echo "Backup saved: ${OUT} ($(du -h "$OUT" | cut -f1))"
