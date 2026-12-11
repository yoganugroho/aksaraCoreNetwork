#!/usr/bin/env bash
# Install or upgrade a self-hosted Aksara Core Network (docs/self-hosting.md).
#
#   scripts/install.sh
#
# First run: asks for the three hostnames and the admin's email, writes .env
# with generated secrets, builds and starts everything, applies the database
# migrations and creates the admin account.
# Later runs (after `git pull`): rebuild, migrate, restart. .env is kept.
#
# Unattended: set DOMAIN, API_DOMAIN, STORAGE_DOMAIN, ADMIN_EMAIL and
# ADMIN_PASSWORD in the environment and nothing is asked.
set -euo pipefail
cd "$(dirname "$0")/.."

fail() { echo "install: $*" >&2; exit 1; }

if docker compose version >/dev/null 2>&1; then
  compose() { docker compose "$@"; }
elif command -v docker-compose >/dev/null 2>&1; then
  echo "install: using the old docker-compose v1. It can fail when it replaces a container" >&2
  echo "         (KeyError: 'ContainerConfig'); install the Compose plugin if you can." >&2
  compose() { docker-compose "$@"; }
else
  fail "Docker with the Compose plugin is required: https://docs.docker.com/engine/install/"
fi

# The files that make up a self-hosted install. .env carries the same line,
# so plain `docker compose ...` commands work in this folder afterwards.
COMPOSE_FILES=docker-compose.prod.yml:docker-compose.selfhost.yml
export COMPOSE_FILE="${COMPOSE_FILE:-$COMPOSE_FILES}"

ask() { # ask VAR "question": keeps VAR if it is already set
  local var=$1 answer
  if [ -z "${!var:-}" ]; then
    read -r -p "$2: " answer
    [ -n "$answer" ] || fail "$var is required"
    printf -v "$var" '%s' "$answer"
  fi
}

first_install=false
if [ ! -f .env ]; then
  first_install=true
  command -v openssl >/dev/null 2>&1 || fail "openssl is required to generate the secrets"
  echo "Three hostnames must already point at this server (see docs/self-hosting.md)."
  ask DOMAIN "Web address, e.g. journals.example.org"
  ask API_DOMAIN "API address, e.g. journals-api.example.org"
  ask STORAGE_DOMAIN "File storage address, e.g. journals-files.example.org"
  ask ADMIN_EMAIL "Email of the first admin"

  db_password=$(openssl rand -hex 24)
  redis_password=$(openssl rand -hex 24)
  (
    umask 077
    cat > .env <<EOF
# Written by scripts/install.sh on $(date -u +%Y-%m-%d). Keep a copy somewhere
# safe: without ENCRYPTION_KEY the stored AI provider keys can't be read.
COMPOSE_FILE=$COMPOSE_FILES

# ----- Hostnames (all three point at this server) -----
DOMAIN=$DOMAIN
API_DOMAIN=$API_DOMAIN
STORAGE_DOMAIN=$STORAGE_DOMAIN

# ----- Database -----
POSTGRES_USER=aksara
POSTGRES_PASSWORD=$db_password
POSTGRES_DB=aksara
DATABASE_URL=postgresql+asyncpg://aksara:$db_password@postgres:5432/aksara
DATABASE_URL_SYNC=postgresql://aksara:$db_password@postgres:5432/aksara

# ----- Redis -----
REDIS_PASSWORD=$redis_password
REDIS_URL=redis://:$redis_password@redis:6379/0

# ----- File storage (bundled SeaweedFS, reached through Caddy) -----
STORAGE_ENDPOINT=https://$STORAGE_DOMAIN
STORAGE_ACCESS_KEY=$(openssl rand -hex 16)
STORAGE_SECRET_KEY=$(openssl rand -hex 32)
STORAGE_BUCKET=manuscripts

# ----- Secrets -----
SECRET_KEY=$(openssl rand -hex 32)
ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')

# ----- Email (SMTP). Empty SMTP_HOST = no email, so no password reset. -----
SMTP_HOST=
SMTP_PORT=587
SMTP_USERNAME=
SMTP_PASSWORD=
SMTP_SECURITY=starttls
MAIL_FROM=
MAIL_FROM_NAME=Aksara Core Network

# ----- Local models (Ollama) -----
FEATURE_LOCAL_LLM=false
AI_BASE_URL_ALLOWLIST=[]
EOF
  )
  echo "Wrote .env with generated secrets."
fi

echo "Building images (the first build takes several minutes)..."
compose build

echo "Starting the database..."
compose up -d postgres redis seaweedfs
ready=false
for _ in $(seq 1 60); do
  if compose exec -T postgres pg_isready -q; then ready=true; break; fi
  sleep 2
done
$ready || fail "Postgres did not become ready; see: docker compose logs postgres"

echo "Applying database migrations..."
compose run --rm api python -m alembic upgrade head

echo "Starting everything..."
compose up -d

# Also runs on a later run when ADMIN_EMAIL is given, e.g. after a first run
# that stopped before this step. An existing account keeps its password.
if $first_install || [ -n "${ADMIN_EMAIL:-}" ]; then
  echo "Creating the admin account for $ADMIN_EMAIL..."
  if [ -n "${ADMIN_PASSWORD:-}" ]; then
    compose run --rm -T -e ADMIN_PASSWORD api python -m app.cli.create_admin "$ADMIN_EMAIL"
  else
    compose run --rm api python -m app.cli.create_admin "$ADMIN_EMAIL"
  fi
fi

domain=$(grep -m1 '^DOMAIN=' .env | cut -d= -f2-)
echo
echo "Done. Open https://$domain (the first HTTPS certificate can take a minute)."
