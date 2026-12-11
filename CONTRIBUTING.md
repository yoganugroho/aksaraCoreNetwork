# Contributing to Aksara Core Network

Thanks for helping. This is an open-source journal management system (AGPLv3, see [LICENSE](LICENSE)). Contributions are accepted under the same license.

## Set up

Requirements: Docker, Python 3.12+, Node 20+.

```bash
make setup        # copies .env.example to .env and installs API + web dependencies
make infra        # Postgres (pgvector), Redis, SeaweedFS (S3)
make migrate
make test-db      # once: creates the acnetwork_test database
```

Run the app in three terminals: `make dev-api` (port 8000), `make dev-web` (port 3001), `make dev-worker` (Celery). Grant yourself admin with `make grant-admin EMAIL=you@example.org`.

## Before you open a pull request

```bash
make test-api     # pytest with coverage; DB tests need `make infra`
make lint-api     # ruff check + ruff format --check on app/
make lint-web     # eslint
cd apps/web && node --test 'tests/**/*.test.mjs'
```

Write the test first when you change behaviour or fix a bug. Don't delete or weaken an existing test to make a change pass. If a test is wrong, say why in the PR.

## Proposing a change

Open an issue first for a new feature or a change in behaviour, so we can agree on the scope before you write code. Small fixes and refactors can go straight to a pull request.

## Rules that apply everywhere

- Check journal access with `require_journal_role` or `require_platform_role`. Never query roles inline in a router.
- Every AI call goes through the AI gateway (once it exists) so it's checked against the journal's policy and recorded. AI drafts; a human decides.
- Never log secrets, raw tokens or manuscript text.
- Errors use the RFC 7807 shape already used by the API.
- Ask in an issue before adding a dependency, changing the editorial state machine or the permission table, or changing a database schema.

## Code style

Python: ruff-clean; `Annotated` FastAPI dependencies; a service layer behind each router; rules kept as data where possible (see `app/core/permissions.py`). Comments explain *why*, not *what*.

Web: Next.js App Router with TypeScript. API calls go through `apps/web/src/lib/api.ts`.
