# PNG Political Observatory (PNGPO)

Evidence-driven political intelligence platform for Papua New Guinea: a Django
monolith (one project, one auth system, one PostgreSQL database).

**No political data is bundled.** Nothing is hardcoded: no MPs, seats, results,
forecasts or party affiliations ship with the code. Every record carries
provenance and a verification status, and the public site shows verified records
only. An empty site is a correct state.

## Evidence rules

- Allegations are never treated as findings. Accountability records use eight
  stages: Allegation, Reported concern, Investigation commenced, Official
  findings, Court proceedings, Conviction, Acquittal, Dismissed/withdrawn.
- Relationships and assessments are labelled Verified, Reported, Analytical
  inference or Unverified claim.
- Influence scores are analytical estimates, never objective measurements. The
  methodology and its limitations are published at `/methodology/`.
- Forecasts come from a transparent, configurable model with stated assumptions,
  evidence, confidence and a last-updated date. If verified seat data is
  missing, the platform shows "insufficient data" instead of a number.

## Quick start (local, SQLite)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export DJANGO_DEBUG=1 DB_ENGINE=sqlite
python manage.py migrate
python manage.py createsuperuser
python manage.py test
python manage.py runserver
```

Front-end assets are built and committed; rebuild only after editing templates:

```bash
npm install
npm run build:css      # -> static/css/app.css
```

Tailwind, HTMX, Alpine, Cytoscape and Leaflet are self-hosted from `static/`
with pinned versions. There are no CDN requests at runtime.

## Deployment (Coolify)

`docker-compose.yml` is Coolify-ready: no nginx, no published host ports, Traefik
terminates TLS, WhiteNoise serves static files, gunicorn runs the app, and an
entrypoint waits for PostgreSQL, migrates, collects static files, optionally
creates the superuser and starts gunicorn.

See **[docs/COOLIFY_DEPLOY.md](docs/COOLIFY_DEPLOY.md)** for the full runbook:
environment variables, domain setup, volumes, backups, restore and rollback.

```bash
# local verification with the same image, publishing port 8000
cp env.example .env.local
docker compose --env-file .env.local -f docker-compose.yml -f docker-compose.local.yml up --build
curl -i http://localhost:8000/healthz/
```

## Operations

| Task | Command |
| --- | --- |
| Health check | `GET /healthz/` → 200 `{"status":"ok"}`, 503 if the DB is down |
| Migrate | `docker compose exec web python manage.py migrate` |
| Create admin | set `DJANGO_SUPERUSER_*`, restart, or `... createsuperuser` |
| Backup | `scripts/backup.sh [dir]` (db dump + media tar; `BACKUP_S3_URI` uploads) |
| Restore | `scripts/restore.sh db-<stamp>.sql.gz [media-<stamp>.tar.gz]` |

## Layout

```
apps/accounts       roles, permissions, signup, rate-limited login
apps/core           provenance, claim basis, audit log, documents, corrections, search, health
apps/politics       parties, politicians, electorates, elections, relationships, influence, forecasts
apps/accountability investigations, courts, procurement, budget, policy performance, media, risk
apps/intelligence   ingestion, extraction, document search, LLM provider layer, RAG assistant
apps/reporting      report definitions, generators and exports
config/             settings (env driven), urls, wsgi
static/             built CSS and pinned vendor assets (committed)
docs/               deployment runbook, development log
```

## Tests

```bash
DB_ENGINE=sqlite python manage.py test
```

The suite covers roles and auth, provenance and verification rules, audit-log
coverage, election import, scenario arithmetic, accountability classification,
procurement evidence rules, document ingestion and search, assistant citation
behaviour, report generation and backup/restore helpers.
