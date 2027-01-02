# Workforce Matching

Workforce Matching is a Django REST Framework and PostgreSQL workforce-matching
platform connecting blue-collar and local-service workers with employers in
Nepal, using structured skills, location, availability, experience,
preferences, and reliability indicators. Recommendations are transparent and
explainable - every match score comes with a plain-language breakdown, never
a black-box model.

## Local Development

For the full, copyable, fresh-clone setup sequence (backend **and**
frontend, PostgreSQL, seeding, and troubleshooting) see
**[`docs/DEVELOPMENT_SETUP.md`](docs/DEVELOPMENT_SETUP.md)**. The
condensed backend-only version below still works, but the full guide is
kept up to date first.

Team members setting up the ESCO and optional Gemini integrations should use
**[`docs/TEAM_SETUP.md`](docs/TEAM_SETUP.md)**. It covers per-developer API
keys, checksum-verified ESCO acquisition/import, and clean-checkout testing;
Gemini remains disabled by default.

For a quick Windows demo using local PostgreSQL, see
[`setup.md`](setup.md). Production operators should follow
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md); defense-report figures should
follow [`docs/DEFENSE_SCREENSHOTS.md`](docs/DEFENSE_SCREENSHOTS.md).

## Implemented features

- **Accounts** - custom `User` model (username + unique phone number),
  JWT authentication (login/refresh/logout with blacklisting), worker/employer
  roles, manual contact verification via the Django admin.
  Send a phone number, email, or username in the login API's `username` field.
  Exact usernames take priority. Email lookup ignores case and requires a
  single matching account. For shared addresses, use a phone number or username.
- **Profiles** - worker and employer profile CRUD; PAN/VAT format validation;
  validated Worker profile-photo upload; auto-generated Worker CV (HTML
  preview and PDF download, in English or Nepali) built entirely from stored
  profile fields.
- **Skill discovery** lets workers compare ranked English and Romanized
  Nepali matches before saving. Both `wiring ghar` and `wiring at house`
  find **House Wiring**. Choose a result by ID or select **Not the job I
  was looking for** to queue the original wording for admin review. Save
  the Skills section to apply the choice.
- **Jobs** - job-post CRUD with required/preferred skills stored separately,
  active/closed status, employer-ownership permissions, worker job browsing,
  category/subcategory/availability/Haversine-distance filtering in both
  directions (worker-to-job and job-to-worker).
- **Applications** - duplicate-prevention, an enforced application-status
  state machine (worker withdrawal; employer shortlist/contact/reject/hire/
  complete), and post-completion ratings in both directions with an
  aggregate rating summary per user.
- **Recommendations** - an explainable hybrid scoring engine: required-skill
  coverage + cosine similarity over binary skill vectors, Haversine-distance
  falloff, experience scoring, wage/travel-radius preference scoring, and a
  cold-start-safe reliability score, combined into a configurable weighted
  final score with deterministic, human-readable reasons/warnings. Also
  includes opportunity advisory: near-miss job detection and ranked
  missing-skill suggestions for a worker.
- **Demo data** - a single idempotent management command
  (`seed_demo`, see below) that builds a complete, coherent demonstration
  dataset exercising every feature above.

## Technology stack

- Python 3.12
- Django 6.0 / Django REST Framework
- PostgreSQL
- Simple JWT (`djangorestframework-simplejwt`)
- RapidFuzz (fuzzy skill matching)
- ReportLab (portable styled CV PDF generation)
- WeasyPrint (optional HTML-to-PDF rendering)
- django-cors-headers

## Prerequisites

- Python 3.12+
- PostgreSQL 14+ (running locally or reachable over the network)
- Optional: the system libraries used by WeasyPrint for exact HTML-to-PDF
  rendering (Pango, HarfBuzz). The styled ReportLab renderer works for English
  without them, but Nepali CVs need them. On Debian/Ubuntu:
  ```bash
  sudo apt-get install libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libharfbuzz-subset0
  ```

## Repository structure

```
workforce-matching/
├── backend/                 # Django project
│   ├── config/               # Settings, root URLconf, WSGI/ASGI, test_settings
│   ├── accounts/              # Custom User model, auth endpoints, seed_demo command
│   ├── profiles/              # Worker/employer profiles, CV generation
│   ├── taxonomy/              # Categories, subcategories, skills, aliases, seed_taxonomy
│   ├── jobs/                  # Job posts, filtering services
│   ├── applications/          # Applications, state machine, ratings
│   ├── recommendations/       # Hybrid scoring engine, opportunity advisory
│   └── manage.py
├── docs/
│   ├── IMPLEMENTATION_PLAN.md  # Original six-week scope
│   ├── DEFERRED_SCOPE.md       # What's implemented vs. deferred (Phase 4)
│   ├── DEMO_SCRIPT.md          # Step-by-step demonstration walkthrough
│   └── postman/                # Postman collection, environment, walkthrough
├── frontend/                 # React + TypeScript + Vite client (see docs/DEVELOPMENT_SETUP.md)
├── .env.example
├── requirements.txt            # Direct dependencies
├── requirements-embeddings.txt # Optional local E5 model
└── constraints.txt             # Exact versions of indirect dependencies
```

