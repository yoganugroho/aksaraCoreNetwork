# Self-hosting Aksara Core Network

This guide takes a fresh Linux server from nothing to a working AI review: install, first admin, an AI provider key, email, backups and upgrades.

It uses the bundled setup: Docker Compose with Postgres, Redis, SeaweedFS (file storage), the API, a background worker, a scheduler (`beat`, which retries background jobs that were missed), the web app, and a Caddy reverse proxy that gets HTTPS certificates by itself. If you deploy with Dokploy instead, see [Deploy on Dokploy](deploy-dokploy.md).

## Requirements

- A Linux server with a public IP address and ports **80** and **443** open. The trial install for this guide used about 0.5 GB of RAM when idle and 3 GB of disk for images; building the images needs more than running them, so 2 vCPU, 4 GB RAM and 20 GB of disk is a reasonable start. AI reviews run at the AI provider, not on this server (unless you use a local model).
- [Docker Engine](https://docs.docker.com/engine/install/) with the Compose plugin (`docker compose version` prints 2.x), plus `git` and `openssl`.
- **Three hostnames pointing at the server** (DNS `A` records), all under the same domain:

  | For | Example | `.env` name |
  |---|---|---|
  | The web app | `journals.example.org` | `DOMAIN` |
  | The API | `journals-api.example.org` | `API_DOMAIN` |
  | File storage (PDF links) | `journals-files.example.org` | `STORAGE_DOMAIN` |

  They must share a parent domain (here `example.org`): the sign-in cookie is set by the API and the browser only sends it from the web app when both are on the same site.

  **Choose the web hostname before you publish, and don't change it afterwards.** It becomes part of every article's OAI-PMH identifier (`oai:journals.example.org:article/…`), which harvesters keep. The OAI-PMH endpoint is `https://<API_DOMAIN>/oai` (on by default; `FEATURE_OAI_PMH=false` turns it off).
- An API key from an AI provider (OpenAI, Anthropic, Google or OpenRouter), or a local model. Each user adds their own key in the app.
- Optional but recommended: an SMTP account for outgoing email. Without it there are no password reset emails.

## Install

```bash
git clone https://github.com/yoganugroho/aksaraCoreNetwork.git
cd aksaraCoreNetwork
scripts/install.sh
```

The script asks for the three hostnames and the admin's email and password. Then it:

1. writes `.env` with generated secrets (database, Redis and storage passwords, `SECRET_KEY`, `ENCRYPTION_KEY`);
2. builds the images (several minutes the first time);
3. starts the database, applies the migrations and installs the Bahasa Indonesia language pack (English stays the default);
4. starts everything;
5. creates the admin account.

When it finishes, open `https://<your web hostname>`. The first certificate can take a minute.

**Copy `.env` somewhere safe now.** It holds `ENCRYPTION_KEY`, and without that key the AI provider keys stored in the database can't be read.

`.env` contains a `COMPOSE_FILE` line, so every `docker compose ...` command in this guide works as written when you run it in the repository folder.

## First sign-in and first review

1. Sign in with the admin email and password.
2. Go to **AI Providers**, choose a provider, paste your API key and pick a model. Keys are encrypted with `ENCRYPTION_KEY` before they're stored.
3. Go to **My Manuscripts**, upload a PDF (up to 50 MB) and start the review. Progress shows live.

Other people register on the sign-in page and add their own provider key. To make another user an admin:

```bash
docker compose exec api python -m app.cli.grant_admin someone@example.org
```

Add `--revoke` to take the role away.

## Email

Email is off until a mail server is set. A site admin can do that in the app, under **Dashboard → Settings → Email delivery**: it works at once, without a restart, and the password is stored encrypted with `ENCRYPTION_KEY`. Settings saved there replace all the values below until they are removed again.

Or set it in `.env`:

```bash
SMTP_HOST=smtp.example.org
SMTP_PORT=587
SMTP_USERNAME=aksara@example.org
SMTP_PASSWORD=your-smtp-password
SMTP_SECURITY=starttls        # port 465 uses: ssl
MAIL_FROM=noreply@example.org
MAIL_FROM_NAME=Example Press   # sender name, also used in email subjects and text
```

Apply it and send a test:

```bash
docker compose up -d
docker compose exec api python -m app.cli.send_test_email you@example.org
```

Admins can also use **Settings → Send test email**. Links in emails start with `https://<DOMAIN>`; the compose file sets `PUBLIC_WEB_URL` from `DOMAIN`, so there is nothing to configure.

## Local models (Ollama)

To run reviews on your own hardware, run [Ollama](https://ollama.com) where the API and worker containers can reach it. The simplest way is a container on the same Docker network:

```bash
docker run -d --name ollama --restart always --network aksara_default \
  -v ollama:/root/.ollama ollama/ollama
docker exec ollama ollama pull llama3.2
```

Then allow it in `.env` and apply:

```bash
FEATURE_LOCAL_LLM=true
AI_BASE_URL_ALLOWLIST=["ollama:11434"]
```

```bash
docker compose up -d
```

In **AI Providers**, choose **Ollama (Local)** and set the base URL to `http://ollama:11434`. The allowlist is needed because the API refuses provider URLs that aren't public `https` addresses unless the host is listed.

A review sends whole manuscript sections to the model, so use a model and hardware that can handle long inputs. Small models on a CPU are slow and give weak reviews.

## ORCID linking

Signed-in researchers can link their ORCID iD to their account from Settings. ORCID is not a way to sign in; everyone signs in with email and password. It is off by default. To turn it on:

1. Register a public API client in ORCID's **Developer tools** ([orcid.org/developer-tools](https://orcid.org/developer-tools)). Set its redirect URI to `https://<API_DOMAIN>/auth/orcid/callback`, exactly. ORCID only accepts `https` redirect URIs in production.
2. Add the client to `.env` and apply:

```bash
FEATURE_ORCID_AUTH=true
ORCID_CLIENT_ID=APP-XXXXXXXXXXXXXXXX
ORCID_CLIENT_SECRET=CHANGE_ME
```

```bash
docker compose up -d
```

The compose file sets the redirect URI from `API_DOMAIN` and uses production ORCID (`https://orcid.org`). To try it against ORCID's sandbox first, register a client at [sandbox.orcid.org/developer-tools](https://sandbox.orcid.org/developer-tools) and set `ORCID_BASE_URL=https://sandbox.orcid.org`. The client secret stays on the server: it is only sent to ORCID when a link completes, and never to the browser.

## Journal domains

Every journal has a public homepage at `https://<DOMAIN>/j/<short name>`. A journal can also have its own address, such as `journal.university.edu`:

1. At the domain's DNS provider, point it at this server: a `CNAME` to `<DOMAIN>`, or an `A` record to the server's IP.
2. The journal manager enters the domain under **Journal → Public site → Web address** and saves it.
3. On the first visit Caddy asks the API whether a journal uses that domain (`/public/domains/allowed`) and, if so, gets a certificate. Nothing is issued for domains no journal has saved.

Visitors on the journal's domain see its homepage. Sign-in, submissions and the dashboard stay on `<DOMAIN>`, so the journal's domain doesn't need any cookies or CORS settings.

The app doesn't check who owns a domain. Whoever controls its DNS decides whether it reaches this server, so a manager can only use a domain someone has pointed here.

Behind **Dokploy or another proxy** (no bundled Caddy), add a router for each journal domain to the web container and its certificate yourself; the app needs no other change. The web image must be built with `NEXT_PUBLIC_APP_URL` set to `https://<DOMAIN>` (the prod compose file does this), or it can't tell the platform's own address from a journal's.

## Publisher portal

`https://<DOMAIN>/journals` lists every journal on the install, by name. A journal that is closed for submissions is still listed and is marked as not accepting submissions. Each entry links to the journal's own domain if it has one, otherwise to `/j/<short name>`.

A super admin sets up the portal under **Settings → Publisher portal**:

- **Name, about, contact email, website:** shown at the top of the portal and in its footer.
- **Logo:** PNG, JPEG or WebP, up to 1 MB. Recommended: 800 × 200 px (4:1) with a transparent background. It is resized to at most 800 px and stored as WebP, like journal logos.
- **Cover photo:** shown behind the publisher's name, with a dark overlay so the text stays readable. PNG, JPEG or WebP, up to 5 MB. Recommended: 2400 × 800 px (3:1) with the subject in the centre, because the edges are cropped to fit the screen. Without one the name is on a plain band.
- **Accent colour:** used for links and buttons. It must be dark enough to read on a light page (4.5:1), the same rule as for journal sites.
- **Home page:** what visitors see at `https://<DOMAIN>/`, either the Aksara Core Network page (the default) or the portal.

A change can take up to a minute to appear on the public pages, which cache the publisher's details for 60 seconds. On a demo instance (`FEATURE_DEMO_MODE=true`) `/` always shows the demo launchpad, whatever the home page setting.

The portal and every journal site end with a "Powered by" Aksara Core Network logo.

## Backups

Three things hold your data: the Postgres database, the file storage volume, and `.env`.

```bash
mkdir -p backups

# Database
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' \
  | gzip > backups/db-$(date +%F).sql.gz

# Uploaded files (stops storage for a moment so the copy is consistent)
docker compose stop seaweedfs
docker compose run --rm --no-deps -v "$PWD/backups:/backup" --entrypoint tar \
  seaweedfs czf /backup/files-$(date +%F).tgz -C /data .
docker compose start seaweedfs

# Settings and keys
cp .env backups/env-$(date +%F)
```

Copy the `backups/` folder off the server. Redis holds only queues and sessions-in-progress and needs no backup.

### Restore

On a server with the repository cloned and your saved `.env` in place:

```bash
docker compose up -d postgres seaweedfs
gunzip -c backups/db-YYYY-MM-DD.sql.gz \
  | docker compose exec -T postgres sh -c 'psql -q -U "$POSTGRES_USER" "$POSTGRES_DB"'

docker compose stop seaweedfs
docker compose run --rm --no-deps -v "$PWD/backups:/backup" --entrypoint tar \
  seaweedfs xzf /backup/files-YYYY-MM-DD.tgz -C /data

scripts/install.sh
```

Restore the database into an empty one (a new server, or after `docker compose down -v`, which **deletes all data**).

## Upgrades

Back up first, then:

```bash
git pull
scripts/install.sh
```

With an existing `.env` the script asks nothing: it rebuilds the images, applies new migrations, updates the installed language packs that come with the app, and restarts the services. Check the [changelog](../CHANGELOG.md) for any new `.env` settings or other upgrade notes.

## Troubleshooting

| Symptom | Check |
|---|---|
| The browser shows a certificate error | `docker compose logs caddy`. The hostname must resolve to this server and ports 80 and 443 must be reachable from the internet. |
| Sign-in succeeds but you're sent back to the sign-in page | The web and API hostnames aren't under the same parent domain, or the site was opened over `http`. |
| The PDF preview is blank | `STORAGE_DOMAIN` doesn't resolve to this server. `STORAGE_ENDPOINT` in `.env` must be `https://<STORAGE_DOMAIN>`; after changing it, run `scripts/install.sh` again, because the web image has the address built in. |
| The install stopped before the admin was created | Fix the cause, then run `ADMIN_EMAIL=you@example.org scripts/install.sh`. |
| A review stays queued | `docker compose logs worker`. The worker must be running and listening on the `ai` queue. |
| A test email stays pending or fails | `docker compose logs worker`, and the SMTP settings. **Settings → Send test email** shows the server's error. |
| Journal activity doesn't trigger follow-up work, or only after a restart | `docker compose logs worker beat`. The worker must listen on the `events` queue, and exactly one `beat` must be running: it re-sends jobs missed while the worker was down. |
| You changed `DOMAIN` or `API_DOMAIN` | Run `scripts/install.sh` again; the web image has the API address built in. |

Service status and logs:

```bash
docker compose ps
docker compose logs -f api worker beat
```

## Other setups

- **Dokploy** (with Dokploy Domains or a Cloudflare tunnel). Set the Compose Path to `./docker-compose.prod.yml`, without `docker-compose.selfhost.yml`. Step by step: [Deploy on Dokploy](deploy-dokploy.md).
- **External S3 storage** (AWS S3, Cloudflare R2, …). Set `STORAGE_ENDPOINT`, `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY` and `STORAGE_BUCKET` to your bucket; see the comments in [`.env.example`](../.env.example). Leave `STORAGE_INTERNAL_ENDPOINT` empty: it is only for the bundled storage. The bundled SeaweedFS then sits unused, and `STORAGE_DOMAIN` still has to be set to a name that resolves to the server.
- **Development on your own machine.** See the Quick Start in the [README](../README.md).
