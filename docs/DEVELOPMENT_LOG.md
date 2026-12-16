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

## Phase 3 - power, influence and government formation (2026-12-16)
- `PoliticalRelationship` graph: `/power-brokers/` (Cytoscape 3.30.2, vendored) with filters by claim basis
  and relationship type; `/api/graph/` returns nodes/edges JSON; person-centred explorer
  `/power-brokers/person/<id>/` builds an ego network at 1-3 steps. Public graph uses verified edges only;
  analysts may opt into unreviewed records with `?include_pending=1`.
- `InfluenceDimension` (configurable key/label/weight/active/order), `InfluenceAssessment` (draft ->
  submitted -> approved/rejected, author + approver, methodology version, limitations) and `InfluenceScore`
  (0-100 per dimension with rationale, evidence reference, source link). Weighted mean plus coverage is
  shown; a database constraint forbids `approved` without an approver and the service forbids self-approval.
  `/methodology/` publishes the dimensions, weights, workflow and limitations.
- `GovernmentFormationScenario` (A incumbent, B opposition, C realignment, D kingmaker) with editable JSON
  assumptions and `Forecast` snapshots. Seat totals come from verified memberships; blocs default to the
  recorded governing/opposition coalition and can be overridden per scenario. Probability is
  `sigmoid(slope × (bloc share − threshold))` for A/B/C and `P(bloc below threshold) × P(largest rival below
  threshold)` for D. Minimum verified coverage, effective-seats factor and seat transfers are configurable.
- "Insufficient data" is returned with a reason when there are no verified seats, when coverage is below the
  configured minimum, or when no bloc can be resolved. Analysts edit assumptions at
  `/government-formation/<id>/edit/`; each save stores a new snapshot. `/government-formation/compare/`
  shows all scenarios side by side.
- Tests: 30 new tests (weighted scoring, coverage, approval workflow and self-approval block, public
  visibility, graph filters and ego-network depth, probability monotonicity under changed assumptions,
  seat transfers, insufficient-data paths, snapshot creation, role gating). Whole suite: 63 tests green.
- Verified in the container: seeded relationship appears in the graph API; a scenario on a term with 1 of 118
  seats verified correctly reports "insufficient data" and the reason instead of a probability.

## Phase 4 - elections, electorates, movements and the workspace (2026-12-16)
- `apps/politics/services/analytics.py`: per-party contests, declared wins, votes and vote share from verified
  results, seat change against the previous verified election, and verified parliamentary seats in a
  separate column. The two measures are never combined; missing comparisons show "—".
- `ElectorateBoundary` stores imported GeoJSON geometry (Polygon/MultiPolygon, validated) per electorate.
  `import_electorate_boundaries` reads a FeatureCollection, matches by `properties.name` or `electorate_id`,
  reports unknown or ambiguous electorates and invalid geometry, supports `--dry-run`, and leaves every import
  pending review. `/electorates/map/` renders verified boundaries with Leaflet 1.9.4 (vendored);
  `/api/electorates/geojson/` serves the FeatureCollection.
- `PartyMovement` covers defections, mergers, splits, coalition joins/leaves, leadership changes, party
  formation and dissolution with dated evidence. Database constraints require a person and destination for a
  defection, both parties for a merger, a coalition for coalition events and a new leader for a leadership
  change. `/movements/` renders a year-grouped timeline with a kind filter.
- `ElectionWorkspace` holds configured dates (writ, nominations, polling), a linked term/election, focus
  electorates and free-form settings. `workspace_readiness` reports verified electorate coverage, verified
  seat coverage, published scenarios, relationship coverage and pending imports as ready/gap checks. The page
  shows a countdown, the dates and the gaps; it never predicts a result. A 2027 workspace is a record an
  analyst creates — no dates or outcomes ship with the code.
- Tests: 22 new tests (verified-only analytics, seat change, separation of seats and votes, boundary import
  happy path/unknown electorate/invalid geometry/dry run/pending visibility, movement constraints and
  filtering, workspace readiness, date ordering, unverified workspace hidden). Whole suite: 85 tests green.
