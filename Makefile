.PHONY: help infra infra-down infra-reset dev-api dev-web dev-worker dev-beat dev migrate migrate-create migrate-rollback test test-api test-web test-api-ai-off eval lint-api lint-web install-api install-web install clean grant-admin sync-messages

help: ## Show this help message
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

# Tools are run as `python -m <tool>` rather than via .venv/bin/<tool>: console
# scripts hard-code the venv's absolute path in their shebang and break when the
# checkout is moved or renamed, while the python symlink keeps working.
# Paths are relative to apps/api (every target cd's there first).
PY := .venv/bin/python

# ----- Infrastructure -----

infra: ## Start Docker services (Postgres, Redis, SeaweedFS, Mailpit)
	docker compose up -d
	@echo "✅ Infrastructure started. Services:"
	@echo "   Postgres : localhost:5434"
	@echo "   Redis    : localhost:6379"
	@echo "   S3 (SeaweedFS): localhost:9000"
	@echo "   Mailpit  : SMTP localhost:1025, UI http://localhost:8025"

infra-down: ## Stop Docker services
	docker compose down

infra-reset: ## Stop and remove all volumes (DESTRUCTIVE)
	docker compose down -v
	@echo "⚠️  All volumes removed."

# ----- Development -----

dev-api: ## Run FastAPI dev server (requires venv active or call directly)
	cd apps/api && $(PY) -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

dev-web: ## Run Next.js dev server on :3001 (3000 is Dokploy's)
	cd apps/web && pnpm dev -p 3001

dev-worker: ## Run Celery worker (queues: ai, notifications, events, files, indexing, imports)
	cd apps/api && $(PY) -m celery -A app.workers.celery_app worker -Q ai,notifications,events,files,indexing,imports --loglevel=info --concurrency=2

dev-beat: ## Run Celery beat (event outbox sweep and cleanup)
	cd apps/api && $(PY) -m celery -A app.workers.beat beat --schedule=/tmp/acn-celerybeat-schedule --loglevel=info

dev: ## Start all services concurrently (requires 'concurrently': pnpm add -g concurrently)
	@echo "Starting API + Web + Worker..."
	concurrently \
	  --names "API,WEB,WORKER" \
	  --prefix-colors "blue,green,yellow" \
	  "make dev-api" "make dev-web" "make dev-worker"

# ----- Database Migrations -----

migrate: ## Apply all pending Alembic migrations
	cd apps/api && $(PY) -m alembic upgrade head

migrate-create: ## Create a new Alembic migration (usage: make migrate-create MSG="add users table")
	cd apps/api && $(PY) -m alembic revision --autogenerate -m "$(MSG)"

migrate-rollback: ## Rollback last migration
	cd apps/api && $(PY) -m alembic downgrade -1

migrate-history: ## Show migration history
	cd apps/api && $(PY) -m alembic history --verbose

# ----- Users -----

grant-admin: ## Grant platform SUPER_ADMIN to a registered user (usage: make grant-admin EMAIL=you@example.org [REVOKE=1])
	@test -n "$(EMAIL)" || (echo "usage: make grant-admin EMAIL=you@example.org" >&2 && exit 1)
	cd apps/api && $(PY) -m app.cli.grant_admin "$(EMAIL)" $(if $(REVOKE),--revoke)

# ----- Testing -----

test: test-api test-web ## Run all tests

test-db: ## Create the acnetwork_test PostgreSQL database (run once, requires infra)
	@docker compose exec -T postgres psql -U acnetwork -d acnetwork -c \
	  "SELECT 'CREATE DATABASE acnetwork_test' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'acnetwork_test')\gexec" && \
	  echo "✅ Test database ready: acnetwork_test" || \
	  echo "ℹ️  Run 'make infra' first to start Postgres."

sync-messages: ## Copy the web app's English messages and the language packs into the API
	cp apps/web/messages/en.json apps/api/app/i18n/en.json
	cp language-packs/*.json apps/api/app/i18n/bundled/

test-api: ## Run backend tests with coverage (requires: make infra)
	cd apps/api && $(PY) -m pytest tests/ -v --asyncio-mode=auto --cov=app --cov-report=term-missing

test-api-ai-off: ## Run backend tests with AI turned off for the instance (requires: make infra)
	cd apps/api && FEATURE_AI_REVIEWER=false $(PY) -m pytest tests/ -q --asyncio-mode=auto

eval: ## Run the AI eval sets against the fake provider; PROVIDER=<name> for a real one (needs EVAL_MODEL, EVAL_API_KEY)
	cd apps/api && EVAL_PROVIDER=$(PROVIDER) $(PY) -m pytest evals/ -q -s -p no:cacheprovider

test-web: ## Run frontend type check, lint and tests
	cd apps/web && pnpm exec tsc --noEmit && pnpm run lint && pnpm test

# ----- Linting -----

lint-api: ## Lint backend code
	cd apps/api && $(PY) -m ruff check app/ && $(PY) -m ruff format --check app/

lint-web: ## Lint frontend code
	cd apps/web && pnpm run lint

lint: lint-api lint-web ## Lint all code

# ----- Setup -----

install-api: ## Create venv and install Python dependencies
	python3 -m venv apps/api/.venv
	apps/api/.venv/bin/python -m pip install --upgrade pip
	apps/api/.venv/bin/python -m pip install -r apps/api/requirements.txt -c apps/api/constraints.txt
	@echo "✅ Python venv ready. Activate with: source apps/api/.venv/bin/activate"

install-web: ## Install Node dependencies
	cd apps/web && pnpm install

install: install-api install-web ## Install all dependencies

# ----- Utilities -----

clean: ## Remove compiled files, caches
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .pytest_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .ruff_cache -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name .next -exec rm -rf {} + 2>/dev/null || true
	@echo "✅ Cleaned."

setup: ## First-time setup: copy .env and install everything
	@test -f .env || (cp .env.example .env && echo "📝 Created .env from .env.example — please edit it!")
	@make install
	@echo ""
	@echo "✅ Setup complete! Next steps:"
	@echo "   1. Edit .env with your SECRET_KEY and ENCRYPTION_KEY"
	@echo "   2. Run: make infra        (start Postgres, Redis, SeaweedFS)"
	@echo "   3. Run: make migrate      (create DB tables)"
	@echo "   4. Run: make dev-api      (in terminal 1)"
	@echo "   5. Run: make dev-web      (in terminal 2)"
	@echo "   6. Run: make dev-worker   (in terminal 3)"
	@echo "   7. Open: http://localhost:3001"
