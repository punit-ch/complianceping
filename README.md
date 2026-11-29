# CompliancePing

Document collection and compliance-deadline reminders for small Chartered Accountant firms in India.
Staff manage clients and deadlines, request documents through secure upload links, send reminders automatically, and watch everything on a dashboard.

> **Status: early development (Week 1).** Not suitable for real client data. See `PROJECT_STATUS.md`.

## Docs
- `docs/MVP_SPEC.md`: scope, priorities, acceptance criteria
- `docs/ARCHITECTURE.md`: decisions, data model, hosting constraints
- `PROJECT_STATUS.md`: current state and next steps

## Local setup (backend)
Requires Python 3.12+ and PostgreSQL 16 (installed locally, or run just the database in Docker).

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
python -m pip install --upgrade pip                      # a fresh venv bundles an old pip with known advisories
pip install -c constraints.txt -e ".[dev]"             # constraints.txt pins every dependency version
cp ../.env.example .env                                  # then edit if needed

# one-time: create a role and two databases (the test one MUST end in _test)
#   CREATE ROLE complianceping LOGIN PASSWORD 'complianceping' CREATEDB;
#   CREATE DATABASE complianceping OWNER complianceping;
#   CREATE DATABASE complianceping_test OWNER complianceping;

alembic upgrade head                                     # create tables in the dev database
python -m app.cli create-firm --name "Demo Firm" --admin-email you@example.com --admin-name "Your Name"
uvicorn app.main:app --reload                            # http://localhost:8000/api/docs
```

## Local setup (frontend)
Requires Node 22+.

```bash
cd frontend
npm ci                 # installs exactly what package-lock.json pins
npm run dev            # http://localhost:5173 (proxies /api to the backend on :8000)
```
Log in with the admin you created via the CLI. In production the backend serves the built app (`npm run build`, then FastAPI serves `frontend/dist`), so browser and API share one origin.

Frontend checks: `npm run lint`, `npm run typecheck`, `npm test`, `npm run build`, `npm audit`.

## Quality checks (backend)
```bash
pytest                 # runs against complianceping_test using the real migrations
ruff check . && ruff format --check .
mypy app
pip-audit              # dependency vulnerability scan
```
The test suite **drops and recreates the schema** of the database in `TEST_DATABASE_URL`, and refuses to run unless its name ends in `_test`.

## Migrations
```bash
alembic revision --autogenerate -m "describe the change"   # then READ the generated file
alembic upgrade head
alembic downgrade -1
```
A test fails if models and migrations drift apart.

## Running behind a proxy (Render etc.)
```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*" --no-access-log
```
`--proxy-headers` makes the client IP real (otherwise every user shares the proxy's IP and the login rate limiter misfires). `--no-access-log` keeps secret URL tokens out of logs. Set `APP_ENV=production` and a 32+ character `SECRET_KEY`; the app refuses to start without them.

## Dependency versions
- **Backend:** `backend/constraints.txt` pins every direct and transitive package, so a rebuilt environment gets exactly the versions the tests ran against. To upgrade deliberately: `pip install -U -e ".[dev]" && pip freeze --exclude-editable > constraints.txt` (keep the header comment), review the diff, and run the whole suite.
- **Frontend:** `frontend/package-lock.json` does the same; install with `npm ci`.
