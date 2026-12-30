# Changelog

All notable changes to Aksara Core Network are recorded here, newest first.
The project uses one version for the whole repository (API and web).

## Unreleased

### Added

- Site admins can set the mail server in the app, under Settings → Email delivery, without editing the environment or redeploying. The password is stored encrypted and never shown again. The `SMTP_*` and `MAIL_FROM*` variables keep working until something is saved there. On a public demo the form is locked.
- One server can now run more than one copy of the platform: give each further Dokploy stack its own `STACK_NAME`, which renames its web and API containers and its internal network. Existing installs need no change.
- Domain frameworks now do something. When you start an AI review of your own manuscript you can pick one of your frameworks, and the Domain Expert agent checks the paper against its criteria. Before, frameworks could be written but no review ever used them.
- The publisher portal can have a cover photo behind the publisher's name, like the Cover template on journal sites. Upload one under Settings → Publisher portal: landscape PNG, JPEG or WebP, up to 5 MB. Without one the portal looks the same as before.
- The publisher portal can show the publisher's office address in its footer, below the © line. Fill it in under Settings → Publisher portal. Left empty, nothing shows.
- The publisher portal can show a WhatsApp button in its footer, next to the contact email. Enter the number with its country code, or paste a `wa.me` link, under Settings → Publisher portal.
- Bahasa Indonesia now comes with the app. A new install has it ready to choose under Settings → Interface language, and each deploy updates an installed pack that is older than the one in the release. English stays the default. A pack you remove stays removed.
- Journal pages now show the publisher in the footer: "Published by" and the logo from Settings → Publisher portal, linked to the portal. Without a logo it shows the name. It replaces the © line, which stays only on journals whose own settings name a different publisher.
- The footer of every journal page now shows the journal's license, with a link to its text, once one is set in the journal's settings.
- The public demo's sample journal now has a logo and a cover picture, and uses the Cover template, so visitors see what a branded journal site looks like. On a running demo they appear after the next reset.

### Changed

