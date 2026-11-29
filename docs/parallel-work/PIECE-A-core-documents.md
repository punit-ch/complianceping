# Piece A: Core documents (main session)

Order of work, each step committed and exported:
1. Re-create the document-requests backend lost in the second reset (templates, requests, state machine, history, completion), with its 113 tests and mutation batches.
2. Storage: local and Cloudflare R2 drivers, production refuses local disk.
3. Upload tokens (256-bit, hash stored, expiry, revocation, task-scoped), public upload endpoints (signature-verified PDF/JPEG/PNG up to 10 MB, rate limits, identical error for every invalid link, token never logged), staff upload, review and audited download.
4. Implement the `missing_counts` and `document_metrics` interfaces.
5. Integrate pieces C, D, B, E in that order (see INTEGRATION.md), then the end-to-end acceptance run.
