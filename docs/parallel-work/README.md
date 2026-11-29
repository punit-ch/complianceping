# Parallel work pack

The remaining work is split into pieces that can be built at the same time (by you, by other Claude
sessions, and by the main session) and merged afterwards. **Read `CONTRACTS.md` first**: it fixes the
interfaces so the pieces fit together.

## The pieces

| Piece | Who | Builds | Depends on (at build time) | New tables / route prefix |
|---|---|---|---|---|
| **A. Core documents** | main session | document requests (state machine), storage in Cloudflare R2, secure upload links, public upload endpoints, staff review/download, integration of everything | base only | `checklist_*`, `document_*`, `upload_tokens`, `uploaded_documents`, `public_attempts`; `/api/checklist-templates`, `/api/document-requests`, `/api/upload-links`, `/api/public/upload` |
| **B. Documents UI** | other Claude session | templates page, task detail page (checklist, files, upload links), public upload page | the **contract only** (builds against mocked `fetch`) | frontend only |
| **C. Reminders and email** | other Claude session | reminder rules, persistent idempotent reminders, email sending with test mode, scheduler tick, daily digest, email templates | base + the contract's `missing_counts` interface (stub until integration) | `reminder_rules`, `reminders`, `email_templates`, `digest_runs`; `/api/reminder-rules`, `/api/reminders`, `/api/email-templates`, `/api/digests`, `/api/internal` |
| **D. Dashboard, audit viewer, exports** | other Claude session | dashboard with drill-down, audit log viewer, CSV export | base + the contract's metrics interfaces (stubs until integration) | no tables; `/api/dashboard`, `/api/audit-logs`, `/api/exports` |
| **E. Deployment and pilot kit** | other Claude session | Render configuration, runbooks, security checklist, pilot kit, diagrams, README polish, smoke script | base | `render.yaml`, `scripts/`, `docs/ops/`, `docs/pilot/` |
| **You** | you | accounts, credentials, decisions, real-browser testing, pilot recruiting | n/a | see `YOUR-TASKS.md` |

Pieces B to E touch **different files** on purpose. The few shared files (`main.py`, `models/__init__.py`,
`App.tsx`, `AppShell.tsx`, `api.ts`, `types.ts`) are listed in `INTEGRATION.md`; pieces must not edit them
except exactly as described there.

## How to run a piece
1. Give the other Claude session the **base archive** (`complianceping-base.zip`) and paste the matching
   `PIECE-*.md` as its first message.
2. It works, tests, and exports its **whole repo as a zip after every commit** (sandboxes get reset and
   unexported work is lost) plus a filled-in `PIECE_NOTES.md` (template in `INTEGRATION.md`).
3. You bring the zips back to the main session; `INTEGRATION.md` describes the merge and the gates every
   piece must pass before it is accepted.

## Honest trade-offs
Parallel work is faster overall but adds integration cost. The risks and how they are handled:
- **Conflicting conventions** are handled by `CONTRACTS.md` and by running the same quality gates on every piece.
- **Overstated claims.** Other sessions can be wrong about their own work, so the main session re-runs
  every gate and spot-checks with `tools/mutate.py` before merging. Never merge on a piece's say-so.
- **Migration conflicts** (several pieces adding Alembic revisions off the same head) are fixed by
  re-chaining at integration; see `INTEGRATION.md`.
