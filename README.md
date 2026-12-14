# Aksara Core Network

> **Open-Source, AI-Native Journal Management System**  
> Part of the [aksara.science](https://aksara.science) · [openjr.org](https://openjr.org)

Aksara Core Network is a self-hostable, multi-journal journal management platform built for academic publishers worldwide. It provides a complete editorial workflow with an AI-powered peer review assistant (ReviewerIntel), JATS XML publication output, and seamless OJS migration support.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 16 (App Router) · TypeScript · TailwindCSS v4 |
| Backend API | FastAPI (Python 3.12+) |
| ORM + Migrations | SQLAlchemy 2.0 + Alembic |
| Task Queue | Celery + Redis |
| Semantic Search | pgvector |
| File Storage | SeaweedFS (S3-compatible; any S3 works) |

---

## Quick Start

```bash
cp .env.example .env   # edit SECRET_KEY and ENCRYPTION_KEY
make infra             # start Postgres + Redis + SeaweedFS + Mailpit
make install           # install all dependencies
make migrate           # run DB migrations
make dev-api           # Terminal 1 — API on :8000
make dev-web           # Terminal 2 — Web on :3001
make dev-worker        # Terminal 3 — Celery worker (AI reviews + email)
```

Open http://localhost:3001. Dev email lands in Mailpit at http://localhost:8025
(use the Mailpit block in `.env.example`).

This is the development setup. To run it on a server, see [Deploy](#deploy).
The web app runs on port 3001 because Dokploy uses 3000. The Makefile uses pnpm
(`apps/web/pnpm-lock.yaml`).

The Makefile runs Python tools as `apps/api/.venv/bin/python -m <tool>`
(pytest, ruff, alembic, …) instead of the `.venv/bin/<tool>` scripts, because
those scripts hard-code the venv's original absolute path and stop working if
the checkout is moved or renamed. If you call tools by hand after moving the
repo, either use `python -m <tool>` too or recreate the venv
(`rm -rf apps/api/.venv && make install-api`).

### Admin access

Creating, editing and deleting journals requires the platform `SUPER_ADMIN`
role. Register an account, then grant it from the command line:

```bash
make grant-admin EMAIL=you@example.org            # grant
make grant-admin EMAIL=you@example.org REVOKE=1   # revoke
```

In production, run it inside the API container:
`docker exec aksara_api python -m app.cli.grant_admin you@example.org`

---

## Deploy

| Where | How | Guide |
|---|---|---|
| A server with [Dokploy](https://dokploy.com) | Compose service from this repo, **Compose Path `./docker-compose.prod.yml`**, routed with Dokploy Domains or a Cloudflare tunnel | [`docs/deploy-dokploy.md`](docs/deploy-dokploy.md) |
| A plain Linux server | `scripts/install.sh` builds and starts everything behind Caddy with automatic HTTPS | [`docs/self-hosting.md`](docs/self-hosting.md) |
| Your own machine | [Quick Start](#quick-start) above | |

Both server setups use `docker-compose.prod.yml`, which is self-contained: it
runs Postgres (pgvector), Redis, SeaweedFS, a one-shot `migrate` job, the API,
the Celery worker and beat, and the web app. You need three hostnames under one
parent domain (web, API, files).

Dokploy in short:

1. **Create Service → Compose**, repository `https://github.com/yoganugroho/aksaraCoreNetwork.git`, branch `main`, Compose Path `./docker-compose.prod.yml`.
2. Paste the environment block from the [guide](docs/deploy-dokploy.md#2-environment) with your hostnames and generated secrets.
3. Route `DOMAIN → web:3000`, `API_DOMAIN → api:8000`, `STORAGE_DOMAIN → seaweedfs:8333`.
4. **Deploy**, then create the admin: `docker exec -it aksara_api python -m app.cli.create_admin you@example.org`.

Optional features are off until you set them in the same environment (Dokploy's Environment tab, or `.env` when self-hosting) and redeploy: `FEATURE_DOI_REGISTRATION` with `CROSSREF_BASE_URL`, `FEATURE_JATS_EXPORT`, `FEATURE_OJS_IMPORTER`, `FEATURE_ORCID_AUTH`, `FEATURE_LOCAL_LLM`, `FEATURE_REVIEWER_POOL`. Crossref deposits go to its test system until `CROSSREF_BASE_URL=https://doi.crossref.org`. Each one is explained in [`.env.example`](.env.example).

---

## Roadmap

Status as of 2026-12-11.

| Milestone | Focus | Status |
|---|---|---|
| **M0** public alpha | The AI review product (ReviewerIntel), password reset, `LICENSE`, self-host install guide, secret scan | ✅ Closed 2026-11-18 |
| **M1** run a journal | Journal access, notifications, events, files, journal setup, AI gateway, submissions, editorial workflow, single- and double-blind peer review, decisions | ✅ Closed 2026-11-18 |
| **M2** publish and index | Production, publishing, indexing (meta tags, OAI-PMH, Crossref, DOAJ, JATS), OJS import, ORCID linking, i18n with language packs | ✅ Built |
| **M3** integrity and agents | Integrity checks, reviewer finder, `agent-api` (scoped tokens and an MCP server) | ⏳ Planned |
| **M4** paid reviewer pool | `pool-connector` to the separate reviewer network service, behind `FEATURE_REVIEWER_POOL` | 🔨 Connector built |

Billing is out of scope for this repo: no payment is taken or tracked here. A journal can publish its APC prices and how to pay them (bank transfer with SWIFT/BIC, PayPal) on its public page.

---

## Security

Please report vulnerabilities privately, not in a public issue. See [`SECURITY.md`](SECURITY.md).

---

## Documentation

- [`docs/deploy-dokploy.md`](docs/deploy-dokploy.md): deploy on Dokploy from GitHub
- [`docs/self-hosting.md`](docs/self-hosting.md): install on your own server, email, backups, upgrades
- [`CONTRIBUTING.md`](CONTRIBUTING.md): setup, tests, and how to propose a change
- [`CHANGELOG.md`](CHANGELOG.md): what changed in each version, and the steps to take when you upgrade

---

## License

[AGPLv3](LICENSE) (open-source core) · Commercial license for hosted SaaS extras.
