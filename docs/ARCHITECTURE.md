# CompliancePing: architecture and decisions

## Shape of the system
A modular monolith: one FastAPI service (API + scheduler entry points), one PostgreSQL database, private object storage, an email provider. The React build is served by the same FastAPI service in production (single origin).

```
Browser (React) ──/api──▶ FastAPI ──▶ PostgreSQL
Client's browser ─/u/<token>─▶   │──▶ Private object storage (S3 API)
                                 └──▶ Email provider
Scheduler tick (APScheduler or external cron) ─▶ claim due reminders ─▶ send
```

## Decisions
| # | Decision | Why |
|---|---|---|
| 1 | Sync SQLAlchemy 2 + psycopg 3, plain `def` endpoints | Small workload; avoids mixing sync and async DB patterns. |
| 2 | Single-origin deploy; DB-backed sessions in an HttpOnly cookie; CSRF token on writes | No CORS or third-party-cookie problems; logout truly revokes access (unlike stateless JWTs). |
| 3 | `firm_id` on every tenant table, plus composite FKs `(firm_id, id)` | The database refuses cross-firm links even if application code has a bug. Postgres RLS can be added later as a second layer. |
| 4 | Reminders are persisted rows with a unique dedupe key; workers claim with `FOR UPDATE SKIP LOCKED`; APScheduler is only a trigger | Restarts and multiple instances cannot double-send. Same function can be triggered by an external cron if the host sleeps. |
| 5 | Upload token is scoped to one **task** (not one document request) | One link per task is usable for clients; it still exposes only that task's open requests. Deviation from the brief; easy to tighten. |
| 6 | Uploads go through the API, then to private object storage via a `StorageBackend` interface (local dir in dev) | The server must inspect bytes (size, magic bytes) before storing. |
| 7 | Email behind a provider-agnostic interface; test mode on by default | Provider can change; no accidental mail to real clients during development. |
| 8 | Due dates are `DATE`; instants are `timestamptz` in UTC; "today" uses the firm's timezone (default Asia/Kolkata) | Avoids off-by-one deadlines around midnight. |
| 9 | UUID primary keys; CHECK constraints instead of native enums | Non-enumerable IDs (defence in depth); enums are painful to migrate. |

## Data model (target)
Built incrementally. Implemented so far: `firms`, `users`, `sessions`, `login_failures`, `clients`, `audit_logs`, `compliance_types`, `compliance_schedules`, `client_compliance_types`, `compliance_tasks` (and `firms.due_soon_days`).

```mermaid
erDiagram
  FIRMS ||--o{ USERS : employs
  FIRMS ||--|| FIRM_SETTINGS : configures
  USERS ||--o{ SESSIONS : has
  FIRMS ||--o{ CLIENTS : has
  USERS ||--o{ CLIENTS : "assigned to"
  FIRMS ||--o{ COMPLIANCE_TYPES : defines
  COMPLIANCE_TYPES ||--o{ COMPLIANCE_SCHEDULES : "has periods"
  CLIENTS ||--o{ CLIENT_COMPLIANCE_TYPES : "applies to"
  COMPLIANCE_TYPES ||--o{ CLIENT_COMPLIANCE_TYPES : ""
  CLIENTS ||--o{ COMPLIANCE_TASKS : has
  COMPLIANCE_SCHEDULES ||--o{ COMPLIANCE_TASKS : generates
  CHECKLIST_TEMPLATES ||--o{ CHECKLIST_TEMPLATE_ITEMS : contains
  COMPLIANCE_TASKS ||--o{ DOCUMENT_REQUESTS : requires
  DOCUMENT_REQUESTS ||--o{ UPLOADED_DOCUMENTS : receives
  COMPLIANCE_TASKS ||--o{ UPLOAD_TOKENS : "shared via"
  COMPLIANCE_TASKS ||--o{ REMINDERS : schedules
  REMINDER_RULES ||--o{ REMINDERS : produces
  EMAIL_TEMPLATES ||--o{ REMINDER_RULES : "used by"
  FIRMS ||--o{ AUDIT_LOGS : records
```