- Uploaded logos are larger on computers, up to 320 × 80 px instead of 192 × 48, on the publisher portal and on journal sites. On phones the portal's logo is a little larger too.
- On a publisher portal with a cover photo, the "About" text now sits below the photo instead of on top of it, so it stays readable whatever the picture. The name stays on the photo.
- Sharing a link to the publisher portal now shows its cover photo, and a description cut to 160 characters.
- The publisher portal's journal list shows each logo in a wide box instead of a small square, so a 4:1 logo can be read. On phones the logo sits above the journal's name.
- The publisher portal's footer is on one line on computers, like the footer of journal pages: the © line, the contact links, and the Aksara logo. It leaves out the website when that is the portal's own address. Links in both footers are underlined, and their text is the same size.
- On the publisher portal, each journal has an arrow and changes colour under the mouse, and the contact links in the footer are larger.
- Journal specs has a button (a globe) that opens each journal's Public site page, where its logo, cover and look are set. Before, you had to open another page of the journal first.
- In a journal's description, scope and author guidelines, lines that start with `- ` or `1. ` now show as an indented list on the public page. Before, they showed as plain text.
- The large text boxes in Journal settings are taller and grow with what you write.
- Emails now use your `MAIL_FROM_NAME` in their subjects and text, not only as the sender's name. Before, they always said "Aksara Core Network".
- A journal's home page and the publisher portal no longer show the name twice at the top. Without a logo, the header now shows a small letter mark, and the name appears once, below it. Other journal pages keep the name in the header.
- The logo and cover photo settings, for journals and for the publisher portal, now say which size works best: 800 × 200 px (4:1) for a logo and 2400 × 800 px (3:1) for a cover. Short tips under each upload say what else makes a good picture, such as which part of a cover shows on every screen.
- Browser tabs now show your install's own domain (`DOMAIN`), such as `journals.example.org`, instead of "Aksara Core Network — AI-Native Journal Management". Shared links use it too. Journal pages and the publisher portal keep their own names.
- Each of the six AI review agents (scope, methodology, writing, compliance, domain expert and summary) now follows its own instructions. Before, all six were sent the same general reviewer instructions, so their comments overlapped. Expect reviews to read differently from earlier ones.
- An AI review that hits a temporary error is tried again quietly. It shows as failed only after the last attempt. Before, it showed "failed" and then started again.
- The reviewer pool screens, API error messages, and Bahasa Indonesia language pack now call the reviewer network "Aksara Review" instead of "ARN". Keys (starting with `arnk_`), webhook headers, and environment variables keep their existing names.
- Subtle motion and transitions across the web app: press feedback on buttons, staggered reveals on dashboard lists, demo role cards, and landing page grids, pop-in animation on the notification menu, trigger-anchored confirmation dialogs, and smoother sidebar and progress bar transitions. All motion turns off when `prefers-reduced-motion` is set.
- A public demo can now run with the reviewer pool on. The sample journal's connection to the reviewer network comes from three new settings (`DEMO_ARN_BASE_URL`, `DEMO_ARN_KEY`, `DEMO_ARN_WEBHOOK_SECRET`) and is written on every deploy and nightly reset. On a demo, nobody can change ARN's address or connect or disconnect a journal. Before, the API refused to start with demo mode and the reviewer pool both on.
- The Bahasa Indonesia language pack (`language-packs/id.json`, now version 1.1.6) covers every screen again: free jobs and the manuscript's language in the reviewer pool, the publisher portal, and the new History and Activity wording.
- The dashboard menu has a new "My AI tools" section for everyone: Knowledge base, Domain frameworks and AI providers. These hold each user's own documents, review criteria and API keys. The "Configure" section, with Journal specs, now shows only to platform admins and journal staff, so authors and reviewers no longer see it.
- The knowledge base has its own page (Dashboard → My AI tools → Knowledge base) instead of a tab in Journal specs.
- Public pages and PDFs load faster on installs behind Dokploy or a Cloudflare tunnel. The web app now calls the API inside the Docker network, and with the new `STORAGE_INTERNAL_ENDPOINT` setting the API and worker read and write files the same way, instead of going out to the internet and back.
- Large lists open faster: an issue's table of contents, the editor's issue page, the production queue and OAI-PMH harvests now need a handful of database queries, however many articles they list.
- Pages download less: about 20 KB less JavaScript on public journal pages and in the dashboard, and smaller logo and icon files. Opening a manuscript in the dashboard loads its data once instead of twice.
- The limits on reading public journals, issues and articles went up from 30 or 60 to 600 requests a minute. All visitors share them, because the pages are rendered on the web server, so a search engine crawling the site could cause error pages.
- The scheduler (`beat`) uses about 60 MB of memory instead of about 150 MB.
- Self-hosted installs with the bundled Caddy now compress API responses.

### Fixed