- Verified in the container: all Phase 4 routes return 200 and the GeoJSON endpoint returns an empty
  FeatureCollection until boundaries are verified.

## Phase 5 - accountability, public money, performance, media and risk (2026-12-16)
- New app `apps/accountability`: `Investigation`, `AccountabilityRecord`, `CourtCase`, `AuditReport` share the
  eight-stage `Stage` classification (allegation, reported concern, investigation commenced, official
  findings, court proceedings, conviction, acquittal, dismissed/withdrawn). Enforced twice: a model `clean()`
  and a database check constraint forbid a finding on an allegation; official findings and convictions
  require finding text; a conviction must link to a court case; investigations cannot record convictions or
  acquittals; a decided case needs a decision date; every court record and audit report must cite a
  documentary reference. Audit reports cannot be recorded at the allegation stage.
- Money chain: `GovernmentDepartment`, `BudgetAllocation`, `PublicProject`, `Contractor`,
  `ProcurementContract` and `AuditReport` with `AuditContractLink`. A procurement record cannot be saved
  without an `evidence_reference`, an audit report cannot be saved without one, and a chain link needs its
  own page/paragraph reference. `/public-money/projects/<id>/` renders the chain and states explicitly when
  no audit record links to a contract.
- `PolicyCommitment` and `PerformanceAssessment` with the six statuses, evidence and a review date. In
  progress, delayed and completed assessments require evidence; unable to verify does not.
- New app `apps/intelligence`: `PublicStatement` (paraphrase plus an optional quote capped at 600 characters)
  and `NewsArticle` (title, publication, URL, date, 500-character note, no body field — media is linked, never
  republished). `PoliticalRisk`, `RiskIndicator`, `RiskIndicatorReading` and `IntelligenceAlert`: the score is
  a weighted mean of the latest reading per active indicator with inverted-indicator support, configurable
  thresholds per risk (defaults in settings), and a minimum coverage rule that withholds the score as
  "insufficient data". `evaluate_risk_alerts` (and an admin action) raises an alert only when the level
  changes and stores the readings that triggered it. Alerts are internal: the list requires an analyst role
  and they are hidden from public risk pages.
- Tests: 40 new tests (stage rules and DB constraints, evidence requirements across the chain, chain view
  rendering with and without links, verified-only sums, performance evidence rules, media caps, risk scoring,
  thresholds, inversion, coverage, alert deduplication, internal alert access). Whole suite: 125 tests green.
- Verified in the container: every Phase 5 route returns 200; `/risk/alerts/` redirects anonymous users.

## Phase 6 - ingestion, search and the AI assistant (2026-12-16)
- Extraction (`apps/core/services/extraction.py`): PDF via pypdf, DOCX via python-docx (paragraphs and tables),
  XLSX via openpyxl, CSV, HTML (scripts and styles stripped), JSON, plain text and Markdown. Images and scanned
  PDFs use Tesseract only when `OCR_ENABLED=1`; otherwise the document records a clear "OCR is disabled"
  failure instead of silently storing an empty document. Every failure is written to `Document.extraction_error`.
- Storage (`apps/core/services/documents.py`): extension and size validation from settings, SHA-256 duplicate
  detection that flags (not blocks) a re-upload, chunking with overlap for retrieval, and approval that flips
  a document to approved + verified in one step. Analyst approval is the only path to publication.
- Review UI: `/sources/` registry (add requires the robots/copyright note for any URL), `/documents/upload/`,
  `/documents/` queue, `/documents/<id>/` metadata and extracted text, and `/documents/<id>/download/` — a
  login-protected download limited to analysts unless the document is explicitly public evidence.
- Search (`apps/core/services/search.py`): PostgreSQL full-text (`SearchVector`/`SearchRank`, websearch query)
  with a portable `icontains` fallback, plus natural-language term extraction for chunk retrieval. Public
  search only ever sees approved, verified documents. The site search page now includes evidence documents.