| Table | Key constraints (beyond PK and `firm_id` FK) |
|---|---|
| users | `UNIQUE(lower(email))`; `UNIQUE(firm_id,id)`; role CHECK in (admin, staff) |
| sessions | `token_hash` unique (SHA-256 of the cookie token); composite FK `(firm_id, user_id)` to users; `expires_at` (absolute), `last_seen_at` (idle), `revoked_at` |
| login_failures | failed attempts only; `identifier_hash` (hash of the typed email) + `ip_address` + `attempted_at`; used for rate limiting |
| clients | `UNIQUE(firm_id,id)`; `client_type` CHECK (individual, huf, proprietorship, partnership, llp, company, trust, other); archived via `archived_at`, never deleted; assignee composite FK `(firm_id, assigned_user_id)` so the assignee must belong to the same firm |
| compliance_types | `UNIQUE(firm_id, code)`; `is_demo` flag |
| compliance_schedules | one row per (type, period) with `due_date`; `UNIQUE(firm_id, type_id, period_key)` |
| compliance_tasks | `UNIQUE(firm_id, client_id, schedule_id)` (no duplicate task per client and period); `due_date_override` + required reason |
| document_requests | status CHECK; FK `(firm_id, task_id)` |
| uploaded_documents | server-generated `storage_key` unique; `sha256`, size, content type; rows are never overwritten (versions kept) |
| upload_tokens | `token_hash` unique; `expires_at`, `revoked_at`; FK `(firm_id, task_id)` |
| reminders | `dedupe_key` unique; status CHECK (pending, sending, sent, failed, cancelled); `attempts`, `next_attempt_at`; index on `(status, scheduled_for)` |
| audit_logs | composite FK `(firm_id, actor_user_id)`; `actor_type` CHECK; `details` JSONB (redacted); `created_at` uses `clock_timestamp()` so entries written in one transaction keep their real order; append-only by convention now, later restrict UPDATE/DELETE with DB permissions |

Deletion: RESTRICT everywhere by default; clients are archived, not deleted.

## Hosting constraints (checked 27 Oct 2026 from public secondary sources; re-verify on the providers' own pages before deploying)
- **Render free web service** sleeps after ~15 minutes without traffic (about a minute to wake), so an in-process scheduler will not run while asleep. Background workers have no free instance type (cheapest ≈ $7/month).
- **Render free Postgres** expires after 30 days (then a 14-day grace period before deletion) and has no backups. Unsuitable for anything beyond a throwaway demo.
- **Email free tiers** (examples, verify): Resend 3,000/month with a 100/day cap and 1 domain; Brevo 300/day. A firm with ~1,000 clients can exceed 100/day in one reminder wave.
- **Cloudflare R2** (S3-compatible, private by default): 10 GB-month, 1M write-class and 10M read-class operations free per month, no egress fees.
- Consequence: a *demo* can run on free tiers; a *pilot with real documents* needs at least a paid always-on service and a paid Postgres with backups. Until then, no real client data.

## Authentication design (implemented in T1.2)
- **Login** `POST /api/auth/login` (JSON only, which also blocks cross-site form posts). One password verification always runs, even for unknown emails, so response time does not reveal which emails exist. Wrong password, unknown email, inactive user and inactive firm all return the same 401.
- **Session** a 256-bit random token in an HttpOnly, SameSite=Lax cookie (`Secure` in production). Only its SHA-256 hash is stored. Idle timeout 8 h, absolute lifetime 7 days (both configurable). `last_seen_at` is written at most once a minute.
- **CSRF** every non-GET request to a protected endpoint must carry `X-CSRF-Token`, which is `HMAC(SECRET_KEY, session_token)`. It is enforced inside the one dependency every protected route uses, so a new route cannot forget it. The SPA reads the token from `/api/auth/me`.
- **Rate limiting** 5 failures per (account, IP) and 30 per IP in 15 minutes, then 429 with `Retry-After`, checked *before* any password work. Keying on account **and** IP means an attacker cannot lock the real user out from another address.
- **Transactions** services never commit on their own. A route that raises after recording a failure must `commit()` first, because the DB dependency rolls back on exceptions (there is a test for exactly this).
- **Roles** `CurrentUser` (any logged-in user) and `AdminUser` (403 for staff). Every tenant query must filter on `ctx.firm_id`, never on an id supplied by the client.
- **Provisioning** there is no public sign-up. `python -m app.cli create-firm ...` creates a firm and its first admin.

## Tenant isolation design (implemented in T1.3)
Three independent layers, so one mistake does not become a data leak:
1. **Repository layer** every query function takes `firm_id` and filters on it; the firm comes from the session (`ctx.firm_id`), never from the request. Request bodies reject unknown fields, so a client-supplied `firm_id` is a 422, not silently ignored.
2. **Responses** another firm's row and a non-existent row produce the identical 404, so IDs cannot be probed.
3. **Database** composite foreign keys `(firm_id, id)` make cross-firm links impossible even if code is wrong (tested with a direct insert).

Test guardrails: `tests/tenancy.py` builds two complete firms with logged-in API clients (copy the pattern in `tests/test_tenant_isolation.py` for every new resource), and a test fails if any new table lacks a NOT NULL `firm_id` (unless explicitly allow-listed).

