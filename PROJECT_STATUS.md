# PROJECT_STATUS

_Last updated: 3 Dec 2026_

## How to resume in a new session
Read this file, `docs/MVP_SPEC.md` and `docs/ARCHITECTURE.md`. Start PostgreSQL, run `cd backend && pytest`, and confirm it is green before changing anything.

## Current phase
Weeks 1 and 2 complete: foundation, auth, clients, CSV import, team management, and the whole **compliance calendar** (catalog, tasks, derived statuses in the firm's timezone, overrides with reasons, work-queue screens). Next: **Week 3, documents** (checklist templates and per-task document requests, secure upload links, private storage, review).

## Done
- **T1.1** Skeleton, config with fail-fast validation, argon2id hashing, token helpers, JSON logging with redaction, `Firm`/`User` models, health endpoints, security headers.
- **T1.2** Authentication (AUTH-1, 2, 3, 4, 6, 7):
  - `sessions` and `login_failures` tables (migration `add sessions and login failures`); composite FK ties a session to its user's firm.
  - `POST /api/auth/login`, `GET /api/auth/me`, `POST /api/auth/logout`.
  - DB-backed sessions (hash stored), idle + absolute expiry, deactivated users/firms lose access immediately.
  - CSRF enforced centrally for every non-GET protected request; `CurrentUser` / `AdminUser` dependencies.
  - Rate limiting keyed on (account, IP) plus a per-IP cap; constant-work login so emails cannot be enumerated by timing.
  - Operator CLI `python -m app.cli create-firm` (no public sign-up).
- **T1.3** Clients (CLI-1, 2, 3) and tenant isolation (AUTH-5 for clients):
  - `clients` table (migration `create clients`) with a same-firm composite FK for the assignee and `UNIQUE(firm_id, id)` for future children.
  - `GET/POST /api/clients`, `GET/PATCH /api/clients/{id}`, `POST .../archive`, `POST .../restore`. Search (name/email/phone, wildcards escaped), filters (type, assignee, status), allow-listed sorting, pagination (max 100).
  - Archived clients are hidden by default, restorable, read-only until restored (409), never deleted.
  - Reusable two-firm harness (`tests/tenancy.py`) and a guard test that every new table must carry `firm_id`.
  - Mutation checks: removing the firm filter from get, list or the assignee check, or the LIKE-escaping, each made tests fail.
- **T1.4** Frontend scaffold and CI:
  - `frontend/`: Vite + React 19 + TypeScript strict + Tailwind 4 + React Router. Login page, protected routes, app shell, read-only clients list (debounced search, status filter, pagination, loading/empty/error states).
  - Typed API client: CSRF token in memory only and sent on every non-GET; 401 mid-session returns the user to login; 429 shows a wait time; unreachable server shows a retry screen.
  - FastAPI serves the built app (`app/spa.py`): strict CSP on the shell, immutable caching for hashed assets, traversal/symlink-safe, JSON 404 for unknown `/api/*`.
  - GitHub Actions workflow (backend: Postgres service, ruff, mypy, pytest, pip-audit; frontend: lint, typecheck, tests, build, npm audit) and Dependabot config.
  - **Bug found only by a real full-stack smoke test:** the default build folder resolved one directory too high, so a deployment would have served no UI while all unit tests passed (they always passed the folder explicitly). Fixed, with a regression test and a mutation check. Lesson: keep doing an end-to-end smoke run after wiring changes.
  - Verification: 30 frontend tests (every behaviour mutation-checked; one weak test was found and fixed); 13 backend tests for SPA serving (traversal check mutation-checked).
- **T1.5** Team management (USR-1 to USR-6, AUD-1):
  - Backend: `GET/POST /api/users`, `PATCH /api/users/{id}`, `POST /api/users/{id}/reset-password`, `POST /api/auth/change-password`; `audit_logs` table (migration `create audit logs`).
  - Rules: last-admin protection, no self-deactivation, sessions revoked on deactivate/reset/change, wrong current password is 400 + rate-limited, cross-firm users are an identical 404.
  - Frontend: admin-only **Team** page (list, add, role change, deactivate/reactivate, reset password) and an **Account** page (change password). The "Team" link is hidden from staff, and the page also refuses them (the server is the real control).
  - **Flaky test found and fixed:** a test failed in 9 of 12 runs because Postgres `now()` is constant within a transaction, so audit entries lost their order. The real fix is in the model (`clock_timestamp()`), not the test.
  - Verification: 14 backend mutations all caught; 11 frontend mutations caught (one gap found and closed: reactivation was untested).
- **T1.6** Client UI and CSV import (CLI-4, CLI-5):
  - Browser: add/edit client form (changed-fields-only PATCH, assignee picker of active users, archive/restore with read-only banner) and the import page (choose file, check, review errors/duplicates/warnings, confirm). Template download at `/api/clients/import/template`.
  - Backend: `POST /api/clients/import` (dry run by default, all-or-nothing on errors, email duplicate detection scoped to the firm, ignored-column warnings, row numbers match the spreadsheet, 2 MB / 5,000-row limits, audit entry on commit).
  - **Real bug found by a test:** the "Saved." confirmation vanished instantly because the form remounts after a save; the message now lives in the parent page.
  - **Process slip, corrected:** I once committed with a lint error outstanding; commits are now gated on lint, format, mypy and tests all passing.
  - Verification: 14 backend import mutations and 14 frontend mutations caught; two gaps found and closed (missing-type guard; two backend mutations initially did not apply because the formatter had re-wrapped the target text, so they were re-run properly).
- **T2.1** Compliance catalog (COMP-1, COMP-5, COMP-6):
  - Backend: `compliance_types`, `compliance_schedules`, `client_compliance_types` (migration `create compliance catalog`; composite FKs, CHECKs, unique period per type). API for types, periods (single and bulk, all-or-nothing), per-client applicability (replace set) and admin bulk-apply (idempotent). `python -m app.cli seed-demo` creates clearly flagged sample data with invented dates, only when run.
  - Frontend: **Compliance** page (types, add, show inactive, demo banner), type detail (periods table with readable dates and "No source noted" warning, add/edit period, a **generator with preview-before-save** for monthly/quarterly/annual periods from the firm's own rule, bulk apply to clients), and a per-client panel to choose which types apply.
  - Real bugs found by tests and fixed: (1) a **race condition**: a slow, superseded response could overwrite a newer one and show the wrong list (clients list, team page, session check, new hook); (2) pages blanked out and lost typed input after every save; (3) an applied-but-deactivated type vanished from a client's panel so it could never be removed; (4) `dict(result)` on a SQLAlchemy result gave a 500; (5) blank source notes could be stored as empty strings, which would hide the "no source" warning.
  - Verification: 23 backend mutations and 30+ frontend mutations all caught. A mutation run hit the 5-minute limit and **left one mutated line on disk**; a leak check found it, and the full suite still passed with it, exposing a real test gap (now covered). Lesson recorded: always leak-check after an interrupted mutation run.
- **T2.2 (backend)** Compliance tasks (COMP-2, 3, 4, 7):
  - `compliance_tasks` table plus `firms.due_soon_days` (migration `add compliance tasks and due soon window`). Endpoints: `GET /api/compliance-tasks` (status/type/period/client/assignee/date filters, sort, pagination), `GET /api/compliance-tasks/summary`, `GET /api/compliance-tasks/{id}`, `POST .../complete` and `.../reopen`, `PUT/DELETE .../due-date-override`, `POST /api/compliance-schedules/{id}/generate-tasks`, `DELETE /api/compliance-schedules/{id}`, `POST /api/compliance/demo/purge`, `GET/PATCH /api/firm/settings`.
  - Real problems found and fixed: (1) the migration lacked the `due_soon_days` CHECK because Alembic does not autogenerate CHECKs on existing tables (added by hand; DB-level test proven to fail without it); (2) an autoflush bug that could trip a CHECK when an `actor.id` read sat between two mutations (fixed by reading ids first, also in the override path); (3) test mistakes caught on the way (a vacuous `or True` assertion removed).
  - Verification: 384 backend tests. About 40 mutations all caught. One real gap was found and closed: nothing tested that list filters and counts respect overrides, so I added a property-style test (SQL-filtered status must equal the displayed status of every task, across overrides and completions).
- **T2.3** Task screens (COMP-8):
  - **Tasks** page: status chips with counts, type/assignee filters, pagination, Complete / Reopen / Change due date (required reason, shown as "Changed from ...: reason") / Restore date. All filters are in the URL. On the compliance type page: per-period **Generate tasks** (reports created / already existed / "apply the type to clients first") and **Delete** with inline confirmation and the server's refusal reason. Compliance list: **Remove demo data** with confirmation. Account page: **Firm settings** (timezone shown, due-soon window editable by admins).
  - Verification: 167 frontend tests. 40 mutations on the new screens (24 on the Tasks page, 16 on Generate / Delete / demo purge / firm settings), all caught. An earlier batch is deliberately not counted: my mutation tool wrongly reported two syntax-broken mutations as "caught", so it now flags tests that did not run as INVALID and the batches were re-run. Leak check: 37 original code patterns confirmed intact. One recurring real bug fixed again at its source: a form's "Saved" message vanishing on remount (third occurrence; now a documented rule).
- **Earlier verification (T1.2):** 81 tests pass against PostgreSQL 16; `ruff` and `mypy --strict` clean. Five deliberate mutations (CSRF check off, no commit before the 401, rate limiter off, idle timeout ignored, revoked sessions accepted) each made tests fail. A live run with uvicorn + curl confirmed login, CSRF rejection, logout, replay rejection, and an empty server log.

## Next (in order)
1. **Week 3, documents:** checklist templates (reusable), applying one to a task to create document requests (missing / requested / submitted / accepted / rejected, with comments and completion %), then secure upload links (256-bit tokens, hash stored, expiry and revocation, task-scoped, file type/size/signature validation, private storage, token never in logs), and staff review (UP-1 to UP-7, DOC-1 to DOC-3).
2. Cleanup job for expired sessions and old `login_failures` rows (needs the scheduler from Week 4; table growth is harmless until then).

## Environment recovery (read this if something looks different)
- The working sandbox has been **reset twice** (project folder, virtualenv, node modules and PostgreSQL gone each time). The project is restored from the last exported `complianceping.zip` and re-verified. Anything not exported before a reset is lost, so **the archive is now exported after every commit**, and you should unzip it into your own Git repository (the zip is made by `git archive`, so it has no `.git`).
- The backend now has `backend/constraints.txt` pinning every dependency; CI and the README install with it.

## Decisions made without asking (veto any of them)
- **TypeScript is pinned to 6.0.x** (`~6.0.0`), not the 7.x npm installs by default, because `typescript-eslint` declares a peer range that excludes 7. I did not use `--force`. Revisit when typescript-eslint supports 7.
- GitHub Actions are pinned to major tags (`@v6`), not commit SHAs. For stronger supply-chain protection pin SHAs; Dependabot can maintain them.
- Upload tokens are scoped to a task, not a single document request (ADR 5).
- Single-origin deployment, DB-backed cookie sessions + HMAC CSRF token, rather than JWTs.
- Idle timeout 8 h / absolute 7 days; password policy is length-only (12 to 128 characters).
- Lockout key is (account, IP), not account alone, so a stranger cannot lock out a real user.
- Treated as a standalone multi-tenant product, separate from any single-firm tool.

## Known issues / limitations
- **Frontend dependency and test-runner fixes.** ESLint's dependency range requires `minimatch` 10.x, so `frontend/package.json` overrides it to `^11.0.8` to avoid known advisories affecting versions through 11.0.7. The lockfile was repaired after a dependency-merge conflict left invalid package entries; compatible audit fixes also updated `cross-spawn`. The test script runs with one worker because parallel Vitest workers intermittently timed out in resource-constrained Windows runs. Verified with a clean `npm ci`, lint, typecheck, 167 tests, build, and `npm audit`.
- **Compliance catalog:** periods cannot be deleted yet (planned with T2.2, once tasks exist to protect); the generator's preview is not editable row by row (edit dates after saving); bulk *removal* of a type from many clients is not offered; there is no endpoint to purge demo data yet (deactivate it instead).
- **Real deadlines are the firm's responsibility.** The product ships none. The UI asks for a source note and flags periods without one, but it cannot verify a date.
- **CSV import:** UTF-8 only; matches duplicates on email only (re-importing rows that have no email creates them again); no export yet (formula-injection protection is required when it is built).
- No email-based password reset, email verification, MFA, email-change flow or invitation emails: admins set temporary passwords and share them out-of-band. The audit log is written but there is no screen or endpoint to read it yet.
- Rate limiting depends on the real client IP: production must run uvicorn with `--proxy-headers` (see README) or all users share one IP.
- Starlette emits a deprecation warning about `httpx` in its TestClient. Harmless today.
- A fresh virtualenv bundles `pip` 24.0, which `pip-audit` flags (12 advisories, all in pip itself). CI and the README now upgrade pip first.
- This code was built in a temporary sandbox. Pull it into your own repo and re-run the suite there; the sandbox's Postgres had to be restarted between steps, so nothing here proves long-running stability.
- **CI workflow repair (3 Dec 2026).** Recent GitHub runs failed before starting jobs because checkout/setup steps had been lost from the workflow, and pushes were filtered to `main` while the repository's default branch is `master`. Restored checkout/setup steps and corrected the branch trigger; verify the next GitHub Actions run after push.
- Frontend has no create/edit client UI yet; the clients page is read-only by design for T1.4.
- No browser-level (Playwright) test yet; UI behaviour is covered by jsdom tests with a mocked `fetch`, which cannot catch real cookie, CORS or proxy problems. A manual check against the real backend is still recommended.

## Open risks
See "Hosting constraints" in `docs/ARCHITECTURE.md`. No real client data until the pilot checklist is complete.

## Current totals
Backend 384 tests, frontend 167 tests; `ruff`, `mypy --strict`, `eslint`, `tsc`, `pip-audit` and `npm audit` clean as of the last commit.
