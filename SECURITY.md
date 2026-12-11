# Security policy

## Reporting a vulnerability

Please don't open a public issue for a security problem. Use GitHub's private reporting instead: **Security → Report a vulnerability** on this repository.

Include what you can of:

- the affected component (API, web app, worker, a compose file or the install script) and version or commit;
- steps to reproduce, or a proof of concept;
- what an attacker could do with it.

You'll get an acknowledgement within a week. Please give us a reasonable time to ship a fix before you disclose it publicly.

## Supported versions

The project is pre-1.0. Fixes go to the `main` branch only; upgrade by redeploying from `main` (see [Upgrades](docs/deploy-dokploy.md#upgrades)).

## Running it safely

- Generate every secret as shown in [`docs/deploy-dokploy.md`](docs/deploy-dokploy.md#2-environment) or let `scripts/install.sh` do it. Outside `DEBUG`, the API refuses to start with a short or placeholder `SECRET_KEY` or an invalid `ENCRYPTION_KEY`.
- Keep `DEBUG` off in production: it turns on the API explorer at `/docs` and SQL logging.
- Serve everything over HTTPS. Session cookies are `Secure` by default (`COOKIE_SECURE`).
- Back up `ENCRYPTION_KEY` with the database: the stored AI provider and indexing keys can't be read without it.