- The Aksara Core Network logo in the footer of journal sites now opens https://aksara.science, as it does on the publisher portal. Before, it opened the install's own home page.
- On phones, all of a journal's buttons on Journal specs can be reached. Before, the last ones ran off the edge of the screen.
- The footer of the publisher portal and of journal sites stays at the bottom of the window on short pages. Before, it floated in the middle with empty space below it.
- Uploaded logos can be read in dark mode, on public pages and in the settings previews: they now sit on a white plate. Before, a dark logo almost disappeared into the dark page.
- A language pack you just installed can be chosen under Settings → Interface language straight away. Before, the list could go on saying no other languages were installed for up to five minutes, even after reloading the page.
- Two people acting on the same manuscript at the same moment can no longer undo each other. Before, two editors starting a review together could open two rounds, and reopening a round could overwrite a decision that had just been sent. The second person is now told the step is no longer possible.
- A review can no longer be submitted and cancelled at the same moment. Before, both worked, and a finished review could end up cancelled. The second person is now refused.
- Two quick clicks on "Start AI review", or on the reviewer's AI assistant, no longer start two reviews and two AI bills.
- Metadata extraction no longer erases a manuscript's title, abstract, keywords or authors when the AI finds none. An answer that can't be read is tried again, and then shows as failed. Before, it counted as a success.
- A paper no longer stays a draft when its last two co-authors confirm at the same moment.
- The review page shows live progress again: which agent is working, done or failed. It stayed empty for the whole review. Comments there now show the agent's name ("Methodology") instead of an internal code.
- An editor who is also an author of a manuscript no longer gets the notices about its reviews. Those emails named the reviewers.
- Work for the background worker is no longer lost when Redis drops out, or the API stops, just after a change was saved. Emails, AI reviews, the AI submission check, metadata extraction, review copies, OJS imports, Crossref and DOAJ deposits and calls to the reviewer network are saved in the database together with the change, and sent within a minute or two of Redis coming back. Before, the email was never sent, and a manuscript could stay "Processing" for good.
- Saving a change while Redis is down no longer freezes the API for about 20 seconds. It now takes about a second, however many emails the change sends.
- Emails, review copies, deposits and reviewer network calls wait until the change behind them is really saved. Some could go out just before, or be dropped when a small part of the same change was undone.
- Paying a pool reviewer and cancelling a pool job are retried every hour for three days when the reviewer network can't be reached, and then logged as an error. Before, they were dropped after about three hours.
- Accepting AI suggestions for a draft now saves everything or nothing. When one part was refused, such as a reference that was too long, the other parts were already saved, and trying again added the authors twice.
- When two AI drafts by the same person finish close together, each decision letter, translation or set of references is recorded against its own AI run.
- Tasks that wait more than an hour before trying again, such as a Crossref deposit, no longer run twice.
- Reviewer pool background jobs now run. Checking the reviewer network for news every 5 minutes, and telling it when a review was cancelled, declined or overdue or the final decision was made, went to a queue that no worker reads, so neither ever happened.
- One slow request no longer holds up everyone else. File uploads and downloads, sign-in, and adding a document to the knowledge base used to stop the whole API while they waited, and each slow download kept a database connection until it finished.
- The limit of 60 article PDFs a minute is now per reader. All readers shared it, and the next one was told the PDF was not found; a reader over the limit now gets "too many requests".
- Every event now reads as words instead of an internal code such as `pool_connector.job.posted`. A manuscript's History covers reviewer pool jobs, reviewer invitations and reviews, decisions ("Eve sent the decision: minor revision"), copyediting, proofs and publishing. A journal's Activity page covers settings changes (journal, AI policy, APC and payment details, indexing), AI providers, Crossref and DOAJ deposits, OJS imports, issues and reviewer pool updates.
- A journal's AI review guidelines are no longer sent to every signed-in user. In the dashboard's journal lists, only platform admins, the journal's staff and its reviewers see them. Assigned reviewers still see them in the reviewer portal.
- In dark mode, the "Open for submissions" badge on a journal's cover photo can be read. Before, it was pale green on white.

### Data and schema

- New `mail_settings` table: one row, only once a site admin saves a mail server in the app.
- New `queued_tasks` table: work waiting to be sent to the background worker, with its details encrypted. Rows are deleted once sent, so it is normally empty.
- `publisher_profile` gains four columns for the cover photo: `cover_id`, `cover_media_type`, `cover_width` and `cover_height`. It also gains `address` and `whatsapp`.

### Upgrade notes

- Run the database migrations (`make migrate`) before starting the new API and worker. The scheduler (`beat`) must be running, because it sends work that couldn't be sent straight away.
- After a worker crash, the task it was running now starts again after 3 hours instead of 1.
- On a deploy, the worker now gets up to 10 minutes to finish an AI review (`stop_grace_period` in `docker-compose.prod.yml`), so a deploy can take longer. The first deploy with this version still stops the old worker after 10 seconds: do it when no AI review is running.
- Dokploy installs with the bundled file storage: add `STORAGE_INTERNAL_ENDPOINT=http://aksara-storage:8333` to the environment and redeploy. Leave it out if you use an external S3 store. `API_INTERNAL_URL`, the web app's address for the API, is already set in `docker-compose.prod.yml`.
- Installs with `FEATURE_REVIEWER_POOL=true`: jobs queued before this upgrade stay in the old queue. To run them once, start `celery -A app.workers.celery_app worker -Q celery -n backlog@%h --concurrency=1` inside the worker container and stop it with Ctrl+C when it goes quiet. If you have changed the worker's `-Q` list, it must include `indexing`.
- Demo instances with `FEATURE_REVIEWER_POOL=true`: add `DEMO_ARN_BASE_URL`, `DEMO_ARN_KEY` and `DEMO_ARN_WEBHOOK_SECRET` to the environment and redeploy, or the sample journal stays unconnected. Other installs need nothing.
- Language packs update themselves on a deploy, so an installed Bahasa Indonesia pack moves to the version in this release (see Added). If you uploaded your own edited `id.json`, give it a higher `version` first, or this release's pack replaces it. If you run the services by hand, run `python -m app.cli.language_pack install-bundled` from `apps/api` after the migrations.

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
