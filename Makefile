# Convenience commands. Run from the project root.
PY := backend/.venv/bin/python
.PHONY: help setup qdrant qdrant-stop backend frontend verify smoke test test-integration test-e2e lint migrate kb-plan kb-ingest kb-reindex kb-index-status eval eval-retrieval eval-discovery eval-assessment

help:            ## Show available commands
	@grep -E '^[a-z0-9-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*## "}{printf "  %-18s %s\n", $$1, $$2}'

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

test-e2e:        ## End-to-end analysis with real Ollama + Qdrant on a copy of the DB (~3 min)
	cd backend && .venv/bin/pytest -m integration tests/integration/test_live_end_to_end.py

eval-retrieval:  ## Retrieval quality on the golden cases (hit@k, MRR, documents, violations)
	$(PY) scripts/evaluate_retrieval.py

eval-discovery:  ## Pertinent-requirement discovery on the sample company documents (~10 s)
	$(PY) scripts/evaluate_analysis.py --discovery

eval-assessment: ## Assessment quality with the real LLM on fixed evidence (~1 min per case)
	$(PY) scripts/evaluate_analysis.py --assessment

eval:            ## All evaluations (results saved in data/evaluations/)
	$(PY) scripts/evaluate_retrieval.py
	$(PY) scripts/evaluate_analysis.py --all

lint:            ## Ruff + TypeScript typecheck
	cd backend && .venv/bin/ruff check app tests alembic ../scripts
	cd frontend && npm run typecheck
