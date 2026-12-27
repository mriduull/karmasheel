# Production deployment guide

This repository is prepared for a conventional two-service deployment:

- `frontend/`: a React/Vite static site (the canonical user interface)
- `backend/`: a Django/Gunicorn API and admin service
- PostgreSQL: the production database
- persistent media storage: required if profile-photo uploads are enabled

The Django root returns an API index when `DEBUG=False`; the older
Django-rendered demonstration interface is local-debug-only. Do not deploy
SQLite, Vite's development server, or Django's `runserver`.

## 1. Required production services

Provision:

1. An HTTPS static-site service for `frontend/dist`.
2. An HTTPS Linux web service for Django with Python 3.12.
3. PostgreSQL with automated backups and TLS where supported.
4. A persistent disk mounted to the Django service for profile photos, or an
   object-storage integration before scaling beyond one instance.

Use separate hostnames such as:

```text
https://app.example.com       React frontend
https://api.example.com       Django API and admin
```

For `CV_PDF_ENGINE=weasyprint`, install Pango and HarfBuzz in the backend
image. On Debian/Ubuntu-based hosts:

```bash
apt-get update && apt-get install -y \
  libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libharfbuzz-subset0 \
  fonts-dejavu-core
```

The Nepali font (Noto Sans Devanagari, SIL Open Font License) is part of the
repository, in `backend/profiles/fonts/`.

If the provider cannot install those libraries, `CV_PDF_ENGINE=basic` selects
the portable ReportLab renderer. It cannot show Nepali: the download of a CV
in Nepali, or of an English CV that contains any Nepali, returns 503 with an
explanation, never a PDF with black boxes.
`CV_PDF_ENGINE=browser` is for development and is refused when `DEBUG` is off.

### Which PDF engine shows Nepali

| Engine | Used for | A CV in Nepali, or one that contains Nepali |
|---|---|---|
| ReportLab (`basic`) | The Render deployment: `render.yaml` sets it | **No PDF: the download returns 503** |
| WeasyPrint (`weasyprint`) | Self-managed hosting, as in the example settings below | Shown with the bundled font |
| Chrome or Edge (`browser`) | Development only; refused when `DEBUG` is off | Shown with the bundled font |

So a CV in Nepali can never be downloaded on Render today, even if everything
the worker wrote is in Latin letters. The preview works, and the message offers the
English CV if that one can be made. Changing that needs WeasyPrint's
native libraries there, which is untested; see "WeasyPrint on Render" below.

### Nepali font in browser-made PDFs

The template that WeasyPrint and the browser share lists the bundled font first and
limits it to Devanagari with `unicode-range`, so English keeps DejaVu Sans. Keep that
order. When the bundled font came after DejaVu Sans and Arial, Chrome drew some Nepali
text, always including the bold name in our checks, as empty boxes. Chrome 149 and 159
both did this, but only on computers without a Nepali font of their own. WeasyPrint was
not affected, and ReportLab does not use the template. Why Chrome skips the font is not
known.

The ranges hold every character of the bundled font that Unicode assigns to Devanagari,
with one exception: the modifier apostrophe U+02BC, which is also used in Latin text and
which DejaVu Sans has.

`BrowserFontTests` lets the browser use only DejaVu Sans, whatever is installed, and
checks the glyphs drawn on the page. Extracted text is not evidence: Chrome also
records it for empty boxes. The check reads the kind of PDF that Chrome makes today and
fails when it meets a structure that it knows it cannot read, such as patterns, reusable
forms, soft masks (transparency), compressed objects or names written with `#` escapes.
It is not a general PDF reader. The tests control fonts with Fontconfig, so they run on
Linux only. The browser renderer on Windows and macOS has not been checked.

### Photo limits

| Upload | Largest size |
|---|---|
| Any | 2 MB, 4096 px per side |
| JPG, PNG | 16 megapixels |
| WebP | 4 megapixels |
| Progressive JPG, 4:2:2 colour | 13.5 megapixels |
| Progressive JPG, 4:4:4 colour | 9 megapixels |
| Progressive JPG, CMYK | 6.75 megapixels |

