# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

RAG assistant for Warsaw University of Technology (PW) admissions 2026/2027 (course project, WEiTI). It answers questions about admission schedules, documents and procedures, will compute the admission score from matura results against historical thresholds in the agentic stage (E3), and must refuse out-of-scope questions (e.g. the Faculty of Architecture) instead of hallucinating. Documents, user-facing messages, docs and the Makefile are in Polish; code, docstrings and comments in `src/` are in English.

The current package in `src/rag/` is a rewrite. The older starter (generation, eval, agent, `scripts/manual_review.py`) lived in `reference/` and has been deleted from the working tree, so README sections about `make eval` and manual review describe code that is no longer here.

## Commands

Everything goes through `uv`; the Makefile only wraps it (`make help` lists targets).

```bash
make setup                      # uv sync + create .env from .env.example
make ollama && make pull        # start Ollama, pull models named in .env
make up / make down             # Qdrant via docker compose (dashboard: localhost:6333/dashboard)
make check                      # are Ollama and Qdrant reachable
make ingest ARGS="--recreate --prune"   # = uv run rag ingest [paths] [--collection] [--recreate] [--prune]
make search Q="pytanie"         # = uv run rag search "..." [-k N] [--source file.pdf] [--show-context]
make test                       # uv run pytest (offline: no Ollama/Qdrant needed)
uv run pytest tests/test_markdown.py::test_name   # single test
make test ARGS="-k markdown"
make lint / make format         # ruff check + ruff format on src and tests
```

Ruff: line length 100, pydocstyle with Google convention (`D` rules) enforced in `src/` (not in tests). Dev deps also include `ty` (type checker; `# ty: ignore[...]` comments exist in code).

## Architecture

**Parent/chunk model** (`models.py`): each file is split into *parents* (the text given to the LLM) and smaller *chunks* (what gets embedded). A `Parent` carries a `Reference` with exactly one locator: PDF `pages`, MD heading `section` (`"A > B"`), or CSV `rows`. `Reference.ids` produces golden-set identifiers (`file#p3`, `file#A > B`, `file#w12-30`) used for evaluation; `label` is the citation shown to users. Parent and chunk ids are deterministic UUID5s from file name + ordinal, which makes ingest idempotent — so **file names must be unique** across ingested paths.

**Ingestion** (`ingestion/pipeline.py`, `ingestion/loaders/`): `discover_files` → per-extension loader from `LOADERS` (`.pdf` via MinerU, `.md` split by headings, `.csv` into row blocks with title+header) → embed → upsert. Stale points of changed files are deleted; `--prune` removes sources not among the given paths. To add a format, write a `(path, tokenizer, chunking) -> (parents, chunks)` function and register it in `LOADERS`. Token counting uses the HF tokenizer of the embedding model (`tokens.py`).

**Store** (`store.py`): Qdrant with two collections derived from `COLLECTION` (`collection_names`): chunks with named vectors `dense` (embedding) and `bm25` (sparse, `Modifier.IDF`), parents without. Collections created before hybrid search are rejected: re-ingest with `--recreate`. Payloads use LangChain layout `{"page_content", "metadata"}`; filter keys look like `metadata.source`. `QDRANT_URL` may be a server URL, `local:./.qdrant` (embedded, one process at a time) or `:memory:` (tests; rejected by `rag ingest`).

**Retrieval** (`retrieval.py`): `ParentRetriever` (LangChain `BaseRetriever`) uses Qdrant `query_points_groups` grouped by `metadata.parent_id` with a lookup into the parents collection, returning up to `k` distinct parents with `score`, `matched_chunk`, `matched_chunk_index` in metadata. `SEARCH_MODE=hybrid` (default) prefetches `PREFETCH_LIMIT` chunks from dense and BM25 search and fuses them with RRF (then `score` is the RRF score); `dense` uses embeddings only (`rag search/ask --mode`).

**BM25** (`bm25.py`): terms are Polish lemmas from Morfeusz 2 (`morfeusz_lemmatize`); documents store the BM25 tf part with length normalization (`BM25_AVG_LEN`), queries weight 1 per lemma, and Qdrant adds IDF. Ingest and retrieval must use the same lemmatizer (tests inject a word-level one).

**Config** (`config.py`): pydantic-settings from `.env` + environment (shell wins). Nested chunking settings use `CHUNKING__FIELD`; never set a bare `CHUNKING` variable (parsed as JSON). Empty `EMBED_BASE_URL`/`EMBED_API_KEY` fall back to the `LLM_*` values. Only add settings the code actually uses. Changing chunking settings or `EMBED_MODEL` requires re-ingest (`--recreate` for the embedding model).

**Tests** (`tests/conftest.py`): fully offline — a whitespace word-level tokenizer (1 word = 1 token, so limits are countable), deterministic bag-of-words embeddings, and a `settings` fixture that ignores `.env` and shell variables. Use in-memory Qdrant and inject `client`/`embeddings`/`tokenizer` into `ingest()`.

## Data and evaluation

- `data/raw/` — admission source documents (PDF/MD/CSV) ingested by default (`DATA_DIR`).
- `eval/golden*.jsonl` — golden questions (`id`, `question`, `answer`, `source_ids` in `Reference.ids` format), split by category (easy, complex, calc, ambiguous, out_of_scope). Some `source_ids` may be out of sync with `data/raw/`.
- `eval/results/` — earlier eval runs and manual grades; grading rules in `docs/ocena_reczna.md`, project spec in `docs/dokumentacja_projektowa.md`, stage E1 results in `docs/etap_E1.md`.
