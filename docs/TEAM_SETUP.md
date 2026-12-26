# Team setup

This guide creates an independent local environment. Do not copy another
developer's `.env`, database, API keys, uploads, backups, or evaluation output.
Gemini is optional and disabled by default.

## 1. Clone and select the branch

```bash
git clone https://github.com/mriduull/karmasheel.git
cd karmasheel
git fetch origin
git switch feature/intelligent-matching
```

Use Python 3.12+ and Node.js `^20.19`, `^22.12`, or 24.x with npm 10+ (the
exact frontend constraint is in `frontend/package.json`). PostgreSQL 14+ is
supported; development verification currently uses PostgreSQL 16.

## 2. Install dependencies

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt -c constraints.txt
cd frontend
npm ci
cd ..
```

The local E5 embedding tools are optional and need extra packages; see
[E5 semantic retrieval](E5_SEMANTIC_RETRIEVAL.md#optional-installation).

## 3. Create private configuration

```bash
cp .env.example .env
cp frontend/.env.example frontend/.env
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

Put the generated value in `DJANGO_SECRET_KEY` and choose new local database
credentials. Never commit either `.env`. Keep `GEMINI_NLP_ENABLED=False`.

Create individual free keys instead of sharing credentials:

- Gemini: create a key in Google AI Studio for your own free-tier project,
  place it only in root `.env` as `GEMINI_API_KEY`, retain 4 RPM / 15 RPD,
  and review the free-tier data-use terms before any opt-in evaluation. Never
  put this server-side key in a `VITE_*` variable.
- Geoapify: create a free key at `https://myprojects.geoapify.com/`, restrict
  it to your local/deployed frontend origins, and put it in `frontend/.env` as
  `VITE_GEOAPIFY_API_KEY`. Frontend variables are visible to browser users.

## 4. Create PostgreSQL resources

Choose unique local names and a strong password matching root `.env`:

```bash
sudo -u postgres psql -c "CREATE USER karmasheel_dev WITH PASSWORD 'replace-this-password';"
sudo -u postgres psql -c "CREATE DATABASE karmasheel_dev OWNER karmasheel_dev;"
```

Do not reuse these example names in shared or production systems. Confirm the
target before migrations:

```bash
cd backend
../.venv/bin/python manage.py showmigrations
../.venv/bin/python manage.py migrate --plan
../.venv/bin/python manage.py migrate
```

## 5. Seed local and synthetic data

```bash
../.venv/bin/python manage.py seed_taxonomy
../.venv/bin/python manage.py load_taxonomy_translations
../.venv/bin/python manage.py seed_demo
```

All three commands are idempotent. `seed_demo` creates synthetic development-only
accounts, jobs, applications, and ratings and prints its local credentials.
Never run it against production.

## 6. Acquire and verify ESCO v1.2.1

Download the official **ESCO v1.2.1 English classification CSV** distribution
from `https://esco.ec.europa.eu/en/use-esco/download`. Copy only these files to
the ignored directory `backend/taxonomy/data/esco/v1.2.1/raw/`:

- `ISCOGroups_en.csv`
- `occupations_en.csv`
- `skills_en.csv`
- `occupationSkillRelations_en.csv`

Verify each SHA-256 against
`backend/taxonomy/data/esco/v1.2.1/dataset_manifest.json` without adding raw
CSV files to Git:

```bash
cd backend/taxonomy/data/esco/v1.2.1/raw
sha256sum ISCOGroups_en.csv occupations_en.csv skills_en.csv occupationSkillRelations_en.csv
cd ../../../../../..
```

Expected hashes are stored in the manifest. Validate before writing, then
import into the confirmed local database:

```bash
cd backend
../.venv/bin/python manage.py import_esco \
  --dataset-path taxonomy/data/esco/v1.2.1/raw \
  --release 1.2.1 --dry-run
../.venv/bin/python manage.py import_esco \
  --dataset-path taxonomy/data/esco/v1.2.1/raw \
  --release 1.2.1
```

The expected unique counts are 619 ISCO groups, 3,039 occupations, 13,939
skills, and 126,051 occupation-skill relationships. Suggested mappings remain
review-only; do not approve them automatically.

## 7. Run the services

```bash
# Terminal 1
cd backend
../.venv/bin/python manage.py runserver

# Terminal 2
cd frontend
npm run dev
```

Open `http://localhost:5173`; the API and admin are at
`http://127.0.0.1:8000/api/` and `/admin/`.

## 8. Verify the checkout

```bash
cd backend
../.venv/bin/python manage.py check
../.venv/bin/python manage.py makemigrations --check --dry-run
../.venv/bin/python manage.py test --settings=config.test_settings

cd ../frontend
npm run lint
npm test
VITE_API_BASE_URL=http://127.0.0.1:8000 npm run build
```

Gemini evaluation is deliberately separate from normal tests. See
`docs/GEMINI_NLP.md`; do not enable it or send real-user text without explicit
approval. Offline fixture evaluation remains available without a provider key.

## Troubleshooting

- Connection refused: check `pg_isready`, the PostgreSQL service, and `DB_HOST`
  / `DB_PORT`.
- Authentication failed: ensure the role/password in `.env` exactly match the
  role you created; rotate the local password rather than copying a teammate's.
- Missing ESCO files or checksum mismatch: download the exact v1.2.1 English
  classification CSV archive again; do not import a different release.
- `GEMINI_NLP_ENABLED` errors: leave it `False` for normal development. Live
  evaluation requires an explicit command and private state/output paths.
- Vite port or CORS errors: use port 5173 or add the intentional alternate
  origin to backend `CORS_ALLOWED_ORIGINS`.
- Map search unavailable: verify the developer's own Geoapify key and referrer
  restrictions; coordinate entry and the rest of the app remain usable.
- PDF library errors: retain `CV_PDF_ENGINE=auto` or install the optional
  Pango/Cairo packages documented in `README.md`.

Raw ESCO CSVs, `.env` files, database dumps, evaluation output, `node_modules`,
frontend builds, and `design-references/` are local artifacts and must not be
committed.
