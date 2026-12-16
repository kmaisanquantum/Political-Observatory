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
| `LLM_BASE_URL` | no | `http://ollama:11434` | Set for Ollama or a self-hosted OpenAI-compatible endpoint. |
| `RATELIMIT_LOGIN` / `_SIGNUP` / `_API` / `_ASSISTANT` / `_DOWNLOAD` | no | `10` / `5` / `60` / `20` / `60` | Requests per minute per user or IP. |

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

## 6. Scheduled tasks

Create these as Coolify **Scheduled Tasks** on the `web` container. Each one is
safe to run repeatedly and none of them publishes anything without an analyst.

| Task | Command | Suggested schedule |
| --- | --- | --- |
| Source collection | `python manage.py collect_sources --limit 5` | daily 04:00 UTC |
| Text extraction | `python manage.py process_documents --limit 50` | hourly |
| Draft reports | `python manage.py generate_reports` | Monday 05:00 UTC |
| Risk alerts | `python manage.py evaluate_risk_alerts` | daily 06:00 UTC |

`collect_sources` refuses any source without a recorded robots/copyright note,
reads `robots.txt` before every fetch, and stops on 401/403/429 instead of
retrying with credentials. Collection only stores documents for analyst review.

## 7. Backups

The portable path is the logical backup command, which works on PostgreSQL and
SQLite alike:

```sh
python manage.py backup_database --dest /backups/pngpo-$(date -u +%Y%m%dT%H%M%SZ)
python manage.py verify_backup --path /backups/pngpo-…        # checksum + parse check
```

`scripts/backup.sh` wraps that with retention (default 14 copies) and an optional
`S3_BACKUP_URI` upload. `scripts/pg_backup.sh` is the physical `pg_dump` path for
large installations. See `docs/BACKUP_RESTORE.md` for the full runbook.

Keep 30 daily and 12 monthly copies. Backups contain personal data: restrict the
bucket, enable SSE, and set a retention period.

## 8. Restore

```sh
scripts/restore.sh /backups/pngpo-20260101T020000Z
```

The script verifies the backup, takes a safety backup of the current database,
restores the dump and unpacks the media archives. Restore into a **new** Coolify
resource first, check `/healthz/` and log in, then switch the domain. Never
restore over the live database without a fresh backup of it.

## 9. Rollback

1. Coolify keeps the previous image and deployment: **Deployments → previous
   successful deployment → Redeploy**.
2. Migrations are forward-only. If the rollback crosses a migration, restore
   the matching database dump from step 6/7 instead of running `migrate`
   backwards.
3. Application rollback without a database change is safe at any time because
   every release is built from a pinned `requirements.txt`.

## 10. Local verification (same image)

```bash
cp env.example .env.local   # edit secrets, set DJANGO_DEBUG=0
docker compose --env-file .env.local -f docker-compose.yml -f docker-compose.local.yml up --build
curl -i http://localhost:8000/healthz/
curl -i -H "X-Forwarded-Proto: https" http://localhost:8000/accounts/login/
```

The second curl proves the app behaves as HTTPS behind a proxy: the redirect
URL and secure-cookie flags follow `X-Forwarded-Proto`.

## 11. Post-deploy checklist

- [ ] `/healthz/` returns `{"status":"ok"}` over https.
- [ ] Login page loads with `Set-Cookie: … Secure; HttpOnly; SameSite=Lax`.
- [ ] Static assets load from `/static/` (no CDN requests in the browser
      network tab).
- [ ] Admin login works and the audit log records the login.
- [ ] `DJANGO_SUPERUSER_PASSWORD` removed from the environment after first boot.
- [ ] Backup task ran once and a restore into a scratch resource succeeded.
- [ ] Scheduled tasks exist for collection, extraction, reports and risk alerts.
- [ ] `/reports/` shows a published report and its PDF/Excel/CSV downloads work.
- [ ] `/ai-analyst/` either answers with citations or states that no provider is
      configured; it never invents an answer.
