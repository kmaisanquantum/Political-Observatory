#!/usr/bin/env sh
# Container entrypoint: wait for the database, migrate, collect static files,
# optionally create the first superuser, then hand over to gunicorn.
set -eu

echo "[entrypoint] waiting for the database"
python manage.py wait_for_db --timeout "${DB_WAIT_TIMEOUT:-60}"

echo "[entrypoint] applying migrations"
python manage.py migrate --noinput

echo "[entrypoint] collecting static files"
python manage.py collectstatic --noinput

if [ -n "${DJANGO_SUPERUSER_USERNAME:-}" ]; then
  echo "[entrypoint] ensuring superuser '${DJANGO_SUPERUSER_USERNAME}' exists"
  python manage.py ensure_superuser
else
  echo "[entrypoint] DJANGO_SUPERUSER_USERNAME not set; skipping superuser creation"
fi

echo "[entrypoint] starting: $*"
exec "$@"
