# Piece B: Documents UI (frontend only)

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

## YOUR PIECE: the documents screens (frontend only)
The backend for documents is being built by someone else at the same time. **Build against the API contract in docs/parallel-work/CONTRACTS.md section 5 using mocked fetch** (see src/test/mockFetch.ts and the existing page tests for the pattern). Do not write any backend code.

Build, in NEW files only (types in `src/lib/types.documents.ts`, API calls in `src/lib/api.documents.ts`; do not edit `types.ts`; the ONE allowed edit to a shared frontend file: add the word `export` before `async function request` in `src/lib/api.ts` so your API file can reuse it (it already handles JSON, the CSRF header and 401 handling). Pieces B, C and D make this identical one-word change, so it merges cleanly):
1. **Checklists page** (`/checklists`): list templates; admins create, edit (replace items, reorder by moving up/down, required checkbox) and delete (two-step confirmation); staff see read-only.
2. **Task detail page** (`/tasks/:id`): header (client, type, period, effective due date, status); the document checklist with a completion bar (`completion_percent` may be null), each document row showing status badge, description, rejection reason, files with download links, and only the actions allowed by `allowed_next`; reject requires a reason; "Mark as received" (missing->submitted) for offline documents; add a document by hand; apply a template (select + button, reports created/skipped); staff upload a file on the client's behalf (client-side checks: PDF/JPEG/PNG, 10 MB); per-document history drawer from the events endpoint; **Upload links** section: create (expiry in days), show the full link ONCE with a copy button and a clear "you won't see this again" note, list existing links with status and Revoke (two-step).
3. **Public upload page** (`/u/:token`, outside the login shell, no cookies): shows the firm and what is needed, one file picker per requested document, client-side type/size checks with friendly messages, upload progress and per-document results, rejection reasons shown, "all done" state, a generic friendly screen for an invalid/expired link (never reveal which), and it must work well on a phone. It must not store the token anywhere (no localStorage, no analytics) and must send `Referrer-Policy: no-referrer` via meta tag (already in index.html).
4. Links: make the client name/period in the existing Tasks page row link to `/tasks/:id` ONLY by describing the one-line change in PIECE_NOTES (do not edit TasksPage).
Export a `documentRoutes` array (React Router route objects) from `src/pages/documents/routes.tsx`; the integrator registers it.

Acceptance: every state of every screen (loading, empty, error with retry, success) tested; the "state that must survive a remount lives in the parent" and "ignore superseded responses" rules honoured; accessibility basics (labels, roles, keyboard); mutation-check your key behaviours. Frontend gates only.
