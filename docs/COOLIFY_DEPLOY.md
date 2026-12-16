# Deploying PNGPO on Coolify

Coolify runs the stack from this repository's `docker-compose.yml` and puts its
own Traefik proxy in front of it. The compose file therefore publishes **no host
ports** and has no nginx service: Traefik terminates TLS, adds
`X-Forwarded-Proto: https`, and routes to the `web` container's exposed port
8000. Django trusts that header through `SECURE_PROXY_SSL_HEADER`.

## 1. Create the resource

1. Coolify → **Project** → **+ New** → **Resource** → **Docker Compose** (build pack
   "Docker Compose", *not* "Dockerfile").
2. Repository: this Git repo, branch `main` (or `feature/complete-build` while
   the build branch is under review).
3. Base directory: `/`. Docker Compose location: `docker-compose.yml`.
4. Do **not** enable "Expose ports publicly" - Coolify needs the container port
   only (8000 is declared with `expose:`).

## 2. Environment variables

Paste these into the resource's **Environment Variables** tab (all are read by
`config/settings.py`; see `env.example`). Generate the secrets with
`openssl rand -base64 48`.

| Variable | Required | Example | Notes |
| --- | --- | --- | --- |
| `DJANGO_SECRET_KEY` | yes | 64 random chars | Rotating it logs everyone out. |
| `DJANGO_ALLOWED_HOSTS` | yes | `observatory.example.org,web` | Add the Coolify health-check host (`web`) and `localhost` for debugging. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | yes | `https://observatory.example.org` | Must include the scheme. Login fails without it. |
| `PNGPO_SITE_URL` | yes | `https://observatory.example.org` | Used in reports and citations. |
| `POSTGRES_PASSWORD` | yes | random | Also used by the `db` service. |
| `POSTGRES_DB` / `POSTGRES_USER` | no | `pngpo` | Defaults are fine. |
| `POSTGRES_HOST` | no | `db` | Set to the Coolify database host if you remove the bundled `db`. |
| `DJANGO_SUPERUSER_USERNAME` / `_EMAIL` / `_PASSWORD` | first boot | `admin` / … | Creates the superuser only if it does not exist. Remove the password afterwards. |
| `DJANGO_SECURE_COOKIES` | no | `1` | Keep `1`. |
| `DJANGO_SECURE_SSL_REDIRECT` | no | `0` | Leave `0`: Traefik already redirects, and redirect loops break health checks. |
| `DJANGO_SECURE_HSTS_SECONDS` | no | `31536000` | Start with `0`, raise once HTTPS is confirmed. |
| `DJANGO_RATELIMIT_ENABLED` | no | `1` | Per-worker (locmem) unless `DJANGO_CACHE_URL` is set. |
| `DJANGO_CACHE_URL` | no | `redis://…` | Needed for shared rate limits across gunicorn workers. |
| `LLM_PROVIDER` / `LLM_API_KEY` / `LLM_MODEL` | no | `openai` / … | Without a key the AI analyst falls back to database search. |
| `OCR_ENABLED` | no | `0` | Requires the tesseract binary; the slim image does not ship it. |

## 3. Domain and TLS

1. **Configuration → Domains** → add `https://observatory.example.org` to the
   `web` service, port `8000`.
2. Enable **Force HTTPS** (Coolify/Traefik handles the redirect).
3. Wait for the Let's Encrypt certificate, then set
   `DJANGO_CSRF_TRUSTED_ORIGINS` to the same URL and redeploy.

## 4. Persistent volumes

The compose file declares three named volumes. Attach them as Coolify
persistent storage (Coolify creates them from the compose file automatically):

| Volume | Mount | Contents |
| --- | --- | --- |
| `pgdata` | `/var/lib/postgresql/data` | PostgreSQL data directory |
| `media` | `/app/media` | Public uploads (politician photographs only) |
| `private_media` | `/app/private_media` | Evidence documents. **Never** served by the web server; downloads go through a permission-checked view. |

If you use a Coolify-managed PostgreSQL instead, delete the `db` service and set
`POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`,
`POSTGRES_PASSWORD` from the database resource. Keep the two media volumes.

## 5. First deploy

The entrypoint (`scripts/entrypoint.sh`) runs, in order:

1. `manage.py wait_for_db` (fails the deploy if the database never appears),
2. `manage.py migrate --noinput`,
3. `manage.py collectstatic --noinput` (WhiteNoise serves from
   `/app/staticfiles`),
4. `manage.py ensure_superuser` (only when `DJANGO_SUPERUSER_USERNAME` is set
   and the user does not exist),
5. gunicorn on `0.0.0.0:8000`.

Coolify marks the deployment healthy when `GET /healthz/` returns 200. The
endpoint runs `SELECT 1`; it returns 503 with `{"status":"error"}` if the
database is unreachable. Docker's own `HEALTHCHECK` uses the same endpoint.

## 6. Backups

Schedule a Coolify **Scheduled Task** on the `web` container (daily, 02:00 UTC):

```sh
sh -c "pg_dump -h $POSTGRES_HOST -U $POSTGRES_USER $POSTGRES_DB | gzip > /app/media/backups/db-$(date -u +%Y%m%d).sql.gz"
```

Better, from a machine with Docker access to the server:

```bash
BACKUP_S3_URI=s3://pngpo-backups POSTGRES_PASSWORD=… scripts/backup.sh backups
```

`scripts/backup.sh` dumps the database and tars both media volumes, then uploads
to S3 when `BACKUP_S3_URI` and the AWS CLI are available. Keep 30 daily, 12
monthly copies (S3 lifecycle rule). Backups contain personal data: restrict the
bucket, enable SSE, and set a retention period.

## 7. Restore

```bash
scripts/restore.sh backups/db-20260101T020000Z.sql.gz backups/media-20260101T020000Z.tar.gz
docker compose exec web python manage.py migrate
docker compose exec web python manage.py collectstatic --noinput
```

Restore into a **new** Coolify resource first, check `/healthz/` and log in,
then switch the domain. Never restore over the live database without a fresh
backup of it.

## 8. Rollback

1. Coolify keeps the previous image and deployment: **Deployments → previous
   successful deployment → Redeploy**.
2. Migrations are forward-only. If the rollback crosses a migration, restore
   the matching database dump from step 6/7 instead of running `migrate`
   backwards.
3. Application rollback without a database change is safe at any time because
   every release is built from a pinned `requirements.txt`.

## 9. Local verification (same image)

```bash
cp env.example .env.local   # edit secrets, set DJANGO_DEBUG=0
docker compose --env-file .env.local -f docker-compose.yml -f docker-compose.local.yml up --build
curl -i http://localhost:8000/healthz/
curl -i -H "X-Forwarded-Proto: https" http://localhost:8000/accounts/login/
```

The second curl proves the app behaves as HTTPS behind a proxy: the redirect
URL and secure-cookie flags follow `X-Forwarded-Proto`.

## 10. Post-deploy checklist

- [ ] `/healthz/` returns `{"status":"ok"}` over https.
- [ ] Login page loads with `Set-Cookie: … Secure; HttpOnly; SameSite=Lax`.
- [ ] Static assets load from `/static/` (no CDN requests in the browser
      network tab).
- [ ] Admin login works and the audit log records the login.
- [ ] `DJANGO_SUPERUSER_PASSWORD` removed from the environment after first boot.
- [ ] Backup task ran once and a restore into a scratch resource succeeded.
