#!/usr/bin/env bash
# Back up the database and both media volumes.
#
# Usage: scripts/backup.sh [output-dir]
# Honours: COMPOSE_FILE, BACKUP_S3_URI (optional, e.g. s3://bucket/pngpo)
set -euo pipefail

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_DIR="${1:-backups}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"
POSTGRES_DB="${POSTGRES_DB:-pngpo}"
POSTGRES_USER="${POSTGRES_USER:-pngpo}"
mkdir -p "$OUT_DIR"

DB_FILE="$OUT_DIR/db-$STAMP.sql.gz"
echo "==> dumping database to $DB_FILE"
docker compose -f "$COMPOSE_FILE" exec -T db pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" | gzip > "$DB_FILE"

echo "==> archiving media and private_media volumes"
docker run --rm \
  -v pngpo_media:/media:ro \
  -v pngpo_private_media:/private:ro \
  -v "$(cd "$OUT_DIR" && pwd)":/backup \
  alpine:3.20 sh -c "tar czf /backup/media-$STAMP.tar.gz -C / media private"

if [ -n "${BACKUP_S3_URI:-}" ]; then
  echo "==> uploading to $BACKUP_S3_URI"
  aws s3 cp "$DB_FILE" "$BACKUP_S3_URI/db-$STAMP.sql.gz"
  aws s3 cp "$OUT_DIR/media-$STAMP.tar.gz" "$BACKUP_S3_URI/media-$STAMP.tar.gz"
fi

echo "Backup complete: $DB_FILE and $OUT_DIR/media-$STAMP.tar.gz"