They keep the extra memory for decoding one photo below 80 MB.

### Known limitation: copying Nepali text from a PDF

Nepali is drawn correctly, but searching a CV or copying text from it is not
always exact. A PDF gives each glyph one text value, while Devanagari reuses the
same vowel-sign glyphs in different combinations. Some signs are therefore
extracted changed, moved or doubled. For example, काठमाडौं (Kathmandu) is shown
correctly but is extracted as काठमाडां. In a check of 26 common words, 17 were not
extracted exactly. Short words such as नेपाल are usually exact.

This affects text search, screen readers and software that reads CVs. It is to be
investigated during the final PDF deployment verification. The tests check the
drawn text separately and do not rely on extraction.

### Python version

`.python-version` in the repository root selects Python 3.12, and
[Render reads it](https://render.com/docs/python-version). A `PYTHON_VERSION`
environment variable on the service would take precedence. `render.yaml` sets none.

This fixes the minor version only. Render uses the newest 3.12 patch release at
build time, and CI also asks for `3.12`, so the exact patch can differ between
Render, CI and a development machine (last tested locally: 3.12.3). To make builds
reproducible, put a full version such as `3.12.N` in `.python-version`, use the
same one in CI, and update both for Python security releases.

### Open deployment blockers

1. **Photo storage.** Render's free plan has no persistent disk, so photos are
   lost on every restart and deployment. `render.yaml` also leaves media serving
   off, so photo links return 404.
2. **Photo privacy.** Where media serving is on, anyone with a photo's link can
   open it without signing in. Names are random, but links can be shared.
3. **WeasyPrint on Render.** Not tested. Render does not list Pango among its
   native packages. Until a test deployment passes, keep the `basic` engine.
4. **E5 model memory.** About 820 MiB per process with the model loaded and
   1.5 GiB with all three indexes, against 512 MB on the free plan. The higher
   memory use of the current library versions was accepted for local development
   only.
5. **Workers' home locations can be inferred.** Do not release employer-facing
   recommendations with real residential locations. Employers see exact distances
   and location-based scores: in a synthetic test, distances from three job
   locations placed a worker within about 2 m. Distance bands alone are not
   enough. Candidate membership, filtering, ranking, bands, scores and
   explanations must be protected together, during road-network routing and
   recommendation integration.
   Phase 3E.3 built this on the routing branch (`ROAD_MATCHING_INTEGRATION.md`,
   section 5). It stays a blocker until that is reviewed and released together with
   the changed employer pages.
   Employers get no routing results, only what workers confirm themselves for a job.

### Photos stored before uploads were re-encoded

`python manage.py normalize_profile_photos` reports which stored photos still
hold original files and lists unused files. `--apply` converts the photos and
permanently deletes the originals. The upload limits apply here too: photos that
are too large to decode safely are listed and left unchanged. Back up the media directory first, and note
that the backup keeps the private metadata.

Photo decoding is limited to one at a time per host through a lock file in the
temporary directory. Several hosts each have their own limit.

## 2. Backend environment

Set these in the hosting provider's secret/environment manager, never in a
committed file:

```dotenv
DJANGO_SECRET_KEY=<unique random value of at least 50 characters>
DJANGO_DEBUG=False
DJANGO_ALLOWED_HOSTS=api.example.com
CORS_ALLOWED_ORIGINS=https://app.example.com
CSRF_TRUSTED_ORIGINS=https://api.example.com
DATABASE_URL=postgresql://<user>:<password>@<host>:5432/<database>
DB_SSL_REQUIRED=True
CV_PDF_ENGINE=weasyprint
DJANGO_MEDIA_ROOT=/var/data/workforce-matching-media
DJANGO_SERVE_MEDIA=True
DJANGO_LOG_LEVEL=INFO
```

If the provider gives separate database fields, omit `DATABASE_URL` and set
`DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, and `DB_PORT` instead.
`DATABASE_URL` takes precedence when both forms exist.

Production defaults already enable HTTPS redirects, secure session/CSRF
cookies, a one-hour HSTS policy, compressed manifest static files, connection
health checks, and baseline API throttling. Keep the application behind the
provider's trusted TLS proxy. Do not enable HSTS subdomains or preload until
every subdomain has been verified as HTTPS-only.

For a small single-instance defense deployment, `DJANGO_SERVE_MEDIA=True`
serves the mounted media directory through Django. The mount must survive
releases and restarts. For multiple instances or meaningful public traffic,
replace this with object storage/CDN; a local filesystem is not shared between
instances.

## 3. Backend build, release, and start commands

Run from the repository root on the hosting service.

Build:

```bash
python -m pip install -r requirements.txt -c constraints.txt
python backend/manage.py collectstatic --noinput
```

Do not install `requirements-embeddings.txt` here: nothing in the deployed application uses it, and
PyTorch adds hundreds of megabytes.

Release/bootstrap, in this order:

```bash
python backend/manage.py migrate --noinput
python backend/manage.py seed_taxonomy
python backend/manage.py load_taxonomy_translations
```

`load_taxonomy_translations` fills in the Nepali display names and keeps edited
ones ([LOCALIZATION.md](LOCALIZATION.md#category-and-skill-names)); it needs no
index rebuild. `seed_taxonomy` is idempotent and loads 15 categories, 61 subcategories,
376 skills and 536 aliases. The label migration reports any conflicting
IDs before enforcing case-insensitive uniqueness. Resolve the flagged
labels and rerun the migration if needed. Existing profile and job links
keep their IDs. If local skill embeddings are enabled, rebuild the local
index with `python backend/manage.py build_embedding_index --corpus local_skill`.
For an existing database, follow [INTEGRATION_ROLLOUT.md](INTEGRATION_ROLLOUT.md).
Never run `seed_demo` or pass its `--force` flag against production.

The public taxonomy lists support gzip and ETag revalidation. Every request
still passes through authentication and throttling. Default per-minute
limits are 90 skill searches, 30 match previews, 6 occupational text analyses
and 20 worker profile writes. A limited request returns HTTP 429 and a
`Retry-After` header. The production-wide limits also apply. See
`.env.example` for the individual rate variables.

Limits use the authenticated user ID or the anonymous client's IP. Set
`API_NUM_PROXIES` only when the trusted proxy chain sets `X-Forwarded-For`
correctly. The default of zero uses the socket peer, so anonymous users
behind a proxy can share a budget. **Set it for production.** The default cache is local to each
process and resets on restart.

Start:

```bash
gunicorn --chdir backend config.wsgi:application \
  --bind 0.0.0.0:${PORT:-8000} \
  --workers 2 --threads 4 --timeout 120 \
  --access-logfile - --error-logfile -
```

The same start command is recorded in the root `Procfile`. Configure the
platform liveness probe as `/api/health/` and readiness probe as
`/api/readiness/`. Readiness returns `503` if a real `SELECT 1` database query
fails. Its `semantic` field is informational and never changes the HTTP status; see
[Warm-up and readiness](E5_SEMANTIC_RETRIEVAL.md#warm-up-and-readiness).

Run Gunicorn from the repository root, as above, so that it reads `gunicorn.conf.py`.

After the first release, open a secure one-off provider shell and run:

```bash
python backend/manage.py createsuperuser
```

Use a named administrator account with a unique password. Do not create or
retain the seeded `demo_admin` account in production.

## 4. Frontend build and publish

Set this non-secret build variable on the static-site service:

```dotenv
VITE_API_BASE_URL=https://api.example.com
```

It must be an origin only: no trailing `/api`, path, query string, or
credentials. The build now fails immediately when it is missing or malformed.

Build from `frontend/`:

```bash
npm ci
npm run build
```

Publish `frontend/dist`. Configure the host to rewrite every unknown route to
`/index.html` with status 200 so browser routes such as `/worker/profile` work
after refresh. `frontend/public/_redirects` and `_headers` provide these rules
for hosts that recognize that file format; configure equivalent SPA rewrites
and security headers in any other provider. The committed CSP is a portable
baseline; before a public launch, replace the broad `https:` values in
`connect-src` and `img-src` with the exact API and media origins in the
provider's header configuration.

After publishing, inspect the browser network panel and confirm API requests
go to the HTTPS production API—not `127.0.0.1`.

## 5. Pre-release verification gate

Run from a clean checkout before every release:

```bash
python -m pip install -r requirements.txt -c constraints.txt
python backend/manage.py check --settings=config.test_settings
python backend/manage.py makemigrations --check --dry-run --settings=config.test_settings
python backend/manage.py test --settings=config.test_settings
python scripts/audit_dependencies.py

cd frontend
npm ci
npm run lint
npm test
VITE_API_BASE_URL=https://api.example.com npm run build
npm audit --omit=dev --audit-level=low
npm audit --audit-level=high
```

Also run Django's production check with the real staging environment:

```bash
python backend/manage.py check --deploy
```

Do not waive a warning without documenting why. HSTS subdomain/preload warnings
may remain intentionally disabled until the domain is ready; the core HTTPS,
cookie, host, secret, and debug checks must pass.

The committed GitHub Actions workflow runs the migration-drift check, complete
SQLite and PostgreSQL backend suites, dependency audit, production settings/
static/WSGI smoke checks, frontend suite, lint, production frontend build, and
both `npm audit` commands on every push and pull request.

## 6. Staging smoke test

Before promoting to production, verify all of these on the deployed URLs:

- health and readiness return `200` over HTTPS;
- React deep links work after a hard refresh;
- registration, login, refresh, and logout work without CORS errors;
- Worker and Employer route/permission boundaries return the expected 401/403;
- taxonomy categories and skills are populated;
- verified Employer can post/edit/close a job; pending Employer cannot post;
- Worker can browse, filter, apply, withdraw, and see recommendations;
- application status transitions reject illegal transitions;
- both rating directions work only after completion;
- profile-photo upload survives a service restart;
- CV preview and PDF download work and use the response filename; with the `basic`
  engine, a Nepali CV is refused with an explanation and its preview works;
- Django admin CSS loads and admin actions work, in English and after choosing
  नेपाली in its header; the API still answers in English afterwards;
- desktop and mobile layouts have no console errors.

## 7. Operations before real users

- Back up PostgreSQL and perform a test restore. Define rollback ownership.
- Put authoritative rate limits on login/register at the edge/WAF. Django's
  built-in baseline throttles are per process and are only defense in depth.
- The current refresh JWT is stored in browser `localStorage`. Keep the CSP
  and no-third-party-script policy intact for this release; before handling
  sensitive public accounts, migrate it to a rotated Secure/HttpOnly/SameSite
  cookie design with CSRF protection.
- Schedule `python backend/manage.py flushexpiredtokens` and
  `python backend/manage.py clearsessions` daily.
- Configure uptime monitoring, error alerts, log retention, and disk-usage
  alerts for media storage.
- Review consent, retention, access, and deletion policies for phone numbers,
  PAN/VAT, coordinates, profile photos, CVs, and ratings.
- Remove synthetic demo accounts/data from production and never capture real
  user information in a defense report.

## 8. Release and rollback discipline

Deploy the backend before a frontend that depends on new endpoints. Take a
database backup before migrations, review every migration, and prefer
backward-compatible schema changes. Keep the previous frontend artifact and
backend commit available. A code rollback does not automatically reverse a
database migration; use a reviewed migration plan rather than blindly running
`migrate <old-number>`. After the release of road distances, not every earlier commit is
acceptable: see "Going back" in [ROAD_ROUTING_ROLLOUT.md](ROAD_ROUTING_ROLLOUT.md).