- LLM layer (`apps/intelligence/services/llm.py`): OpenAI-compatible, Anthropic and Ollama providers chosen by
  env vars, with timeouts, error mapping to `LLMUnavailable`, and no bundled keys. No provider means no call.
- Assistant (`apps/intelligence/services/assistant.py`): retrieves chunks, builds numbered document context
  with dates, and enforces its rules in code, not only in the prompt: citation markers are validated against
  the supplied documents and invented markers are stripped and reported; an empty retrieval states that the
  documents do not establish the answer; a provider failure or absent provider falls back to document search
  and says so. The prompt requires Facts/Interpretation separation and forbids guilt statements.
- Commands: `collect_sources` (robots.txt checked and fail-closed, refuses sources with no recorded
  robots/copyright note, stops on 401/403/429 without retrying with credentials, caps page size, stores every
  fetch as pending review) and `process_documents`. Both are suitable for Coolify Scheduled Tasks.
- `Source.robots_policy` widened to a text field (migration `core.0003`) so a real policy note fits.
- Tests: 44 new tests (extraction per format, OCR-disabled behaviour, chunking, duplicate detection, size and
  type rejection, approval flow, role gating on upload/queue/review/download, public-evidence downloads,
  robots-note validation, approved-only search, site search, provider selection and error mapping, assistant
  fallback, citation validation, invented-citation stripping, provider failure, robots refusal, blocked
  responses). Whole suite: 169 tests green.

## Phase 7 - reports, hardening and backup (2026-12-16)
- New app `apps/reporting`: `Report` with nine kinds (Weekly Situation, Power and Influence, Government
  Formation Forecast, Party Performance, Election Intelligence, Corruption and Accountability, Public
  Expenditure, Risk Assessment, Custom), executive summary, findings with links, sources, confidence and a
  confidence note, publication date, and an access level (public, premium, journalist). Drafts are visible
  to their editors and analysts; publishing requires a verifier and stamps the publication date.
- Builders (`apps/reporting/services/builders.py`) read verified records only. Empty data produces an
  "Insufficient data" finding rather than zeros, expenditure sums exclude unverified amounts, risk rows
  show "insufficient data" when coverage is short, and the corruption report restates that an allegation is
  not a finding. A custom report requires an analyst-written title, summary and sources.
- Exports (`apps/reporting/services/exports.py`): HTML via the detail view, PDF via reportlab, Excel via
  openpyxl (Summary / Findings / Sources sheets) and CSV. Downloads are login-protected, access-level
  checked, rate limited by middleware and written to the audit log.
- Rate limiting: middleware prefixes corrected to cover `/ai-analyst/` (the assistant bucket) as well as
  `/api/`, `/documents/` and `/reports/`; login and signup remain throttled in their views. The duplicate
  in-view check on report downloads was removed so each request counts once.
- Security review: CSRF enforcement is tested on login, signup, publish and document review; every
  analyst-only route is tested against anonymous and public accounts; every public route is tested to
  render for anonymous users; audit-log coverage is tested for provenance models, sources, documents,
  report publication and downloads; `requirements.txt` is asserted to be fully pinned.
- Backup and restore: `apps/core/services/backup.py` writes a portable logical backup (dumpdata, manifest
  with per-model counts and a SHA-256, media archives), verifies checksums and fixture parsing, and restores
  with an optional dry run. Commands `backup_database`, `verify_backup`, `restore_database`; scripts
  `backup.sh` (retention, optional S3), `restore.sh` (verify, safety backup, restore), `pg_backup.sh`.
  Runbook in `docs/BACKUP_RESTORE.md`; the round trip is tested end to end.
- Methodology page extended with risk scoring, reports and the document/assistant limitations; Coolify
  runbook gained the scheduled-task table, the new backup/restore commands and extra env vars.
- Tests: 43 new tests (report builders, permissions and access levels, exports, publish flow, CSRF,
  permission coverage, audit coverage, dependency pinning, rate limits, backup/restore round trip,
  tamper detection, dry run). Whole suite: 212 tests green.
- Verified in the container: every route returns 200 (analyst routes redirect anonymous users), `/healthz/`
  reports the database ok, a report generated in the container publishes and exports to PDF/XLSX/CSV.
