# Changelog

All notable changes to Aksara Core Network are recorded here, newest first.
The project uses one version for the whole repository (API and web).

## Unreleased

### Changed

- The reviewer pool screens, API error messages, and Bahasa Indonesia language pack now call the reviewer network "Aksara Review" instead of "ARN". Keys (starting with `arnk_`), webhook headers, and environment variables keep their existing names.
- Subtle motion and transitions across the web app: press feedback on buttons, staggered reveals on dashboard lists, demo role cards, and landing page grids, pop-in animation on the notification menu, trigger-anchored confirmation dialogs, and smoother sidebar and progress bar transitions. All motion turns off when `prefers-reduced-motion` is set.
- A public demo can now run with the reviewer pool on. The sample journal's connection to the reviewer network comes from three new settings (`DEMO_ARN_BASE_URL`, `DEMO_ARN_KEY`, `DEMO_ARN_WEBHOOK_SECRET`) and is written on every deploy and nightly reset. On a demo, nobody can change ARN's address or connect or disconnect a journal. Before, the API refused to start with demo mode and the reviewer pool both on.
- The Bahasa Indonesia language pack (`language-packs/id.json`, now version 1.1.0) covers every screen again: free jobs and the manuscript's language in the reviewer pool, the publisher portal, and the new History and Activity wording.
- The dashboard menu has a new "My AI tools" section for everyone: Knowledge base, Domain frameworks and AI providers. These hold each user's own documents, review criteria and API keys. The "Configure" section, with Journal specs, now shows only to platform admins and journal staff, so authors and reviewers no longer see it.
- The knowledge base has its own page (Dashboard → My AI tools → Knowledge base) instead of a tab in Journal specs.
- Public pages and PDFs load faster on installs behind Dokploy or a Cloudflare tunnel. The web app now calls the API inside the Docker network, and with the new `STORAGE_INTERNAL_ENDPOINT` setting the API and worker read and write files the same way, instead of going out to the internet and back.
- Large lists open faster: an issue's table of contents, the editor's issue page, the production queue and OAI-PMH harvests now need a handful of database queries, however many articles they list.
- Pages download less: about 20 KB less JavaScript on public journal pages and in the dashboard, and smaller logo and icon files. Opening a manuscript in the dashboard loads its data once instead of twice.
- The limits on reading public journals, issues and articles went up from 30 or 60 to 600 requests a minute. All visitors share them, because the pages are rendered on the web server, so a search engine crawling the site could cause error pages.
- The scheduler (`beat`) uses about 60 MB of memory instead of about 150 MB.
- Self-hosted installs with the bundled Caddy now compress API responses.

### Fixed

- Reviewer pool background jobs now run. Checking the reviewer network for news every 5 minutes, and telling it when a review was cancelled, declined or overdue or the final decision was made, went to a queue that no worker reads, so neither ever happened.
- One slow request no longer holds up everyone else. File uploads and downloads, sign-in, and adding a document to the knowledge base used to stop the whole API while they waited, and each slow download kept a database connection until it finished.
- The limit of 60 article PDFs a minute is now per reader. All readers shared it, and the next one was told the PDF was not found; a reader over the limit now gets "too many requests".
- Every event now reads as words instead of an internal code such as `pool_connector.job.posted`. A manuscript's History covers reviewer pool jobs, reviewer invitations and reviews, decisions ("Eve sent the decision: minor revision"), copyediting, proofs and publishing. A journal's Activity page covers settings changes (journal, AI policy, APC and payment details, indexing), AI providers, Crossref and DOAJ deposits, OJS imports, issues and reviewer pool updates.
- A journal's AI review guidelines are no longer sent to every signed-in user. In the dashboard's journal lists, only platform admins, the journal's staff and its reviewers see them. Assigned reviewers still see them in the reviewer portal.

### Upgrade notes

- Dokploy installs with the bundled file storage: add `STORAGE_INTERNAL_ENDPOINT=http://aksara-storage:8333` to the environment and redeploy. Leave it out if you use an external S3 store. `API_INTERNAL_URL`, the web app's address for the API, is already set in `docker-compose.prod.yml`.
- Installs with `FEATURE_REVIEWER_POOL=true`: jobs queued before this upgrade stay in the old queue. To run them once, start `celery -A app.workers.celery_app worker -Q celery -n backlog@%h --concurrency=1` inside the worker container and stop it with Ctrl+C when it goes quiet. If you have changed the worker's `-Q` list, it must include `indexing`.
- Demo instances with `FEATURE_REVIEWER_POOL=true`: add `DEMO_ARN_BASE_URL`, `DEMO_ARN_KEY` and `DEMO_ARN_WEBHOOK_SECRET` to the environment and redeploy, or the sample journal stays unconnected. Other installs need nothing.
- To get Indonesian on the new screens, install `language-packs/id.json` again (Settings → Language packs, or `python -m app.cli.language_pack install ../../language-packs/id.json` from `apps/api`). Until then those screens show English.

## 1.1.0 (2026-12-14)

### Added

- Publisher portal: a public page at `/journals` that lists every journal on the install, open or closed, with the publisher's name, description, logo, contact email, website and accent colour. Super admins set these under Dashboard → Settings → Publisher portal, and can choose whether the install's main address (`/`) shows the portal or the Aksara Core Network page.
- Reviewer pool: free jobs for diamond open access journals. If the reviewer network lets a journal post free jobs (its account declared that the journal charges no APC), the job form offers "Free job (diamond OA)", with no fee. After the editor confirms a reviewer, the job waits for the reviewer to accept, and they are invited once they do. If they decline, the job reopens with the other applicants. Approving a free review pays nothing, and the review actions say so.
- Reviewer pool: every job now carries the manuscript's language, which the editor picks in the job form (the journal's primary language is filled in). Applicant and search cards show the languages each reviewer reviews in, and whether they take free jobs.

### Changed

- The reviewer pool connector now follows version 0.2.0 of the reviewer network's API.
- The API and the web app now share one version number. The API reported 0.1.0 (at `/health` and in its API docs) while the web app showed 1.0.0; both now say 1.1.0.

### Data and schema

- New `publisher_profile` table (one row) for the publisher's details and the home page choice.
- `pool_jobs` gains `language`, `free` and `acceptance_deadline`, and two statuses: awaiting acceptance and accepted. `fee_cents` is now empty on free jobs. Jobs posted earlier keep no language.

### Upgrade notes

- Run the database migrations (`make migrate`). Nothing else changes until a super admin switches the home page to the portal: `/` keeps showing the Aksara Core Network page.
- Reviewer pool users: the reviewer network must be on API version 0.2.0 before you upgrade. A network still on 0.1.0 refuses every job this release posts, because each job now carries a language.

## 1.0.0 (2026-12-11)

- Initial public release.
