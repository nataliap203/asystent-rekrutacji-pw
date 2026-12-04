# Cienkie wrappery na `uv run ...` - na Windowsie bez make wpisz komendę z prawej strony.
# Dodatkowe argumenty: make ingest ARGS="--recreate --prune", make test ARGS="-k markdown"
#
# Pierwsze uruchomienie:  make setup ollama pull up ingest
# Na co dzień:            make ollama up, potem make search Q="..."

.PHONY: help setup ollama pull up down check ingest search ask eval test lint format

DATA ?=
Q ?=
ARGS ?=

help: ## lista komend
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-10s %s\n", $$1, $$2}'

# ---------------------------------------------------------------- środowisko

setup: ## instaluje zależności (uv) i tworzy .env
	uv sync
	@test -f .env || (cp .env.example .env && echo "Utworzono .env z .env.example")

ollama: ## uruchamia Ollamę w tle, jeśli nie działa
	./scripts/start_ollama.sh

pull: ## pobiera modele Ollamy z .env
	./scripts/pull_models.sh

up: ## uruchamia Qdranta (Docker)
	docker compose up -d
	@echo "Dashboard Qdranta: http://localhost:6333/dashboard"

down: ## zatrzymuje Qdranta (dane zostają w wolumenie)
	docker compose down

check: ## sprawdza, czy Ollama i Qdrant odpowiadają
	@curl -sf http://localhost:11434/api/version > /dev/null \
		&& echo "✅ Ollama" || echo "❌ Ollama (make ollama)"
	@curl -sf http://localhost:6333/readyz > /dev/null \
		&& echo "✅ Qdrant" || echo "❌ Qdrant (make up)"

# ---------------------------------------------------------------- RAG

ingest: ## indeksuje dokumenty z DATA_DIR (.env) albo DATA=ścieżka
	uv run rag ingest $(DATA) $(ARGS)

search: ## co znajduje retrieval: make search Q="..."
	@test -n "$(Q)" || (echo 'Użycie: make search Q="Twoje pytanie"' && exit 1)
	uv run rag search "$(Q)" $(ARGS)

ask: ## odpowiedź z cytatami (retrieval + LLM): make ask Q="..."
	@test -n "$(Q)" || (echo 'Użycie: make ask Q="Twoje pytanie"' && exit 1)
	uv run rag ask "$(Q)" $(ARGS)

eval: ## metryki na golden secie (ARGS=--generate ocenia też odpowiedzi)
	uv run rag eval $(ARGS)

# ---------------------------------------------------------------- jakość kodu

test: ## testy (offline, bez Ollamy i Qdranta)
	uv run pytest $(ARGS)

lint: ## ruff: błędy i formatowanie (bez zmian w plikach)
	uv run ruff check src tests
	uv run ruff format --check src tests

format: ## ruff: poprawia formatowanie i to, co da się naprawić automatycznie
	uv run ruff check --fix src tests
	uv run ruff format src tests