- Mobile layout checked with headless Chromium at 390 px: the navigation collapses to a menu button, cards
  stack, and tables scroll inside their containers without page-level horizontal overflow.

## Acceptance checks (2026-12-16)
- Added `apps/accounts/tests.py` (12 tests) so the auth and role matrix is covered directly: default public role,
  each capability property per role, staff/superuser synchronisation on save and demotion, signup always creating a
  public account with no role field exposed, weak-password rejection, and login/logout round trips with `next`.
- Test counts by app: accounts 12, core 26, politics 79, accountability 40, intelligence 44, reporting 23 — 224 total.

## Deployment blocker fixes (2026-12-16)
- Reported symptom: a Coolify deployment did not come up. Three causes were removed from the stack:
  1. `docker-compose.yml` pinned `image: pngpo-web:latest`, so Coolify could try to pull an image that only ever
     existed locally. The build now uses the tag Coolify assigns.
  2. The compose file pinned `name: pngpo`, overriding the Compose project name Coolify manages and making its
     container discovery unreliable. Removed; containers now follow the resource name.
  3. `ALLOWED_HOSTS` did not include the public domain, which turns every proxied request into a 400
     `DisallowedHost` and fails the health check. `apps/core/deploy.py` now reads `COOLIFY_FQDN`, `COOLIFY_URL`,
     `SERVICE_FQDN_WEB` and `SERVICE_URL_WEB`, and `config/settings.py` adds those hosts to `ALLOWED_HOSTS` and their
     https origins to `CSRF_TRUSTED_ORIGINS`.
- Added `manage.py deploy_check` for Coolify's Pre-deployment Command: it fails with an actionable message for
  DEBUG on, a missing or short secret key, empty or wildcard hosts, missing/scheme-less CSRF origins, a wrong
  proxy header, an unreachable database, unwritable media directories or a missing static root.
- `docs/COOLIFY_DEPLOY.md` gained a pre-deployment step and a troubleshooting table mapping the usual Coolify
  messages (`required variable POSTGRES_PASSWORD is missing a value`, `pull access denied`, `Invalid HTTP_HOST`,
  `CSRF verification failed`, `Database not reachable`, volume permission errors, Traefik 404) to their fixes.
- Verified: 229 tests green; the stack rebuilt under the default project name, both containers report healthy and
  `/healthz/` returns ok; `deploy_check` passes inside the container.

## Account administration from the command line (2026-12-16)
- `ensure_superuser` only creates the env-defined account and never modifies an existing one, which left operators
  without a way to set a role or reset a password for a username that already existed (for example after the first
  deploy created `admin`). Added `manage.py create_user --username … --role … [--password … --reset-password]`:
  it creates the account when missing, updates role/email/organisation when present, and only replaces the password
  when `--reset-password` is passed, so a routine role change cannot silently lock someone out. `--dry-run` reports
  the intended action without writing.
- `User.save()` remains the single place that derives `is_staff`/`is_superuser` from the role, so the command sets
  only the role.
- Five tests cover creation, the password-preserving update, the explicit reset, the missing-password error and
  dry-run. Full suite: 234 tests green; verified against the built container image.

## Deployment runbook accuracy pass (2026-12-16)
- The env table still described the pre-fix behaviour: it listed `DJANGO_ALLOWED_HOSTS` as required and gave
  `openai` as the `LLM_PROVIDER` default. Both corrected (hosts are derived from Coolify's own variables; the
  provider defaults to `none`, which is what the assistant falls back from anyway).
- New section 7 documents the account model that caused confusion on the live deployment: `ensure_superuser` is
  idempotent and never modifies an existing username, so `create_user` is the tool for additional administrators,
  role changes and deliberate password resets. The README operations table points at it too.
- Verified the live deployment after merging PRs 1-3: `/healthz/` returns `{"status":"ok","database":"ok"}` and
  `/`, `/accounts/login/`, `/methodology/` all return 200 on https://politics.dspng.tech.
