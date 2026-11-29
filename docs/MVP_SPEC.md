# CompliancePing: MVP specification

Priorities: **P0** = needed for the end-to-end demo, **P1** = needed before any pilot, **P2** = after the core works.
Each criterion has an ID. A feature is "done" only when its criteria have passing tests (or a documented manual check) and its limitations are written down.

## End-to-end success scenario (the demo script)
1. Admin logs in, creates a client, assigns it to a staff member.
2. Admin defines a compliance type and a schedule period with a due date (demo data, clearly flagged).
3. Staff generates the task for the client, applies a checklist template, and requests documents.
4. Staff sends a secure upload link; the "client" uploads a PDF without an account.
5. Staff reviews and accepts one document and rejects another with a comment; the client re-uploads.
6. A reminder is sent (to the test recipient) exactly once, even if the scheduler runs twice.
7. The dashboard reflects every state change and each metric drills into the matching list.

## P0: Authentication and tenancy
_Status (T1.2): AUTH-1, 2, 3, 4, 6, 7 implemented and tested. AUTH-5 is proven for clients (T1.3); each later resource must add its own cross-firm tests._
- **AUTH-1** Valid credentials create a server-side session. Cookie is HttpOnly, SameSite=Lax, Secure outside development. Wrong password and unknown email return the same 401 message.
- **AUTH-2** Logout revokes the session in the database; the old cookie is rejected afterwards.
- **AUTH-3** Sessions expire (idle and absolute limits); expired sessions are rejected.
- **AUTH-4** State-changing requests without a valid CSRF token are rejected (403).
- **AUTH-5** Every query on tenant tables is scoped by firm. Requesting another firm's object by ID returns 404. Each resource has a cross-firm test.
- **AUTH-6** Staff get 403 on admin-only actions. Inactive users cannot log in.
- **AUTH-7** Repeated failed logins are rate limited per account and IP.

## P0: Team management and audit
_Status (T1.5): USR-1 to USR-6 and AUD-1 implemented and tested. Viewing the audit log (AUD-2) is Week 5._
- **USR-1** Any logged-in user can list their firm's users; only admins can create, edit, deactivate or reset passwords. A client-supplied `firm_id` is rejected.
- **USR-2** The firm always keeps at least one active admin: demoting or deactivating the last one is refused (409). Nobody can deactivate their own account.
- **USR-3** Deactivating a user ends all their sessions immediately, and reactivating does not bring old sessions back.
- **USR-4** An admin can reset another user's password (their sessions end). Admins change their own through "change password".
- **USR-5** Changing your own password requires the current one, ends your *other* sessions, and wrong guesses count toward the login rate limit. A wrong current password is a 400, not a 401, so the UI does not mistake it for an expired session.
- **USR-6** Another firm's user is indistinguishable from a missing one (identical 404).
- **AUD-1** Every user-management action writes an audit entry (actor, action, entity, before/after) in the same transaction, with secrets redacted. Entries are ordered by true event time.
- **AUD-2 (P1)** Admins can browse the audit log.

## P0: Clients
_Status (T1.3, T1.6): CLI-1 to CLI-5 implemented and tested, including cross-firm isolation (completes AUTH-5 for clients)._
- **CLI-1** Create, update and archive clients. Archived clients are hidden by default, restorable, never hard-deleted.
- **CLI-2** Search by name/email; filter by assignee, type and status; paginated.
- **CLI-3** Assign a client to a staff member of the same firm only (enforced by the database).
- **CLI-4** CSV import is dry-run by default and all-or-nothing: any invalid row means nothing is imported. Errors carry the spreadsheet row number, column and a plain-language message. Rows whose email already exists in the firm (including archived clients) or repeats within the file are reported and skipped, never merged. Columns that are not stored (PAN, GSTIN, ...) are ignored with a visible warning. Limits: 2 MB, 5,000 rows. A downloadable template is provided.
- **CLI-5** In the browser, staff can add a client, edit it (only changed fields are sent), assign it to an active team member, archive and restore it, and import a CSV with a check-then-confirm flow.

