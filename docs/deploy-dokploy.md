# Deploy on Dokploy

This guide deploys Aksara Core Network from GitHub onto a server that already runs [Dokploy](https://dokploy.com). Dokploy clones the repository, builds the images and starts everything from one compose file, [`docker-compose.prod.yml`](../docker-compose.prod.yml).

No Dokploy? Use the [self-hosting guide](self-hosting.md) instead: one script installs everything with its own HTTPS proxy.

## What gets deployed

| Service | What it does |
|---|---|
| `postgres`, `redis`, `seaweedfs` | Database, queues, file storage (S3-compatible). Not published on any host port. |
| `seaweedfs_init` | Creates the private `manuscripts` bucket, then exits. |
| `migrate` | Applies the database migrations and installs or updates the bundled language packs on every deploy, then exits. `api`, `worker` and `beat` start only after it succeeds. |
| `api` (`aksara_api`) | FastAPI on port 8000. |
| `worker`, `beat` | Celery: AI reviews, email, events; `beat` schedules retries and cleanup. |
| `web` (`aksara_web`) | Next.js on port 3000. |

## Before you start

- Dokploy running, with at least 2 vCPU, 4 GB RAM and 20 GB free disk (building the images needs more than running them).
- **Three hostnames** under the same parent domain, all reaching this server:

  | For | Example | Variable |
  |---|---|---|
  | Web app | `journals.example.org` | `DOMAIN` |
  | API | `journals-api.example.org` | `API_DOMAIN` |
  | File storage (PDF links) | `journals-files.example.org` | `STORAGE_DOMAIN` |

  Same parent domain, because the API sets the sign-in cookie and the browser only sends it to the web app when both are on one site. Keep each one level below the zone (`journals-api.example.org`, not `api.journals.example.org`): Cloudflare's free certificate doesn't cover deeper names.
- An API key for an AI provider (OpenAI, Anthropic, Google, OpenRouter) or a local model. Users add their own keys in the app.

## 1. Create the compose service

In Dokploy: **Projects → (your project) → Create Service → Compose**.

| Field | Value |
|---|---|
| Compose Type | `Docker Compose` |
| Provider | **GitHub** (your fork) or **Git** with `https://github.com/yoganugroho/aksaraCoreNetwork.git` |
| Branch | `main` |
| **Compose Path** | **`./docker-compose.prod.yml`** |

The compose path matters. Dokploy runs a single file (`docker compose -f <Compose Path> ...`). With the default `./docker-compose.yml` only Postgres, Redis and SeaweedFS start, the deploy still reports success, and there is no API or web app.

## 2. Environment

Generate the secrets on any machine with `openssl`:

```bash
echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
echo "REDIS_PASSWORD=$(openssl rand -hex 24)"
echo "STORAGE_ACCESS_KEY=$(openssl rand -hex 16)"
echo "STORAGE_SECRET_KEY=$(openssl rand -hex 32)"
echo "SECRET_KEY=$(openssl rand -hex 32)"
echo "ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')"
```

Paste this into the service's **Environment** tab, with your hostnames and the generated values. The last four lines reference the others, so leave them as written and keep them at the end: a `${VAR}` only resolves if `VAR` is defined on an earlier line.

```bash
# Hostnames
DOMAIN=journals.example.org
API_DOMAIN=journals-api.example.org
STORAGE_DOMAIN=journals-files.example.org

# Generated secrets (see above)
POSTGRES_PASSWORD=
REDIS_PASSWORD=
STORAGE_ACCESS_KEY=
STORAGE_SECRET_KEY=
SECRET_KEY=
ENCRYPTION_KEY=

# Fixed values
POSTGRES_USER=aksara
POSTGRES_DB=aksara
STORAGE_BUCKET=manuscripts

# Built from the values above: leave as is
DATABASE_URL=postgresql+asyncpg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}
DATABASE_URL_SYNC=postgresql://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${POSTGRES_DB}
REDIS_URL=redis://:${REDIS_PASSWORD}@redis:6379/0
STORAGE_ENDPOINT=https://${STORAGE_DOMAIN}
STORAGE_INTERNAL_ENDPOINT=http://aksara-storage:8333
```

Notes:

- The database is reached as `postgres:5432` inside Docker. `5434` is only the development port on your own machine.
- `STORAGE_ENDPOINT` must be the public `https://` address: the API signs PDF links with it, and the browser opens them.
- `STORAGE_INTERNAL_ENDPOINT` is where the API and worker themselves read and write files: the SeaweedFS container, without a trip through the internet. Leave it out if you use an external S3 store. Without it they use `STORAGE_ENDPOINT`, and the server must then be able to resolve and reach its own files hostname.
- The web app renders pages by calling the API container directly (`API_INTERNAL_URL`, set in the compose file).
- Don't set `NEXT_PUBLIC_*` variables. The compose file builds them from `DOMAIN`, `API_DOMAIN` and `STORAGE_ENDPOINT`.
- Email can also be set in the app after the deploy: **Dashboard → Settings → Email delivery**. What is saved there replaces the `SMTP_*` and `MAIL_FROM*` variables.
- Optional settings (email, ORCID, local models, DOI registration, JATS export, OJS import, the reviewer pool) are listed in [`.env.example`](../.env.example) and explained in the [self-hosting guide](self-hosting.md). Add them here the same way and redeploy. Crossref deposits go to its test system until you set `CROSSREF_BASE_URL=https://doi.crossref.org`.

**Save a copy of these values somewhere safe.** Without `ENCRYPTION_KEY` the AI provider keys stored in the database can't be read.

## 3. Routing

Pick one.

### Option A: Dokploy Domains (Traefik, Let's Encrypt)

Point the three hostnames' DNS `A` records at the server. Then in the service's **Domains** tab add:

| Host | Service Name | Container Port | HTTPS | Certificate |
|---|---|---|---|---|
| `DOMAIN` | `web` | `3000` | on | Let's Encrypt |
| `API_DOMAIN` | `api` | `8000` | on | Let's Encrypt |
| `STORAGE_DOMAIN` | `seaweedfs` | `8333` | on | Let's Encrypt |

### Option B: Cloudflare tunnel

Run `cloudflared` as a Dokploy service on `dokploy-network`, then add three **Public hostnames** to the tunnel in Cloudflare Zero Trust:

| Hostname | Service |
|---|---|
| `DOMAIN` | `http://aksara_web:3000` |
| `API_DOMAIN` | `http://aksara_api:8000` |
| `STORAGE_DOMAIN` | `http://<app name>-seaweedfs-1:8333` |

`<app name>` is the service's App Name in Dokploy (for example `aksaracorenetwork-app-zfu6gs`). Don't add Domains in Dokploy for these hostnames: Cloudflare ends TLS, and the tunnel talks plain HTTP to the containers.

## A second copy on the same server

One server can run more than one stack. Give each further one its own name in its Environment tab, before its first deploy:

```bash
STACK_NAME=aksara2
```

Its containers are then `aksara2_web` and `aksara2_api` and its internal network `aksara2_default`. Use those names in the tunnel routes and in the `docker exec` commands of this guide. It also needs its own three hostnames and newly generated secrets. The first stack needs no `STACK_NAME`.

## 4. Deploy

Press **Deploy**. The first build takes several minutes. When it's done, the **Logs** or `docker ps` show:

- `migrate` exited with code 0 (it prints `Demo seeded.` on a demo instance, or that there is nothing to seed), `seaweedfs_init` exited with code 0;
- `aksara_api` healthy, `aksara_web`, `worker`, `beat`, `postgres`, `redis`, `seaweedfs` running.

Check the API from the server:

```bash
docker exec aksara_api curl -fsS http://localhost:8000/health
```

Then open `https://<DOMAIN>`.

## 5. First admin

Create the admin account on the server (it asks for a password):

```bash
docker exec -it aksara_api python -m app.cli.create_admin you@example.org
```

To make an existing user an admin: `docker exec aksara_api python -m app.cli.grant_admin someone@example.org` (add `--revoke` to remove it).

Then sign in, add an AI provider key under **AI Providers**, and upload a manuscript under **My Manuscripts**.

## Running a public demo

A demo instance lets anyone try the platform without an account: `/` becomes a role picker (site admin, journal manager, author and reviewer), and the dashboard gets a banner to switch roles. It is for a public showcase only. **Never turn it on for a real journal:** one click makes any visitor a site admin.

Add these to the Environment tab and redeploy:

```bash
FEATURE_DEMO_MODE=true
# Wipe and reseed every night at 03:00 UTC (the beat service runs it)
DEMO_AUTO_RESET=true
```

- Leave `SMTP_HOST` empty, and keep `FEATURE_DOI_REGISTRATION` and `FEATURE_ORCID_AUTH` off, with Crossref on its test system. The API refuses to start if demo mode is combined with any of them.
- The reviewer pool may stay on (`FEATURE_REVIEWER_POOL=true`). Give the sample journal's connection to the reviewer network in `DEMO_ARN_BASE_URL`, `DEMO_ARN_KEY` (`arnk_…`) and `DEMO_ARN_WEBHOOK_SECRET` (`whsec_…`), taken from the journal's account on the reviewer network. `migrate` writes them on every deploy and after each nightly reset. Visitors can use the pool but can't change ARN's address or connect or disconnect a journal. Without these three variables the pool shows as not connected.
- Don't add a platform AI key. Visitors can't save keys either, because they all share the demo accounts; the sample manuscript carries a pre-made AI submission check instead.
- `migrate` seeds the sample journal and the demo accounts on every deploy. It adds only what's missing, so redeploying is safe. With demo mode off it does nothing.
- To reset by hand: `docker exec aksara_api python -m app.cli.seed_demo --reset`. This empties **every** table and the storage bucket, then seeds again. It refuses unless demo mode is on.

The full design, including what is guarded and why, is in [docs/design/demo-mode.md](design/demo-mode.md) (§7.2 has the environment used for `core.aksara.science`).

## Upgrades

Back up first (see [Backups](self-hosting.md#backups); in Dokploy use `docker exec <app name>-postgres-1 ...`). Then press **Deploy** again, or turn on auto-deploy for the branch. Each deploy rebuilds the images and `migrate` applies new migrations before the API starts. Read the upgrade notes in the [changelog](../CHANGELOG.md) first.

If you change `DOMAIN`, `API_DOMAIN` or `STORAGE_DOMAIN`, redeploy: the web image has these addresses built in.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Deploy "succeeds" but only `postgres`, `redis` and `seaweedfs` run | Compose Path is `./docker-compose.yml`. Set it to `./docker-compose.prod.yml`. |
| Deploy fails with `DATABASE_URL_SYNC must be set`, `DOMAIN must be set`, `API_DOMAIN must be set` or similar | That variable is missing from the Environment tab. |
| Warning `The "STORAGE_DOMAIN" variable is not set` although it is | A line that uses `${STORAGE_DOMAIN}` comes before the line that defines it. Move the hostnames to the top of the Environment tab. |
| `could not find a network matching network mode <app name>_default` | Containers left over from a deploy with the old Compose Path (`./docker-compose.yml`). Remove the stopped one-shot jobs (`docker rm <app name>-seaweedfs_init-1 <app name>-migrate-1`) and deploy again. Data lives in volumes and is kept. |
| `migrate` fails with `password authentication failed for user ...` | The Postgres volume was created with a different password (Postgres reads `POSTGRES_PASSWORD` only when the volume is first created). This happens after an early deploy with the Compose Path `./docker-compose.yml`, which uses the dev password. Set the stored password to the env one: `docker exec -i <app name>-postgres-1 psql -U <POSTGRES_USER> -d <POSTGRES_DB> -c "ALTER USER <POSTGRES_USER> WITH PASSWORD '<POSTGRES_PASSWORD>';"`, then deploy again. |
| The site returns `404 page not found` (plain text) | That is Traefik's 404: Cloudflare sends the hostname to the server's IP instead of into the tunnel. In Cloudflare DNS the three hostnames must be `CNAME` records to `<tunnel id>.cfargotunnel.com` (proxied), not `A` records. Delete any `A` record and re-save the tunnel's public hostname, which creates the CNAME. |
| Deploy fails with `network dokploy-network ... not found` | Dokploy isn't installed on this host. Use the [self-hosting guide](self-hosting.md). |
| `migrate` exits with an error and nothing else starts | Read its logs (`docker logs <app name>-migrate-1`). Usually `DATABASE_URL_SYNC` is wrong: host must be `postgres`, port `5432`, and user/password/database must match `POSTGRES_*`. |
| `Conflict. The container name "/aksara_api" is already in use` | Another Aksara deploy on this host uses the same names. Set a different `STACK_NAME` for this one ([A second copy on the same server](#a-second-copy-on-the-same-server)). |
| Sign-in works but sends you back to the sign-in page | Web and API hostnames aren't under the same parent domain, or the site was opened over `http`. |
| CORS errors in the browser console | `DOMAIN` doesn't match the address in the browser. Fix it and redeploy. |
| The PDF preview is blank, or uploads fail | `STORAGE_ENDPOINT` isn't `https://<STORAGE_DOMAIN>`, the files hostname isn't routed to `seaweedfs:8333`, or `STORAGE_INTERNAL_ENDPOINT` isn't `http://aksara-storage:8333` (leave it empty for an external S3 store). |
| Pages show "Application error" / 500, web logs say `getaddrinfo ENOTFOUND` or `fetch failed` | The web container can't reach the API container. Check that `aksara_api` is running and answers (`docker exec aksara_web wget -qO- http://aksara_api:8000/health`). |
| A review stays queued | `docker logs <app name>-worker-1`. The worker must be running. |
