# Piece C: Reminders and email (backend, plus a small admin UI)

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

## YOUR PIECE: automatic reminders, email sending, daily digest
Implement spec items REM-1 to REM-7 in docs/MVP_SPEC.md exactly (re-read them), plus the daily staff digest and editable email templates.

**Backend (new files):** models `reminder_rules`, `reminders`, `email_templates`, `digest_runs` (all with firm_id and composite FKs); services in `app/services/reminders.py` and `app/services/email_templates.py`; email in `app/integrations/email.py`; routes under `/api/reminder-rules`, `/api/reminders`, `/api/email-templates`, `/api/digests`, `/api/internal/tick`.
- **Rules** are firm-configurable (admin): kinds `upcoming_deadline`, `missing_documents`, `overdue`, `link_expiring`; offsets in days relative to the task's *effective due date* (override beats schedule; see `app/services/tasks.py`) in the **firm's timezone**; optional repeat interval; linked email template; active flag.
- **Persistent, idempotent reminders:** generating reminders writes rows with a unique `dedupe_key` (task, rule, scheduled local date); a restart or a double run never creates or sends twice. Statuses: pending, sending, sent, failed, cancelled. Claim due rows with `SELECT ... FOR UPDATE SKIP LOCKED` so two workers never send the same one. Retry transient failures with backoff up to N attempts, then `failed`; permanent failures are not retried. Completing a task, archiving the client, or pausing cancels pending reminders. Re-check state at send time (a missing-documents reminder is skipped if nothing is missing any more; use the `missing_counts` interface in CONTRACTS.md section 4, with a stub until integration).
- **Email provider interface** with an SMTP implementation and an HTTP-API implementation (Resend and Brevo are both acceptable; make the provider swappable by setting). **TEST MODE IS ON BY DEFAULT**: all mail is redirected to a configured test recipient and clearly marked; real sending requires explicitly turning it off (and refuses in production without a verified sender configured). From address and reply-to come from firm settings; a sending quota guard (daily cap setting) prevents blowing through a free tier.
- **Scheduler:** one function `run_tick(db, now)` does everything (generate due reminders, send them, build digests). Trigger it three ways: APScheduler inside a long-running process (optional), a CLI `python -m app.cli tick`, and a protected HTTP endpoint `POST /api/internal/tick` secured by a shared secret header (`X-Tick-Secret`, setting `TICK_SECRET`, constant-time compare) so an external cron can call it when the host sleeps. Document all three.
- **Daily digest** for staff (their assigned clients: overdue, due soon, documents awaiting review via a stubbed `document_metrics` interface) using `digest_runs` (unique per firm, user, local date) for idempotency.
- **Templates:** admin-editable subject/body with a *whitelist* of placeholders (client name, document list, due date, upload link, firm name); unknown placeholders rejected; rendering must be injection-safe (autoescape HTML, no format-string attacks).
- Add `reminder_metrics` per CONTRACTS.md section 4.
**UI (new files only, optional last):** (the ONE allowed edit to a shared frontend file: add the word `export` before `async function request` in `src/lib/api.ts` so your API file can reuse it (it already handles JSON, the CSRF header and 401 handling). Pieces B, C and D make this identical one-word change, so it merges cleanly) Reminders page (history, filter by status, cancel/pause), reminder rules and templates editor; follow existing page patterns; export a `reminderRoutes` array.

Acceptance: tests for idempotency (run the tick twice, restart simulation), concurrency (two claims), retry/backoff, test-mode redirection, timezone edge (midnight in Asia/Kolkata vs UTC), cancellation, tenant isolation, secret-protected tick endpoint, template injection attempts. Mutation-check the idempotency and test-mode logic. **No real emails are ever sent in tests**; use a fake provider.
