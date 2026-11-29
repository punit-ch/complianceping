# Shared contracts

Everything here is binding for every piece. **Base:** `complianceping-base.zip`, Alembic head `9970a683cd2a`.

## 1. How the codebase works (follow these, do not reinvent)
- **Stack:** FastAPI + sync SQLAlchemy 2 + PostgreSQL 16 + Alembic; React 19 + TypeScript (strict) + Vite + Tailwind 4.
- **Layers:** `models/` (tables) -> `schemas/` (Pydantic, `Strict` base from `schemas/compliance.py` rejects unknown fields) -> `services/` (use cases; **flush, never commit**) -> `api/routes/` (HTTP; **commits**; translates service exceptions to HTTP errors).
- **Auth:** HttpOnly cookie session (`cp_session`). Every state-changing request needs header `X-CSRF-Token` (value from `GET /api/auth/me`). Dependencies `CurrentUser` (any user) and `AdminUser` (admin only) in `api/dependencies.py`. **Public endpoints** (the client upload page) use no cookie and no CSRF.
- **Tenancy (most important rule):** every tenant table has `firm_id NOT NULL`; every query filters by `ctx.firm_id` (never an id from the client); child tables use **composite foreign keys `(firm_id, id)`** so the database refuses cross-firm links. Another firm's row must look **exactly like a missing row** (identical 404). A test (`test_every_table_except_known_exceptions_is_tenant_scoped`) fails if a new table has no `firm_id`.
- **Errors:** JSON `{"detail": "message"}`; 422 validation, 409 not-allowed-in-this-state, 404 missing/foreign, 403 role, 401 not logged in, 429 rate limit.
- **Time:** instants are `timestamptz` UTC; due dates are `date`; "today" is the *firm's* date: `app.services.tasks.firm_today(firm, now)`. Use `app.core.clock.utcnow()` so tests can freeze time by monkeypatching the importing module.
- **Audit:** `app.services.audit.record_audit(db, firm_id=..., actor_user_id=..., action="thing.verb", entity_type=..., entity_id=..., details={...})`. Details are redacted automatically; **never put client names, emails or secrets in details** (ids and codes only).
- **Rules learned the hard way:** (1) read `actor.id` into a local *before* mutating rows that have CHECKs tying columns together (a lazy load can autoflush a half-set row); (2) state that must survive a React remount lives in the parent (notices/confirmations); (3) every async effect must ignore a response whose request was superseded (use `useAsync` in `frontend/src/lib/hooks.ts`); (4) Alembic does not autogenerate CHECKs added to *existing* tables, so add those by hand and test them; (5) a mutation that doesn't compile proves nothing.

## 2. Quality gates (a piece is not done until all pass, and you paste the output)
Backend (`cd backend`): `ruff check .` · `ruff format --check .` · `mypy app` · `pytest -q` (against real PostgreSQL; `TEST_DATABASE_URL` DB name must end in `_test`) · `pip-audit --skip-editable`.
Frontend (`cd frontend`): `npm run lint` · `npm run typecheck` · `npm test` · `npm run build` · `npm audit`.
Every new endpoint needs: auth test, role test, **cross-firm 404 test**, invalid-input test. Every new table needs DB-constraint tests. Use `tests/tenancy.py` (`tenants` fixture: two firms, each with admin and staff, plus logged-in `api` and `staff_api` clients) and `tests/factories.py`.
Run `tools/mutate.py` on your most important logic (see its docstring) and report CAUGHT / NOT CAUGHT honestly.

## 3. Migrations
Create yours with `alembic revision --autogenerate -m "..."` off head `9970a683cd2a`. **Several pieces will each have a migration off the same head; the integrator re-chains them** (`INTEGRATION.md`). Do not edit existing migrations. Test downgrade then upgrade.

