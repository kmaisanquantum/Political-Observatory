#!/usr/bin/env bash
# Physical PostgreSQL backup for large installations.
# Usage: scripts/pg_backup.sh [output-directory]
# Env: POSTGRES_DB, POSTGRES_USER, POSTGRES_HOST, POSTGRES_PORT, PGPASSWORD
set -euo pipefail

OUT="${1:-${BACKUP_ROOT:-/backups}}"
mkdir -p "${OUT}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
FILE="${OUT}/pngpo-${STAMP}.dump"

pg_dump --format=custom --no-owner --no-privileges \
  --dbname="${POSTGRES_DB:-pngpo}" \
  --username="${POSTGRES_USER:-pngpo}" \
  --host="${POSTGRES_HOST:-db}" \
  --port="${POSTGRES_PORT:-5432}" \
  --file="${FILE}"

echo "Wrote ${FILE}"
echo "Restore with: pg_restore --clean --if-exists --no-owner --dbname=\$POSTGRES_DB ${FILE}"
