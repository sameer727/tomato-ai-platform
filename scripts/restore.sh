#!/usr/bin/env bash
# Restore a PostgreSQL backup created by scripts/backup.sh.
# Requires explicit --yes flag to prevent accidental destructive overwrites.
set -euo pipefail
if [[ "${1:-}" == "" || "${2:-}" != "--yes" ]]; then
  echo "Usage: bash scripts/restore.sh backups/tomato_<timestamp>.sql.gz --yes" >&2
  exit 2
fi
FILE="$1"
[[ -f "$FILE" ]] || { echo "ERROR: backup file not found: $FILE" >&2; exit 1; }
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

gunzip -c "$FILE" | docker compose -f compose.yaml -f compose.prod.yaml exec -T postgres psql -U tomato -d tomato
echo "Restore complete from ${FILE}."