## Setup

### 1. Clone and create a virtual environment

```bash
cd workforce-matching
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt -c constraints.txt
```

### 3. Configure environment variables

Copy the example file and fill in real local values - **never commit `.env`**:

```bash
cp .env.example .env
```

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Django's cryptographic secret key. Generate your own (e.g. `python -c "import secrets; print(secrets.token_urlsafe(50))"`) - do not reuse the example value anywhere. |
| `DJANGO_DEBUG` | `True` for local development. **Must be `False` in production.** `seed_demo` refuses to run when this is `False` (see below). |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated backend hostnames, without schemes. Required when `DJANGO_DEBUG=False`. |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL connection settings. |
| `DATABASE_URL` | Optional production PostgreSQL URL; takes precedence over the separate `DB_*` variables. |
| `CORS_ALLOWED_ORIGINS` | Comma-separated list of origins allowed to call the API (e.g. a local frontend dev server). No wildcard is used. |
| `CSRF_TRUSTED_ORIGINS` | HTTPS backend/admin origins trusted for CSRF-protected form submissions. |
| `DB_SSL_REQUIRED` | Set `True` when the production PostgreSQL provider requires TLS. |
| `DJANGO_MEDIA_ROOT`, `DJANGO_SERVE_MEDIA` | Persistent upload path and small-deployment media serving switch. See the deployment guide before enabling. |
| `SKILL_MATCH_THRESHOLD` | Optional. RapidFuzz confidence (0-100) above which a fuzzy skill match is auto-accepted. Defaults to `85`. |
| `RECOMMENDATION_MAX_DISTANCE_KM` | Optional. Distance at which the distance score reaches 0. Defaults to `20`. |
| `RECOMMENDATION_NEAR_MISS_MIN_SCORE` / `_MAX_SCORE` | Optional. Inclusive final-score range treated as a "near miss" by the opportunity advisory. Defaults to `40` / `75`. |

### 4. Create the PostgreSQL database

```bash
sudo -u postgres psql -c "CREATE DATABASE workforce_matching_db;"
sudo -u postgres psql -c "CREATE USER workforce_matching_user WITH PASSWORD 'your-postgresql-password';"
sudo -u postgres psql -c "GRANT ALL PRIVILEGES ON DATABASE workforce_matching_db TO workforce_matching_user;"
```

Match the database/user names and password to whatever you put in `.env`.

### 5. Run migrations

```bash
cd backend
python manage.py migrate
```

### 6. Seed data

Two management commands are available, and can be run independently or
together:

```bash
# Taxonomy only (categories, subcategories, skills, aliases) - no accounts, jobs, or applications.
python manage.py seed_taxonomy

# Nepali display names of that taxonomy. Keeps names edited in the admin.
python manage.py load_taxonomy_translations

# A full demo dataset: taxonomy (via seed_taxonomy) + a superuser, verified
# and pending employers, four workers with varied skills/experience/
# location/availability/reliability, active jobs across every subcategory,
# applications in several valid states, a completed application rated in
# both directions, and one unmatched skill term for admin review.
python manage.py seed_demo
```

Run `migrate` and `seed_taxonomy` on an existing checkout to load the expanded
catalog of 376 skills and 536 aliases. The migration normalizes label spacing
and prevents case-only duplicates within a category or trade. Alias phrases
remain globally unique. If existing labels conflict, the migration reports
their IDs for review and leaves the original records intact.

**Matching behavior** — Exact names and aliases take priority. For a phrase
of two or more meaningful words, word order and connectors such as `at`,
`the`, `ko` and `ma` can vary. Reordered or fuzzy matches need a five-point
lead to qualify for automatic assignment. Previewing a phrase never writes
to a profile or the admin queue. Scores measure text similarity. A tie or
a partial match can be chosen manually. Saving an unresolved phrase sends
it for review.

`seed_demo` is **idempotent** - safe to run as many times as you like. It
prints a summary of what was created vs. already up to date, plus every demo
account's username and shared password. It refuses to run when
`DJANGO_DEBUG=False` (pass `--force` only if you are certain the target
database is not production - you should not need this for local development).

### 7. Create an admin account (if you skipped `seed_demo`)

`seed_demo` already creates a superuser (`demo_admin`, printed at the end of
the command). If you'd rather create your own instead:

```bash
python manage.py createsuperuser
```

### 8. Run the development server

```bash
python manage.py runserver
```

The API is now available at `http://127.0.0.1:8000/`, and the Django admin
at `http://127.0.0.1:8000/admin/`.

## API base paths

All endpoints are namespaced under `/api/`:

