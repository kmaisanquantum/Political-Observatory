# PNG Political Observatory (PNGPO)

Evidence-driven political intelligence platform for Papua New Guinea: a Django monolith (one app, one auth system, one PostgreSQL database).

**Status: Phase 1 (Foundation) + the first slice of Phase 2.** Later modules appear in the navigation marked `P<n>` and are not implemented yet. No political data is bundled: nothing is hardcoded, and the dashboard counts only records marked *Verified*.

## What exists now
- Custom user model with 8 roles (`apps/accounts`); self-signup creates Public Users only.
- Role-based admin: editors cannot self-verify; only Analyst/Admin/Super Admin can verify. Analyst notes are hidden from public users.
- Provenance base model on every core record: source, source reference, verification status, verifier, creator, timestamps.
- Automatic audit log (create/update/delete with field-level diffs, acting user) - viewable by admins.
- Schema: Province, Electorate, PoliticalParty, Politician, PartyMembership (historical, never overwritten), ParliamentaryTerm (seat count configurable), ParliamentaryMembership, Election, Source registry.
- Public pages: dashboard, party list, politician list/detail with HTMX search.
- Docker Compose (PostGIS, Gunicorn, Nginx), `.env.example`, tests.

## Quick start (local, SQLite)
```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export DJANGO_DEBUG=1 DB_ENGINE=sqlite
python manage.py makemigrations accounts core politics   # see note below
python manage.py migrate
python manage.py createsuperuser
python manage.py test
python manage.py runserver
```
**Note:** migration files were not generated in the environment this code was written in (Django could not be installed there, and the tests have not been run). Run the `makemigrations` line above once, run the tests, and commit the generated `migrations/` folders.

## Docker / Ubuntu deployment
```bash
cp .env.example .env     # set DJANGO_SECRET_KEY and POSTGRES_PASSWORD
docker compose up -d --build
docker compose exec web python manage.py createsuperuser
```
Put TLS in front (e.g. Caddy/Certbot) and set `DJANGO_CSRF_TRUSTED_ORIGINS`.

## Backup and restore
```bash
docker compose exec -T db pg_dump -U pngpo pngpo > backups/pngpo_$(date +%F).sql
docker compose exec -T db psql -U pngpo pngpo < backups/pngpo_YYYY-MM-DD.sql
```
Also back up the `media` volume.

## Environment variables
See `.env.example`. `DJANGO_SECRET_KEY` is required when `DJANGO_DEBUG=0`.

## Known gaps / decisions
- Tailwind, HTMX and Alpine load from CDNs for now; self-host or build before production.
- Rate limiting is not implemented yet (Phase 7). 
- `/media/` is served publicly by Nginx (fine for photos). Before storing evidence documents, add a protected download view.
- Self-registered public users and Premium/Journalist tier gating are defined as roles but no gated content exists yet.
- Phases 3-7 (power brokers, forecasting, elections analytics, accountability, procurement, AI/RAG, reports) are not built.

## Roadmap
Phase 2 remainder (election results import, relationships) -> 3 power/forecasting -> 4 elections/movements -> 5 accountability/money -> 6 ingestion/AI -> 7 reports/hardening. Evidence rules: allegations are never treated as findings; inferred relationships must be labelled separately from verified ones.
