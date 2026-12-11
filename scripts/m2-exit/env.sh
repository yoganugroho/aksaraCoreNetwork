# The M2 exit run's install (roadmap Checkpoint M2). Sourced by reset.sh and
# serve.sh. MODE=on|off picks the database, bucket and the instance's AI
# switch; the Postgres server and credentials come from the repo's .env.
MODE=${MODE:-on}
_ENV="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)/.env"
_db() { grep "^$1=" "$_ENV" | cut -d= -f2- | sed 's#/[^/]*$##'; }
export DATABASE_URL="$(_db DATABASE_URL)/acnetwork_m2_$MODE"
export DATABASE_URL_SYNC="$(_db DATABASE_URL_SYNC)/acnetwork_m2_$MODE"
export REDIS_URL=redis://localhost:6379/5
export STORAGE_BUCKET=m2-exit-$MODE
export PUBLIC_WEB_URL=http://localhost:3102
export CORS_ORIGINS='["http://localhost:3102"]'
export FEATURE_AI_REVIEWER=$([ "$MODE" = on ] && echo true || echo false)
export FEATURE_OJS_IMPORTER=true FEATURE_JATS_EXPORT=true FEATURE_DOI_REGISTRATION=true FEATURE_OAI_PMH=true
export OAI_ADMIN_EMAIL=oai@example.org
# Mailpit (make infra): the run reads verification and invitation links from it
export SMTP_HOST=localhost SMTP_PORT=1025 SMTP_SECURITY=none SMTP_INSECURE_ALLOWLIST='["localhost"]' MAIL_FROM=journal@example.org
