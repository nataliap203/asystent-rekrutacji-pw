# Asystent rekrutacji Politechniki Warszawskiej 2026/2027

**Autorzy:** Daniel Machniak, Natalia Pieczko

Asystent RAG dla kandydatów na Politechnikę Warszawską (projekt na przedmiot IDM, WEiTI). Odpowiada na pytania o terminy, dokumenty i procedury rekrutacji, cytując źródła (`[1]`, `[2]`, ...). W trybie agentowym liczy punkty kwalifikacyjne (PK) z wyników matury i porównuje je z zeszłorocznymi progami. Pytania spoza zakresu (np. Wydział Architektury, akademiki, stypendia) odrzuca albo odsyła do właściwych źródeł, zamiast zgadywać.

## Jak to działa

- **Indeksowanie:** PDF-y, pliki MD i CSV z `data/raw/` są dzielone na rodziców (tekst dla LLM-a) i chunki (to, co wyszukujemy), embedowane modelem PolDense-1B i zapisywane w Qdrancie.
- **Wyszukiwanie:** dense lub hybrid (dense + BM25 na lematach z Morfeusza), opcjonalnie query rewriting i reranking cross-encoderem.
- **Agent** (`--agent`): LangGraph z trzema narzędziami: `szukaj_w_dokumentach`, `oblicz_punkty` (kalkulator PK w kodzie) i `sprawdz_prog` (progi z 2025/2026).
- **Modele:** dowolny endpoint zgodny z OpenAI (Ollama, vLLM, Vertex AI) albo Claude (`LLM_PROVIDER=anthropic`).

## Uruchomienie

Wymagane: [uv](https://docs.astral.sh/uv/), Docker (Qdrant) i Ollama (embeddingi).

```bash
make setup                       # zależności i plik .env (uzupełnij go: model, klucze)
make ollama && make pull         # Ollama i modele z .env
make up                          # Qdrant (dashboard: localhost:6333/dashboard)
make check                       # czy Ollama i Qdrant odpowiadają
make ingest ARGS="--recreate"    # indeksowanie data/raw

make search Q="Kiedy są zapisy na Informatykę?"          # sam retrieval
make ask Q="Kiedy są zapisy na Informatykę?"             # odpowiedź z cytatami
make ask Q="Ile punktów mam na Informatykę z matmy 80%?" ARGS="--agent"
make eval ARGS="--generate --agent"                      # metryki na golden secie
make test                                                # testy (offline)
```

`make help` wypisuje wszystkie komendy.

## Struktura

| ścieżka | zawartość |
|---|---|
| `src/rag/` | pakiet: ingest, retrieval, rerank, agent, kalkulator, ewaluacja, CLI |
| `src/rag/tools/` | narzędzia agenta |
| `data/raw/` | dokumenty rekrutacyjne (PDF, MD, CSV) |
| `data/tools/` | wagi przedmiotów, wagi dyplomów techników i zasady dla kalkulatora |
| `eval/` | golden set (120 pytań) i wyniki przebiegów w `eval/results/` |
| `scripts/manual_review.py` | eksport i podsumowanie oceny ręcznej |
| `tests/` | testy offline |

## Dokumentacja i wyniki

| plik | treść |
|---|---|
| [docs/dokumentacja_projektowa.md](docs/dokumentacja_projektowa.md) | cele, zakres i plan etapów |
| [docs/etap_E1.md](docs/etap_E1.md) | system bazowy |
| [docs/E2.md](docs/E2.md) | hybrid search, query rewriting, reranking |
| [docs/E3.md](docs/E3.md) | agent i narzędzia, porównanie Gemma vs Haiku |
| [docs/ocena_reczna.md](docs/ocena_reczna.md) | reguły oceny ręcznej |

Trafność wg oceny ręcznej na 120 pytaniach: E1 0,16, E2 0,52, E3 0,87 (agent na Claude Haiku 5.5) i 0,45 (agent na Gemmie 4 26B).

## Ręczna ocena odpowiedzi

Metryki automatyczne sprawdzają zachowanie modelu, a nie prawdziwość odpowiedzi, więc wyniki `make eval ARGS=--generate` oceniamy także ręcznie:

```bash
uv run python scripts/manual_review.py export eval/results/<plik>.json         # tworzy <plik>_ocena.csv
uv run python scripts/manual_review.py summary eval/results/<plik>_ocena.csv   # tabele i <plik>_ocena.md
```

Dozwolone oceny: `poprawna`, `poprawna_odmowa`, `zbedna_odmowa`, `bledna`. Reguły: [docs/ocena_reczna.md](docs/ocena_reczna.md).
