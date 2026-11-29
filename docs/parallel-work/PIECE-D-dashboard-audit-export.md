# Piece D: Dashboard, audit log viewer, exports

Paste everything below this line into the other Claude session, together with complianceping-base.zip.

---
You are a senior engineer joining an in-progress product, CompliancePing: document collection and compliance-deadline reminders for small Chartered Accountant firms in India. You are working in your own sandbox on ONE piece. Other people are building the other pieces at the same time, so stay inside your piece.

FIRST: unzip complianceping-base.zip, read README.md, PROJECT_STATUS.md, docs/ARCHITECTURE.md, docs/MVP_SPEC.md and docs/parallel-work/CONTRACTS.md completely, then install: PostgreSQL 16 (create role complianceping/password complianceping with CREATEDB and databases complianceping and complianceping_test), backend: python -m venv .venv && pip install -c constraints.txt -e ".[dev]"; frontend: npm ci. Run the full test suites BEFORE changing anything and record the baseline (backend 384 passed, frontend 167 passed).

RULES
1. Do not invent results. Say what you ran and paste real output. If you could not verify something, say so.
2. Work in small steps. After EVERY commit, export the whole repo as a zip (git archive) to your outputs folder. Sandboxes get reset and unexported work is lost.
3. Stay in your lane: create new files. Do not edit the shared files listed in docs/parallel-work/INTEGRATION.md except exactly as it says. Do not change existing behaviour or existing tests.
4. Tenant isolation, CSRF, role checks, audit entries without client names, and tests for all of them are mandatory (see CONTRACTS.md section 1 and 2). Use synthetic data only.
5. Quality gates in CONTRACTS.md section 2 must all pass. Then run tools/mutate.py (see its docstring) on your most important logic and report CAUGHT / NOT CAUGHT honestly; write tests for every NOT CAUGHT.
6. When finished, fill in PIECE_NOTES.md (template in docs/parallel-work/INTEGRATION.md) and export the final zip.

## YOUR PIECE: dashboard, audit log viewer, CSV export
Implement DASH-1 and DASH-2 and AUD-2 in docs/MVP_SPEC.md, plus CSV export.

**Backend (new files):** `app/services/dashboard.py`, `app/services/exports.py`, routes `/api/dashboard`, `/api/audit-logs`, `/api/exports`. No new tables.
- **Dashboard** `GET /api/dashboard` (filters: assigned user, compliance type, date range): active clients; tasks overdue / due soon / upcoming / completed in a period; documents awaiting review, missing documents, recently received (call `document_metrics` from CONTRACTS.md section 4, stubbed until integration); recent reminder activity (stub `reminder_metrics`); tasks completed during a selected period. **Every number must equal the row count of the list it links to** (tiles link to existing pages using their URL filters, e.g. `/tasks?status=overdue&type=...&assignee=...`; look at `frontend/src/pages/TasksPage.tsx`). Reuse the existing task status rules in `app/services/tasks.py` (do not re-implement them; a test must prove dashboard counts equal `/api/compliance-tasks/summary`).
- **Audit log viewer** `GET /api/audit-logs` (admin only): filter by action, entity type, actor, date range; paginated; newest first; details shown as stored (they are already redacted).
- **CSV export** `GET /api/exports/clients.csv` and `/api/exports/tasks.csv` (staff and admin; streamed; filters like the lists): **neutralise spreadsheet formula injection**: any cell starting with `=`, `+`, `-`, `@`, tab or CR gets a leading apostrophe; UTF-8 with BOM so Excel opens it; proper quoting; row cap with a clear message; audit-log each export (who, which, row count, no data).
**Frontend (new files only):** (the ONE allowed edit to a shared frontend file: add the word `export` before `async function request` in `src/lib/api.ts` so your API file can reuse it (it already handles JSON, the CSRF header and 401 handling). Pieces B, C and D make this identical one-word change, so it merges cleanly) Dashboard page (`/dashboard`, make it the landing page after login by describing the one-line change in PIECE_NOTES), tiles with loading/empty/error states and drill-down links, filters, an Audit log page (admin only), and Export buttons on the clients and tasks lists described as one-line additions in PIECE_NOTES. Export `dashboardRoutes` from `src/pages/dashboard/routes.tsx`.

Acceptance: counts-equal-lists tests, timezone edge tests, tenant isolation, role tests (audit viewer admin-only), formula-injection tests with hostile cell values, large-export test. Mutation-check the counts and the CSV neutraliser.
