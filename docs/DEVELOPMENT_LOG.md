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
