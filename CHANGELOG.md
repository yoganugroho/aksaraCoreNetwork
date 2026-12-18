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

### Fixed

- Every event now reads as words instead of an internal code such as `pool_connector.job.posted`. A manuscript's History covers reviewer pool jobs, reviewer invitations and reviews, decisions ("Eve sent the decision: minor revision"), copyediting, proofs and publishing. A journal's Activity page covers settings changes (journal, AI policy, APC and payment details, indexing), AI providers, Crossref and DOAJ deposits, OJS imports, issues and reviewer pool updates.
- A journal's AI review guidelines are no longer sent to every signed-in user. In the dashboard's journal lists, only platform admins, the journal's staff and its reviewers see them. Assigned reviewers still see them in the reviewer portal.

### Upgrade notes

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
