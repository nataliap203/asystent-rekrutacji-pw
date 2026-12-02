# Cienkie wrappery na `uv run rag ...` - na Windowsie bez make wpisz komendę z prawej strony.
# Dodatkowe argumenty: make ingest ARGS="--recreate --prune"

.PHONY: help setup pull up down ingest search lint

DATA ?=
Q ?=
ARGS ?=

help: ## lista komend
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

setup: ## instaluje zależności (uv) i tworzy .env
	uv sync
	@test -f .env || (cp .env.example .env && echo "Utworzono .env z .env.example")

pull: ## pobiera modele Ollamy z .env
	./scripts/pull_models.sh

up: ## uruchamia Qdranta (Docker)
	docker compose up -d
	@echo "Dashboard Qdranta: http://localhost:6333/dashboard"

down: ## zatrzymuje Qdranta (dane zostają w wolumenie)
	docker compose down

ingest: ## indeksuje dokumenty z DATA_DIR (.env) albo DATA=ścieżka
	uv run rag ingest $(DATA) $(ARGS)

search: ## co znajduje retrieval: make search Q="..."
	@test -n "$(Q)" || (echo 'Użycie: make search Q="Twoje pytanie"' && exit 1)
	uv run rag search "$(Q)" $(ARGS)

lint: ## ruff
	uv run ruff check src
	uv run ruff format --check src