| Path | App |
|---|---|
| `/api/auth/` | Registration, login, token refresh, logout, `/me/` |
| `/api/profiles/` | Worker/employer profile CRUD, CV preview/PDF |
| `/api/taxonomy/` | Categories, subcategories, skills, taxonomy tree and bounded job-category inference |
| `/api/jobs/` | Job CRUD, public browsing, candidate listing |
| `/api/applications/` | Apply, status transitions, ratings |
| `/api/recommendations/` | Worker-to-job / job-to-worker recommendations, opportunity advisory |
| `/api/health/`, `/api/readiness/` | Process liveness and database readiness probes |
| `/admin/` | Django admin |

## Postman collection

Located at `docs/postman/`:

- `Workforce_Matching_API.postman_collection.json` - a curated core-API
  regression collection (the application test suites remain the authoritative
  coverage for newer endpoints and UI workflows).
- `Workforce_Matching_Local.postman_environment.json` - matching environment
  (local-only demo credentials).
- `POSTMAN_WALKTHROUGH.md` - setup, run order, and a fresh-database manual
  verification step (an employer must be verified before it can post jobs).

To run it: import both JSON files into Postman, select the **Workforce Matching
Local** environment, confirm `base_url` matches your running server, then
follow the run order in `POSTMAN_WALKTHROUGH.md`.

## Running tests

```bash
cd backend
python manage.py test --settings=config.test_settings --keepdb
```

`config.test_settings` swaps in a fast, intentionally-insecure password
hasher so fixture users don't pay real PBKDF2 cost on every test; `--keepdb`
reuses the test database between runs instead of rebuilding it each time.

To run one app's tests only:

```bash
python manage.py test accounts --settings=config.test_settings --keepdb
```

Or a focused class/method:

```bash
python manage.py test accounts.tests.SeedDemoCommandTests --settings=config.test_settings --keepdb
```

Frontend verification:

```bash
cd frontend
npm ci
npm run lint
npm test
VITE_API_BASE_URL=http://127.0.0.1:8000 npm run build
```

## Production deployment

Production support includes Gunicorn, WhiteNoise-managed static files,
PostgreSQL `DATABASE_URL` support, HTTPS/cookie hardening, strict host/secret
validation, health/readiness probes, baseline API throttling, structured
console logs, a `Procfile`, SPA rewrite/security-header files, and CI. The
exact build/release/start commands and required environment variables are in
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).

Deployment-ready configuration is not the same as a provisioned production
system: database backups, domains/TLS, persistent media, edge rate limiting,
monitoring, privacy policy, and staging smoke tests remain operator tasks.

## Known limitations and deferred scope

See [`docs/DEFERRED_SCOPE.md`](docs/DEFERRED_SCOPE.md) for a full breakdown
of implemented, partially-implemented, and intentionally-deferred features
(complaints, trusted-worker rehiring, notifications, advanced analytics,
document uploads, embeddings/NLP, and more).

The `frontend/` directory contains a working React + TypeScript + Vite
client (see [`docs/DEVELOPMENT_SETUP.md`](docs/DEVELOPMENT_SETUP.md) to run
it locally); the API itself remains independently usable and demonstrated
via Postman/curl and the Django admin.

## Common setup problems and fixes

| Problem | Fix |
|---|---|
| `django.db.utils.OperationalError: connection to server ... failed` | PostgreSQL isn't running, or `DB_HOST`/`DB_PORT` in `.env` don't match. Confirm with `pg_isready` or `sudo systemctl status postgresql`. |
| `django.db.utils.OperationalError: password authentication failed` | `DB_USER`/`DB_PASSWORD` in `.env` don't match the database role you created. |
| `KeyError: 'DJANGO_SECRET_KEY'` (or `DB_NAME`, etc.) on startup | `.env` is missing or not in the repository root (`config/settings.py` loads it from `BASE_DIR.parent / ".env"`, i.e. `workforce-matching/.env`, not `backend/.env`). |
| `seed_demo` raises `CommandError: ... refuses to run with DEBUG=False` | Set `DJANGO_DEBUG=True` in `.env` for local development, or pass `--force` if you are certain the database is not production. |
| WeasyPrint import/PDF errors (`OSError: cannot load library ...`) | Leave `CV_PDF_ENGINE=auto` to use the portable styled renderer, or install the optional system libraries listed under Prerequisites for WeasyPrint. |
| Job creation returns `403 Forbidden` for an employer that should be allowed | Only employers with `verification_status = VERIFIED` may create jobs (`IsVerifiedEmployer`). Verify the employer through the Django admin, or run `seed_demo`, which seeds an already-verified employer. |
| Tests are slow / hang on user creation | Make sure you passed `--settings=config.test_settings` - it swaps in a fast password hasher; without it, hundreds of fixture users each pay real PBKDF2 cost. |
| Re-running `seed_demo` seems to create duplicate-looking jobs/applications | It shouldn't - every record is matched by a natural key (username, employer+title, worker+job) via `get_or_create`/`update_or_create`. If you see unexpected duplicates, check whether they predate `seed_demo` (e.g. from earlier manual testing or a Postman run) rather than being created by it. |
