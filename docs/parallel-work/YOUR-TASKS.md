# Your tasks (only you can do these)

Never paste secret keys into any Claude chat. They go only into your hosting provider's environment variables.

## Do first (30 minutes)
- [ ] Create a **private GitHub repository**. Unzip `complianceping.zip` into it and commit (the zip has no git history). Push. Turn on GitHub Actions and Dependabot. **This is your only durable copy**: our sandboxes have been reset twice.
- [ ] Keep every zip you are given until the repository has it.

## Accounts and credentials (needed for the final connect-and-deploy step)
- [ ] **Cloudflare R2:** create a bucket, keep it **private** (no public access, no custom public domain). Create an API token limited to that bucket with *Object Read & Write*. Note: account id, access key id, secret, bucket name. Decide the location hint; check Cloudflare's current documentation on whether a location hint is a guarantee, because client documents are involved.
- [ ] **Email provider** (Resend or Brevo): create an account; **verify your sending domain** (SPF, DKIM, DMARC records at your DNS provider); note the free-tier daily limits against your expected volume.
- [ ] **Render** (or another host): create an account. For any real data you need an always-on web service and a **paid PostgreSQL with backups**; free tiers sleep and free databases expire.
- [ ] A **domain name** (for the app and the sending address).
- [ ] Generate two secrets locally: `python -c "import secrets; print(secrets.token_urlsafe(48))"` (once for `SECRET_KEY`, once for `TICK_SECRET`).

## Decisions I need from you
- [ ] Which pieces do you want to build yourself, and which go to other Claude sessions?
- [ ] Default reminder schedule (for example 7 and 2 days before, on the day, 3 days after).
- [ ] Data retention: how long uploaded documents are kept after a task completes.
- [ ] Who are the admins at the pilot firm; the sender name and address for reminders.
- [ ] Any rule from the pilot firm on where documents may be stored.

## Testing only a person can do
- [ ] Click through every screen in a **real browser** (Chrome and Safari), including logging out and back in.
- [ ] Open the client upload link on a **real phone** on mobile data; try a photo, a PDF, a wrong file type and an oversized file.
- [ ] Try an expired and a revoked link.
- [ ] Take the screenshots for the README (instructions will be in the README).

## Before any real client document is uploaded (hard stop)
- [ ] The security checklist (from piece E) is complete and signed off by you.
- [ ] A **qualified person** has reviewed the data-protection and professional-confidentiality position (India's DPDP Act and your firm's duties). I cannot give legal advice.
- [ ] A restore from backup has actually been tested.
- [ ] The pilot firm has agreed in writing to what is stored, where, for how long, and how it is deleted.
- [ ] Start with **synthetic data** for at least a week.
