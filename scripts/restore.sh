#!/usr/bin/env bash
# Restore a backup created by scripts/backup.sh.
#
# Usage: scripts/restore.sh backups/db-<stamp>.sql.gz [backups/media-<stamp>.tar.gz]
set -euo pipefail

DB_FILE="${1:?path to db-<stamp>.sql.gz is required}"
MEDIA_FILE="${2:-}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.yml}"
POSTGRES_DB="${POSTGRES_DB:-pngpo}"
POSTGRES_USER="${POSTGRES_USER:-pngpo}"

echo "==> restoring database from $DB_FILE"
gunzip -c "$DB_FILE" | docker compose -f "$COMPOSE_FILE" exec -T db \
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"

if [ -n "$MEDIA_FILE" ]; then
  echo "==> restoring media volumes from $MEDIA_FILE"
  docker run --rm \
    -v pngpo_media:/media \
    -v pngpo_private_media:/private \
    -v "$(cd "$(dirname "$MEDIA_FILE")" && pwd)":/backup:ro \
    alpine:3.20 sh -c "tar xzf /backup/$(basename "$MEDIA_FILE") -C /"
fi

echo "Restore complete. Run 'docker compose -f $COMPOSE_FILE exec web python manage.py migrate' to confirm schema state."
