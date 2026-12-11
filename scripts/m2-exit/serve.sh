#!/bin/bash
# The API on 8102 and a Celery worker on every queue, against MODE's install.
# Ctrl-C stops both. The web app is built and served separately:
#   cd apps/web && NEXT_PUBLIC_API_URL=http://localhost:8102 NEXT_PUBLIC_APP_URL=http://localhost:3102 pnpm exec next build && pnpm exec next start -p 3102
set -e
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/env.sh"
cd "$HERE/../../apps/api"
.venv/bin/python -m celery -A app.workers.celery_app worker -Q ai,notifications,events,files,indexing,imports --loglevel=warning --concurrency=2 -n m2exit@%h &
trap 'kill $!' EXIT
.venv/bin/python -m uvicorn app.main:app --port 8102