## 4. Cross-piece interfaces (implement or stub exactly these)
```python
# Owned by piece A (documents). Pieces C and D code against this and use a stub until integration.
# app/services/documents.py
def missing_counts(db: Session, firm_id: UUID, task_ids: Sequence[UUID]) -> dict[UUID, int]:
    """For each task: how many REQUIRED document requests are not yet received (status missing, requested or rejected)."""
def document_metrics(db: Session, firm: Firm, *, since: datetime, assigned_user_id: UUID | None = None) -> DocumentMetrics:
    """awaiting_review: int (status submitted); missing: int (required, missing/requested/rejected); received_recently: int (submitted_at >= since)."""

# Owned by piece C (reminders). Piece D codes against this and stubs it until integration.
# app/services/reminders.py
def reminder_metrics(db: Session, firm: Firm, *, since: datetime) -> ReminderMetrics:
    """sent: int, failed: int, pending: int (counts of reminders by status since `since`)."""
```
Stubs return zeros and live in a clearly named `*_stub` function so the integrator can swap them.

## 5. Documents API (piece A implements; piece B builds against this with mocked fetch)
Auth: staff/admin cookie + CSRF unless marked **public**. Statuses: `missing | requested | submitted | accepted | rejected`.
```
GET    /api/checklist-templates                      -> [{id,name,description,item_count,updated_at}]
POST   /api/checklist-templates            (admin)   {name,description?,items:[{name,description?,required=true}]} (1..50 items) -> 201 TemplateOut
GET    /api/checklist-templates/{id}                 -> TemplateOut = {id,name,description,item_count,updated_at,items:[{id,position,name,description,required}]}
PUT    /api/checklist-templates/{id}       (admin)   same body, replaces name/description/items -> TemplateOut
DELETE /api/checklist-templates/{id}       (admin)   -> 204

GET    /api/compliance-tasks/{task_id}/document-requests -> {items:[RequestOut], required_total, required_accepted, completion_percent|null, counts:{missing,requested,submitted,accepted,rejected}}
  RequestOut = {id,task_id,position,name,description,required,status,requested_at,submitted_at,reviewed_at,reviewed_by_user_id,review_comment,
                allowed_next:[status], files:[{id,filename,content_type,size_bytes,uploaded_via('client_link'|'staff'),created_at}] (newest first)}
POST   /api/compliance-tasks/{task_id}/document-requests {name,description?,required?} -> 201 RequestOut
POST   /api/compliance-tasks/{task_id}/document-requests/apply-template {template_id} -> {tasks:1,created,skipped}
POST   /api/compliance-schedules/{schedule_id}/apply-template (admin) {template_id} -> {tasks,created,skipped}
PATCH  /api/document-requests/{id} {name?,description?,required?} -> RequestOut      DELETE -> 204 (only missing/requested)
POST   /api/document-requests/{id}/transition {to, comment?} -> RequestOut   (rejection needs comment >= 3 chars; 409 if the move is not allowed)
GET    /api/document-requests/{id}/events -> [{id,from_status,to_status,actor_type('user'|'client_link'|'system'),actor_user_id,comment,created_at}] (oldest first)
PUT    /api/document-requests/{id}/file   raw body; headers Content-Type=<file mime>, X-Filename=<percent-encoded name>  -> RequestOut   (staff uploads on a client's behalf)
GET    /api/uploaded-documents/{file_id}/download -> the file as an attachment

POST   /api/compliance-tasks/{task_id}/upload-links {expires_in_days?: 1..30 (default 7)} -> 201 {id,path:"/u/<token>",url:string|null,token,expires_at,requested:int}
         (the raw token appears ONLY in this response; creating a link moves that task's `missing` documents to `requested`)
GET    /api/compliance-tasks/{task_id}/upload-links -> [{id,created_at,expires_at,revoked_at,last_used_at,use_count,status('active'|'expired'|'revoked')}]
POST   /api/upload-links/{id}/revoke -> the link (status 'revoked')

PUBLIC (no cookie, no CSRF) -- the client's page lives at the frontend route /u/:token
GET    /api/public/upload/{token} -> {firm_name,client_name,type_name,period_label,expires_at,
                                      documents:[{request_id,name,description,required,status('requested'|'rejected'),review_comment|null}],received_count}
PUT    /api/public/upload/{token}/documents/{request_id}  raw body; headers Content-Type, X-Filename -> {request_id,filename,size_bytes,remaining}
Public errors: unknown/expired/revoked token -> 404 {"detail":"This link is not valid"} (identical for all three); 409 already received;
  413 > 10 MB; 422 {detail:<plain-language reason>} (not PDF/JPEG/PNG, contents do not match the type, empty); 429 + Retry-After.
```
Allowed uploads: PDF, JPEG, PNG, at most 10 MB, verified by content signature.
