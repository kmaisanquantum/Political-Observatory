#!/usr/bin/env bash
# Create a logical backup and optionally upload it to S3.
#
# Usage: scripts/backup.sh [backup-root]
# Env:   BACKUP_ROOT (default /backups), BACKUP_KEEP (default 14),
#        S3_BACKUP_URI (optional, e.g. s3://bucket/pngpo), AWS_CLI (default aws)
set -euo pipefail

ROOT="${1:-${BACKUP_ROOT:-/backups}}"
KEEP="${BACKUP_KEEP:-14}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DEST="${ROOT}/pngpo-${STAMP}"

mkdir -p "${DEST}"
echo "Creating backup in ${DEST}"
python manage.py backup_database --dest "${DEST}"
python manage.py verify_backup --path "${DEST}"

if [[ -n "${S3_BACKUP_URI:-}" ]]; then
  echo "Uploading to ${S3_BACKUP_URI}/${STAMP}/"
  "${AWS_CLI:-aws}" s3 cp --recursive "${DEST}" "${S3_BACKUP_URI}/${STAMP}/"
fi

if [[ "${KEEP}" =~ ^[0-9]+$ ]]; then
  ls -1d "${ROOT}"/pngpo-* 2>/dev/null | sort | head -n -"${KEEP}" | xargs -r rm -rf
fi

echo "Backup complete: ${DEST}"