## Frontend design (implemented in T1.4)
- **Stack** Vite + React 19 + TypeScript (strict) + Tailwind 4 + React Router. Tests: Vitest + Testing Library with a small `fetch` mock that records every request.
- **Same origin** In development Vite proxies `/api` to FastAPI; in production FastAPI serves `frontend/dist`. Unknown `/api/...` paths return a JSON 404, never the HTML shell.
- **Session handling** the session cookie is HttpOnly, so JavaScript never sees it. The CSRF token is kept **in memory only** (never localStorage), re-fetched from `/api/auth/me` after a reload, and added to every non-GET request by the one `request()` function in `src/lib/api.ts`.
- **Expired sessions** a 401 from any protected call sends the user to the login form and returns them to the page they were on. A failing server (network error, 5xx on `/me`) shows a retry screen instead of a misleading login form.
- **Serving** the HTML shell gets a strict Content-Security-Policy (`default-src 'self'`, no inline scripts, `frame-ancestors 'none'`) and `no-store`; content-hashed assets get `immutable` caching. File serving resolves paths and refuses anything outside the build folder, including symlinks.
- **UI state pattern** results are tagged with the request they belong to, so "loading" is derived, and a page number is stored together with the search/status it was chosen under, so it falls back to page 1 automatically when either changes.

## User management design (implemented in T1.5)
- **Last-admin rule** enforced in the service layer under `SELECT ... FOR UPDATE` on the firm's other active admins, so two admins cannot demote each other simultaneously. (The locking is reasoned about, not concurrency-tested.)
- **Session revocation** deactivation, admin password reset and password change all set `revoked_at` on sessions. Reactivation never clears it, so a stolen old cookie cannot come back to life.
- **Password change** needs the current password; wrong guesses are recorded in `login_failures`, so a stolen session cannot be used to brute-force it. Returns 400 (not 401) on a wrong password, because the frontend treats 401 as "session expired".
- **Audit** `record_audit()` writes in the caller's transaction (the action and its record commit or roll back together) and passes details through the same redaction as logs.
- **No email-based reset yet.** Admins set temporary passwords and share them out-of-band; there is no MFA. Both are listed limitations, not oversights.
- **Known trade-off** creating a user with an email that exists in another firm returns 409, which reveals that the address is registered somewhere. Logins use a globally unique email, so this is inherent; it is admin-only and rate-limited by authentication.

## CSV import design (implemented in T1.6)
- **Flow** the browser reads the chosen file and posts `{csv_text, dry_run}` as JSON (no multipart dependency; JSON also cannot be sent by a cross-site form). `dry_run` defaults to **true**; the UI makes you check the file, review the report, and click a separate confirm button. Choosing a different file discards the previous check, so a stale check cannot be imported.
- **All-or-nothing on errors** if any row is invalid, nothing is written. This is what makes "fix the file and upload again" safe: a partial import would create duplicates for rows without an email.
- **Duplicates** matched on lower-cased email within the firm only (archived clients included); another firm's identical email is irrelevant. Name-only rows are never treated as duplicates (two "Sharma"s are legitimate), so re-importing a file whose rows have no email *will* create them again. This is a documented limitation.
- **Tolerant headers** common spreadsheet names and casings are accepted ("Client Name", "Mobile No", "Category"...), plus comma, semicolon or tab delimiters and a UTF-8 BOM. Types accept friendly aliases ("Pvt Ltd" means company).
- **Data minimisation** unknown columns are never stored; they are listed in a warning so users know why PAN/GSTIN did not come across.
- **Limits** 2 MB body, 5,000 rows, at most 200 issues listed (counts stay exact).
- **Known gaps** only UTF-8 is read (a replacement-character warning is shown otherwise); no per-request rate limit beyond authentication; when CSV *export* is built, cells starting with `=`, `+`, `-` or `@` must be neutralised to prevent spreadsheet formula injection.

