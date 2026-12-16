#!/usr/bin/env bash
# Restore a backup directory created by scripts/backup.sh.
#
# Usage: scripts/restore.sh /backups/pngpo-20260101T000000Z
# The script verifies the backup, takes a safety backup, then restores.
set -euo pipefail

SRC="${1:-}"
if [[ -z "${SRC}" ]]; then
  echo "Usage: $0 <backup-directory>" >&2
  exit 2
fi

python manage.py verify_backup --path "${SRC}"

SAFETY="${BACKUP_ROOT:-/backups}/pre-restore-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "${SAFETY}"
echo "Safety backup before restore: ${SAFETY}"
python manage.py backup_database --dest "${SAFETY}"

python manage.py restore_database --path "${SRC}"

for archive in media private_media; do
  if [[ -f "${SRC}/${archive}.tar.gz" ]]; then
    echo "Restoring ${archive}"
    tar -xzf "${SRC}/${archive}.tar.gz" -C "$(dirname "$(python -c 'import os;print(os.environ.get("DJANGO_MEDIA_ROOT","/app/media"))')")"
  fi
done

echo "Restore complete. Run python manage.py check and smoke-test the site."