## P0: Compliance calendar
_Status: COMP-1 to COMP-8 are implemented and tested, backend and screens._
- **COMP-1** Admin defines compliance types and schedule periods with due dates. No due date exists in code.
- **COMP-2** Generating tasks for a period creates one per applicable *active* client; running it twice creates no duplicates (database unique constraint), and running it again picks up clients who gained the type later. Archived clients get none; their tasks disappear from lists and counts and return on restore.
- **COMP-3** Status is derived, never stored: upcoming, due soon, overdue, completed. "Today" is the firm's calendar date (just after midnight in India it is still yesterday in UTC). A task due today is *due soon*, not overdue; due-soon covers today through today + N days (default 7, set per firm, 1 to 90). Filtered lists and summary counts always agree with the status shown on each task, including overrides.
- **COMP-4** Staff or admins can override one task's due date. A reason (3+ characters) is mandatory and enforced by the database as well as the API; the audit entry records who, the date before and after, the scheduled date, and the reason. Overrides can be removed, win over later changes to the scheduled date, and are refused on completed tasks (reopen first).
- **COMP-8** The **Tasks** page is the work queue: clickable status chips with counts (from the same rules as the list), filters by compliance type and client assignee, pagination, and per-row Complete / Reopen / Change due date (reason required) / Restore date. Every filter lives in the URL, so back, bookmarks and links from other screens (a future dashboard tile) open the exact filtered list. Counts and list refresh together after every action.
- **COMP-7** A mistaken period can be deleted only while no task exists for it. Demo data can be purged in one action; the purge refuses rather than delete a demo type that has been given real periods.
- **COMP-5** Sample data carries an `is_demo` flag and a visible banner. Seeding only runs when explicitly invoked (`python -m app.cli seed-demo`), and its dates are invented on purpose.
- **COMP-6** Every period records where its due date came from (a source note). Periods without one are flagged in the UI, and blank notes are stored as NULL so "no source" has one representation. Changes to a due date are audit-logged with before and after.

## P0: Document checklists
- **DOC-1** Checklist templates are reusable. Applying one to a task creates document requests. Completion % = accepted / required.
- **DOC-2** Status flow: missing → requested → submitted → accepted | rejected; rejected → submitted again. Invalid transitions are refused. History is preserved.
- **DOC-3** Rejection requires a comment, shown to the client on the upload page.

## P0: Secure upload links
- **UP-1** A link is bound to one task and exposes only requests still awaiting a document. Token has 256 bits of entropy; only its hash is stored.
- **UP-2** Unknown, expired and revoked tokens show the same generic page (no oracle for "token once existed").
- **UP-3** Only PDF, JPEG and PNG up to 10 MB. Size and magic bytes are checked; extension and declared MIME must agree. Rejections give a clear message and an audit event.
- **UP-4** Files are stored under server-generated keys in private storage. The original filename is display text only. Nothing is reachable by URL without authorization.
- **UP-5** Staff download through an authenticated, short-lived path, served as an attachment with `nosniff`.
- **UP-6** The token never appears in application logs or the Referer header (tested).
- **UP-7** The upload endpoint is rate limited per token and IP.

## P0: Reminders
- **REM-1** Reminder rows are created ahead of time with a unique dedupe key (task, rule, scheduled date). Creating them twice yields one row.
- **REM-2** Workers claim due rows with `FOR UPDATE SKIP LOCKED`. Two concurrent workers send each reminder at most once.
- **REM-3** Transient send failures are retried with backoff up to N attempts, then marked `failed` and shown in the UI. Permanent failures are not retried.
- **REM-4** Test mode redirects all outgoing mail to a configured address and is **on by default**.
- **REM-5** Completing a task, or pausing a client or task, cancels pending reminders.
- **REM-6** Restarting the app mid-run never resends a reminder already marked sent.
- **REM-7** Missing-document reminders re-check document state at send time and skip if nothing is missing.

## P0: Dashboard
- **DASH-1** Metrics: active clients, due soon, overdue, missing documents, awaiting review, recently received. Each opens a filtered list whose row count equals the metric.
- **DASH-2** Filters by client, staff, compliance type, status and date range; loading, empty and error states; pagination.

## P1/P2
Audit trail viewer, editable email templates, daily staff digest, CSV export, link-expiry reminders, activity history, richer role permissions.
