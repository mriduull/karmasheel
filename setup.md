# Quick local setup (Windows PowerShell)

Run these commands from the repository root. For a fresh clone, use the full
guide in [`docs/DEVELOPMENT_SETUP.md`](docs/DEVELOPMENT_SETUP.md).
For the PostgreSQL, ESCO, and optional Gemini team workflow, use
[`docs/TEAM_SETUP.md`](docs/TEAM_SETUP.md).

## First-time setup

```powershell
py -3.12 -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -c constraints.txt
Copy-Item .env.example .env
Set-Location frontend
npm ci
Copy-Item .env.example .env
Set-Location ..
```

The checked-in examples use local URLs. Do not commit either `.env` file.

## Prepare the local PostgreSQL database

Start PostgreSQL and [create a local database and role](docs/DEVELOPMENT_SETUP.md#postgresql-setup).
Set `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST` and `DB_PORT` in the root
`.env` to match. Leave `DATABASE_URL` unset unless it points to that local
database, since it overrides those settings. Choose a unique `DJANGO_SECRET_KEY`.

The commands below use Django’s default PostgreSQL settings. Run `seed_demo`
only on a new demo database. Existing SQLite data is separate and is not
copied by `migrate`.

```powershell
Set-Location backend
..\venv\Scripts\python.exe manage.py migrate
..\venv\Scripts\python.exe manage.py seed_demo
Set-Location ..
```

## Run both services

Terminal 1, from the repository root:

```powershell
Set-Location backend
..\venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Terminal 2, from the repository root:

```powershell
Set-Location frontend
npm run dev
```

Open the canonical React frontend at `http://localhost:5173/`. The API is at
`http://127.0.0.1:8000/api/` and Django admin is at
`http://127.0.0.1:8000/admin/`.

## Verify

Run these checks from the repository root. The database query should print
`postgresql` followed by the name of your local database. If you use an editor
task to start Django, remove any `--settings=config.local_sqlite_settings`
override from both the server and migration commands.

```powershell
Set-Location backend
..\venv\Scripts\python.exe manage.py check
..\venv\Scripts\python.exe manage.py shell -c "from django.db import connection; c = connection.cursor(); c.execute('SELECT current_database()'); print(connection.vendor, c.fetchone()[0])"
Set-Location ..\frontend
npm run lint
npm test
npm run build
```

Production deployment uses PostgreSQL, Gunicorn, HTTPS, and a built frontend;
do not deploy `config.local_sqlite_settings`. See
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).
