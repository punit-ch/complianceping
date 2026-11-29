# Integration guide (for the main session, and for you when you check a returned piece)

## 1. Shared files: who may touch them
| File | Rule |
|---|---|
| `backend/app/main.py` | Pieces provide `router` objects; **the integrator** adds the `include_router` lines. |
| `backend/app/models/__init__.py` | **Integrator** adds the exports (pieces list theirs in PIECE_NOTES). |
| `backend/tests/test_tenant_isolation.py` (`NON_TENANT_TABLES`) | Only a table with genuinely no firm (A's `public_attempts`) may be added; any piece that wants this must justify it in PIECE_NOTES. |
| `frontend/src/App.tsx`, `components/AppShell.tsx` | **Integrator** registers each piece's exported route array and nav links. |
| `frontend/src/lib/api.ts` | One allowed change in B, C, D: the word `export` before `async function request`. |
| `frontend/src/lib/types.ts`, existing pages and existing tests | Not to be edited. A piece that needs a change describes it in PIECE_NOTES. |
| `PROJECT_STATUS.md`, `docs/MVP_SPEC.md`, `docs/ARCHITECTURE.md` | Pieces do not edit; they put notes in PIECE_NOTES. The integrator updates them. |
| `backend/constraints.txt`, `frontend/package-lock.json` | A piece that adds a dependency says so in PIECE_NOTES with the reason, and runs `pip-audit` / `npm audit`. |

## 2. What every piece returns
A zip of its **whole repo** (`git archive`) plus a filled-in `PIECE_NOTES.md` at the repo root:
```
# PIECE_NOTES: <piece name>
Base: complianceping-base.zip  |  Alembic revision created: <id or none>  |  Date:
## What I built (user-visible behaviour, not file lists)
## Files added / files modified (modified must be empty or only the allowed edits)
## Wiring the integrator must add (exact lines for main.py, models/__init__.py, App.tsx, AppShell.tsx)
## Cross-piece interfaces: implemented / stubbed (names, where)
## New dependencies and new settings/environment variables
## Gate output (paste the real output of every command in CONTRACTS.md section 2)
## Mutation checks: batch file(s) in tools/mutations/, summary line
## Known gaps and decisions I made without asking
## Things I could not verify
```

## 3. Accepting a piece (never on its own say-so)
1. Unzip beside the base and run `diff -rq base piece`. Reject the piece (or revert the file) if any forbidden file changed or any existing test was edited.
2. Copy the new files in; apply the wiring from PIECE_NOTES.
3. **Re-chain migrations.** Each piece's migration has `down_revision = '9970a683cd2a'`. Merge order is A, then C, then others; for each later piece set `down_revision` to the previous piece's revision id, then run `alembic heads` (must show exactly one head), `alembic upgrade head`, `alembic downgrade base`, `alembic upgrade head`.
4. Run **all** gates (CONTRACTS.md section 2) on the merged tree; the full suites must pass, including the base tests.
5. Re-run the piece's own `tools/mutate.py` batches plus a few of mine; every NOT CAUGHT is a test to write.
6. Swap stubs for real implementations (`missing_counts`, `document_metrics`, `reminder_metrics`) and add a test that proves the swap.
7. Commit, **export the archive immediately**, update `PROJECT_STATUS.md`.

## 4. Merge order and final acceptance
Order: **A** (documents) -> **C** (reminders) -> **D** (dashboard) -> **B** (documents UI) -> **E** (deployment). After the last merge run the end-to-end scenario from `docs/MVP_SPEC.md` ("the demo script") through the real HTTP API with `scripts/smoke_test.py` (piece E) and by hand in a browser: create client -> configure deadline -> request documents -> send upload link -> client uploads from a phone -> staff reviews -> a reminder goes out once -> the dashboard reflects every step.
