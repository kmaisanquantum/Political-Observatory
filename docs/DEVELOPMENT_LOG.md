# Development log
- Phase 1: project skeleton, roles, provenance base model, audit log, admin, navigation, Docker.
- Phase 2 (partial): parties, politicians, electorates, terms, memberships, elections, public list/detail views.
- Not verified: tests and migrations have not been executed (no Django in the build environment).

## Step 0 - baseline made executable (2026-12-16)
- Created `.venv`, installed `requirements.txt`, ran `makemigrations accounts core politics`,
  `migrate` on SQLite and `manage.py test` for the first time: 6 tests passed after generating migrations.
- Renamed the committed `gitignore` file to `.gitignore`; it previously ignored nothing, so
  `.env`, `db.sqlite3`, `media/` and `.venv/` were all stageable.
- Committed the generated migrations.

## Step 1 - Coolify-ready deployment (2026-12-16)
- `docker-compose.yml`: removed nginx and all host port mappings; `web` exposes 8000 only,
  `db` is `postgis/postgis:16-3.4` with a named volume, plus named `media` and `private_media`
  volumes. Every secret is a `${VAR}` placeholder for Coolify's environment tab.
  `docker-compose.local.yml` adds local port publishing for verification only.
- Entrypoint `scripts/entrypoint.sh`: wait for DB -> migrate -> collectstatic ->
  optional `ensure_superuser` -> gunicorn. New management commands `wait_for_db` and
  `ensure_superuser` (idempotent, never resets a password).
- `/healthz/` checks the database and returns 503 when it is down; used by the Docker
  `HEALTHCHECK` and by Coolify.
- Settings: ALLOWED_HOSTS/CSRF_TRUSTED_ORIGINS from env, `SECURE_PROXY_SSL_HEADER`,
  secure cookies, HSTS seconds from env, WhiteNoise, private document storage outside
  MEDIA_ROOT, logging to stdout, cache-backed rate-limit settings.
- Removed all CDN tags. Tailwind is built from `static/css/input.css` with pinned
  `tailwindcss@3.4.17` into a committed `static/css/app.css`; HTMX 1.9.12, Alpine 3.14.1,
  Cytoscape 3.30.2 and Leaflet 1.9.4 are vendored under `static/vendor/`.
- Added `docs/COOLIFY_DEPLOY.md` (resource setup, env table, volumes, backups, restore, rollback)
  and `scripts/backup.sh` / `scripts/restore.sh`.
- Verified locally: `docker compose up --build` starts web+db, migrations apply, superuser is
  created, `collectstatic` copies 139 files, `/healthz/` returns 200, and requests with
  `X-Forwarded-Proto: https` are treated as secure.

## Phase 2 - elections, history, relationships, corrections (2026-12-16)
- Models: `ElectionResult` (candidate name as reported or a linked politician, votes, share, rank,
  declared winner; one winner per electorate enforced by a partial unique constraint), `ElectionImportBatch`
  and `ElectionImportError` (per-row error report), `Coalition` + dated `CoalitionMembership`,
  `PoliticalRelationship` (claim basis + evidence type + source link + strength 1-5, no self-links).
- Import service `apps/politics/services/election_import.py`: CSV and XLSX, header aliases, per-cell
  validation (numbers, dates, yes/no, vote share range), unknown electorate/party/politician reported
  rather than guessed, duplicate winners rejected inside the file and against the database, dry-run mode.
  Imported rows are always created as *pending review*, never public.
- `apps/politics/services/history.py`: seat totals derived from verified `ParliamentaryMembership` rows and
  the party affiliation in force on a chosen date; coalition seats; party seat history; electoral
  popularity kept separate from parliamentary seats. No constants anywhere.
- Views/templates: landscape, party list/detail (seat history, popularity, coalition history), politician
  list/detail (party history, service, results, relationships), electorate list/detail, election list/detail,
  coalition list/detail, relationship list with claim-basis filter, import upload + import report.
- Corrections and right-of-reply are now rendered on every record page through a shared inclusion tag;
  analyst notes render only for roles with `can_view_analyst_notes`.
- Fixed: correction/right-of-reply target now uses the `app.model` label (`ct`) instead of a content-type
  primary key, so public forms cannot be tricked into targeting non-public models.
- Tests: 27 politics tests (seat arithmetic from verified data only, affiliation-as-of-date, import happy
  path/partial/failure/dry-run/duplicate winners/xlsx, role gating, audit log, correction and reply
  publication, analyst-note isolation). Whole suite: 33 tests green.
- Verified in the running container: seeding one verified MP gives a 1-seat landscape; an imported result
  stays invisible on the public election page while pending.
