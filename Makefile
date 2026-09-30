# Convenience commands. Run from the project root.
PY := backend/.venv/bin/python
.PHONY: help setup qdrant qdrant-stop backend frontend verify smoke test test-integration lint migrate kb-plan kb-ingest kb-reindex kb-index-status

help:            ## Show available commands
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*## "}{printf "  %-18s %s\n", $$1, $$2}'

setup:           ## Create venv, install backend + frontend deps, create .env
	test -f .env || cp .env.example .env
	test -d backend/.venv || python3 -m venv backend/.venv
	backend/.venv/bin/pip install -r backend/requirements-dev.txt
	cd frontend && npm install
	cd backend && .venv/bin/alembic upgrade head

qdrant:          ## Start Qdrant (Docker, persistent storage in ./qdrant_storage)
	docker compose up -d qdrant

qdrant-stop:     ## Stop Qdrant
	docker compose stop qdrant

backend:         ## Run FastAPI on http://127.0.0.1:8000 (auto-reload)
	cd backend && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

frontend:        ## Run the Vite dev server on http://127.0.0.1:5173
	cd frontend && npm run dev

verify:          ## Check Python, Ollama, models, Qdrant, folders, disk
	python3 scripts/verify_environment.py

smoke:           ## verify + a real embedding and LLM request
	python3 scripts/verify_environment.py --smoke

migrate:         ## Apply database migrations
	cd backend && .venv/bin/alembic upgrade head

kb-plan:         ## Show what the Knowledge Base manifest would import (no changes)
	$(PY) scripts/ingest_kb.py --dry-run

kb-ingest:       ## Import/update Knowledge Base sources from knowledge_base_manifest.toml (parse + index)
	$(PY) scripts/ingest_kb.py

kb-reindex:      ## Rebuild the vector index (re-parse versions made by an older parser first)
	$(PY) scripts/rebuild_index.py --reparse-outdated

kb-index-status: ## Show the active vector index (model, dimension, vectors, staleness)
	$(PY) scripts/rebuild_index.py --status

test:            ## Unit tests (no external services needed)
	cd backend && .venv/bin/pytest

test-integration: ## Integration tests against real Ollama + Qdrant
	cd backend && .venv/bin/pytest -m integration

lint:            ## Ruff + TypeScript typecheck
	cd backend && .venv/bin/ruff check app tests alembic ../scripts
	cd frontend && npm run typecheck
