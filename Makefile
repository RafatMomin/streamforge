SHELL := /bin/bash
COMPOSE ?= docker compose
PY ?= python3
# Backend virtualenv interpreter (Linux/macOS layout; on Windows use .venv/Scripts/python).
VENV_PY ?= .venv/bin/python

.DEFAULT_GOAL := help
.PHONY: help env up down logs ps migrate venv test test-backend test-frontend lint format \
        e2e smoke sample-video abr-charts throttle-demo clean

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

env: ## Create .env from .env.example if missing
	@test -f .env || cp .env.example .env

up: env ## Build and start the whole stack (UI on :8080)
	$(COMPOSE) up --build -d
	@echo "UI: http://localhost:8080   API docs: http://localhost:8080/docs"

down: ## Stop the stack
	$(COMPOSE) down

logs: ## Tail logs
	$(COMPOSE) logs -f --tail=100

ps: ## Show service status
	$(COMPOSE) ps

migrate: ## Run database migrations
	$(COMPOSE) run --rm migrate

test: test-backend test-frontend ## Run all unit + integration tests

venv: ## Create backend/.venv and install backend + dev deps
	cd backend && $(PY) -m venv .venv && $(VENV_PY) -m pip install -q -e ".[dev]"

test-backend: ## Backend tests with coverage (needs ffmpeg for the slow tests)
	cd backend && $(VENV_PY) -m pytest --cov=app --cov-report=term-missing

test-frontend: ## Frontend tests
	cd frontend && npm test

lint: ## All linters and type checks
	cd backend && $(VENV_PY) -m ruff check app tests && $(VENV_PY) -m black --check app tests && $(VENV_PY) -m mypy app
	cd frontend && npm run lint && npm run format:check && npm run typecheck

format: ## Auto-format everything
	cd backend && $(VENV_PY) -m ruff check --fix app tests && $(VENV_PY) -m black app tests
	cd frontend && npm run format

sample-video: ## Generate samples/sample_1080p_60s.mp4 and the 180s ABR test video
	$(PY) scripts/make_sample_video.py --duration 60
	$(PY) scripts/make_sample_video.py --duration 180 --out samples/abr_1080p_180s.mp4

e2e: ## Playwright playback + ABR throttling tests (stack running, 180s sample encoded)
	$(PY) scripts/smoke_test.py samples/abr_1080p_180s.mp4 --title "ABR test pattern (180s)"
	cd tests/e2e && npm ci && npx playwright install chrome && npx playwright test
	$(MAKE) abr-charts

abr-charts: ## Render docs/images/abr-*.png from docs/results/abr-*.json
	backend/$(VENV_PY) scripts/plot_abr.py

smoke: ## Upload + encode the sample through the running stack and verify HLS/DASH outputs
	$(PY) scripts/smoke_test.py samples/sample_1080p_60s.mp4

throttle-demo: ## Step the live stack through a bandwidth profile via Toxiproxy
	$(PY) scripts/throttle_demo.py

clean: ## Remove containers, volumes and build artefacts
	$(COMPOSE) down -v
	rm -rf frontend/dist frontend/coverage backend/.pytest_cache backend/htmlcov
