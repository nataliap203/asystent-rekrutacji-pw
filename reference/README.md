# Wzorzec (kod startowy)

Kod startowy projektu. Służy jako przykład tego, co ma zostać zaimplementowane we własnym
systemie w `src/rag/`. Nowy kod **nie importuje** niczego z tego katalogu.

| Obszar | Gdzie szukać |
|---|---|
| ingest, chunking, normalizacja | `src/rag/ingest.py`, `chunking.py`, `normalize.py` |
| baza i retrieval (TODO: hybrid, reranking, query rewriting) | `src/rag/store.py`, `retrieve.py` |
| generacja z cytowaniami, structured output | `src/rag/generate.py`, `structured.py`, `llm.py` |
| agent z tool callingiem | `src/rag/agent.py` |
| ewaluacja i ocena ręczna | `src/rag/eval.py`, `scripts/manual_review.py` |
| CLI, smoke test, konfiguracja | `src/rag/cli.py`, `check.py`, `config.py` |
| testy powyższego | `tests/` |

Złote zbiory (`../eval/`) i dane (`../data/`) zostały w głównym katalogu.

## Uruchamianie

Wzorzec ma tę samą nazwę pakietu (`rag`), więc trzeba wskazać go przez `PYTHONPATH`.
Z głównego katalogu repozytorium:

```bash
PYTHONPATH=reference/src uv run python -m rag.cli --help
PYTHONPATH=reference/src uv run pytest reference/tests -q
```

Wzorzec czyta PDF-y przez `pypdf`, którego nie ma wśród zależności w `pyproject.toml`.
`Makefile` w tym katalogu to oryginał zachowany do wglądu.