## Compliance catalog design (implemented in T2.1)
- **No deadline in code.** `compliance_types` (what the firm tracks) and `compliance_schedules` (one row per type and period, with the due date a person entered) are firm-owned rows. The only built-in dates are the clearly flagged demo seed, which is invented.
- **Why a row per period, not a formula.** Real due dates change by notification and differ by client class. An explicit date per period can be corrected in one place and audited; a formula cannot. A *generator* in the UI helps enter many periods from the firm's own rule (frequency, start, "due day N, M months after the period ends"), shows a preview, and saves only on confirmation. It is plain integer date arithmetic (no JS `Date`), so time zones cannot shift a date.
- **Database guarantees** composite FKs keep schedules and applicability inside one firm; `UNIQUE(firm_id, compliance_type_id, period_key)` means tasks can later be unique per (client, schedule); CHECKs enforce period order, a 2000-2100 due-date range (typo guard), code format and frequency values.
- **Immutable identifiers** a type's `code` and a period's `period_key` cannot be edited, because tasks and reminders will refer to them.
- **Applicability** `client_compliance_types` says which types apply to which client. Staff can set it per client; only admins can bulk-apply a type (by "all active clients" or by client type). Bulk apply is a single `INSERT ... SELECT ... ON CONFLICT DO NOTHING`, so it is idempotent and reports how many were new.
- **Source of truth for "what is due"** will be the schedule's `due_date` (plus a per-task override with a recorded reason in T2.2), evaluated against "today" in the firm's timezone.

## Frontend data-loading rules (learned the hard way, now tested)
- `useAsync(loader, key, reloadToken)` separates *which resource* (`key`) from *reload the same one* (`reloadToken`). A new key shows "loading" and **never** another resource's data; a new token keeps the old data on screen until fresh data arrives, so forms are not wiped after each save.
- Every success handler checks `signal.aborted`. Without that, a slow response to a *superseded* request overwrote the newer one, showing the wrong list. Fixed in the hook, the clients list, the team page and the session check, with a test that fails if the guard is removed.
- Confirmation messages live in the parent page, because forms remount with fresh values after a save and would otherwise erase them.

## Compliance tasks design (implemented in T2.2, backend)
- **Status is derived, not stored.** `compliance_tasks` stores only `completed_at` (+ who) and an optional due-date override (+ reason, who, when). Status comes from the *effective due date* (`override`, else the schedule's date) and "today" in the firm's timezone, so it cannot go stale and needs no nightly job. The same rule exists twice, in Python (`derive_status`, for display) and SQL (`_status_clause`, for filtering and counting), and a property-style test asserts that, for every task, the SQL-filtered status equals the displayed status (including overrides and completions).
- **Boundaries** due today is *due soon*, not overdue; due-soon covers `today .. today + N`; one day beyond is upcoming. Tests pin each boundary, the India-versus-UTC midnight case, and a daylight-saving date.
- **Database guarantees** `UNIQUE(firm_id, client_id, schedule_id)` (no duplicate task); composite FKs keep the client, period and the completing/overriding users inside one firm; CHECKs say an override and its reason and actor always travel together (reason at least 3 characters, date 2000-2100) and a completion and its actor always travel together. `firms.due_soon_days` has a 1-90 CHECK, **added by hand to the migration** because Alembic's autogenerate does not emit CHECKs for existing tables; a DB-level test fails if it is missing.
- **Generation** is one `INSERT ... SELECT ... ON CONFLICT DO NOTHING` over the clients the type applies to (active only). Idempotent; re-run after assigning a type to more clients.
- **Overrides** are per task, by staff or admin, with a mandatory reason, refused on completed tasks, and fully audited (before, after, scheduled date, reason). Audit entries identify clients by id only.
- **Deleting** a period is refused while any task references it (the database also forbids it). The demo purge deletes tasks, applicability, periods and types flagged `is_demo` for the caller's firm only, in dependency order.
- **A bug class to remember** setting two columns that a CHECK ties together, with an ORM attribute read in between, can trigger an autoflush of the half-set row if that read lazy-loads. Read ids *before* mutating. (Found by the stricter test session, which expires objects on commit; production sessions do not, which would have hidden it until a refactor.)

## Task screens design (implemented in T2.3)
- **Filters are URL state** (`/tasks?status=overdue&type=...&assignee=...&page=2`). Unknown or malformed values fall back to safe defaults (open, page 1); any filter change drops back to page 1; the page number can never refer to a different filter than the one on screen.
- **Counts and list share one source of rules** the chips read `/compliance-tasks/summary` with the same type/assignee filters (the status filter is deliberately ignored), and every action refreshes both. The backend property test (SQL-filtered status equals displayed status) is what makes the chip counts trustworthy.
- **Destructive actions need two steps.** Deleting a period and removing demo data show an inline confirmation that says exactly what will and will not be deleted; one click never deletes. The server's own refusal (for example "2 tasks exist for this period") is shown verbatim.
- **Rule learned three times: state that must survive a remount lives in the parent.** Forms remount with fresh values after a successful save, which silently erased their own "Saved" confirmation (client form, firm settings, per-client panel). Confirmations and notices are now owned by the page that does not remount.
- **Browser validation versus ours.** `min`, `max` and `required` attributes make the browser block a submit before our JavaScript check runs; the JS checks remain as defence in depth and are tested by submitting the form directly.
