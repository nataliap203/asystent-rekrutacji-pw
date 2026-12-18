# E3: agent z narzędziami (wyszukiwanie, kalkulator PK, progi) i pamięcią rozmowy

## Kontekst

Etap E3 (termin 21 XII 2026, `docs/dokumentacja_projektowa.md`) wymaga agenta, który wywołuje narzędzia,
oraz pomiaru, który pokaże eliminację błędów obliczeniowych względem E1 i E2. Obecny `build_chain`
(`src/rag/generation.py`) wykonuje jeden retrieval i jedną odpowiedź, więc model liczy PK „w głowie”.
Pytania `calc` (c1–c20) i `complex` (x1–x29) wymagają reguł, które powinien wykonywać kod:

- wybór najkorzystniejszego przedmiotu albo dyplomu technika,
- przeliczenia: matura podstawowa ×0,5, dwujęzyczna ×1,25 (maks. 100), matury z lat 2005/06, stara matura,
  IB, EB, świadectwa zagraniczne, technik (średnia zaokrąglona w górę).

Decyzje:

- agent sam wywołuje wyszukiwanie i pamięta rozmowę,
- wagi kierunków pochodzą ze sprawdzonego pliku danych,
- agent ma trzy narzędzia,
- kalkulator obejmuje pkt 1–10 zasad,
- agent działa na LangGraph.

Test z 18 XII 2026: endpoint Gemma (`bind_tools`) poprawnie zwraca `tool_calls`.

## Zmiany

### 1. Zależności
`uv add langchain langgraph`: `create_agent` z LangChain 1.x i checkpointer `InMemorySaver`.
Po instalacji sprawdzić w kodzie pakietu API `create_agent(state_schema=…)`, `ToolRuntime` i `Command`.

### 2. Dane wag: `scripts/extract_weights.py` i `data/tools/`
- Skrypt czyta parenty z Qdranta (`store.fetch_parents`), czyli tabele HTML z MinerU:
  - z informatora stacjonarnego I stopnia: Tabela 1 (Warszawa, s. 20–21), Tabela 2 (Płock, s. 21)
    i Tabela 3 (technik, s. 22–26),
  - z informatora niestacjonarnego I stopnia: tabela wag (s. 12) i tabela technika, jeśli jest.
- Parsowanie korzysta z `parse_html_tables` i logiki nagłówków z `src/rag/ingestion/tables.py`
  (ponowne użycie `_header_size` i siatki). Struktury tabel nie wykrywają regexy.
- Wynik trafia do `data/tools/`, czyli poza `DATA_DIR=data/raw`, więc nie wchodzi do ingestu:
  - `wagi.csv` ma kolumny `forma, miejsce, kierunek, alias, MAT, FIZ, CHEM, INF, BIOL, GEO, WOS, JP, HIS, JO, zrodlo`.
    Komórka `-` zostaje pusta, a `zrodlo` to id strony, np. `…pdf#p20`,
  - `technik.csv` ma kolumny `forma, kierunek, zawod, symbol, waga, zrodlo`.
- Nazwy:
  - znaczniki przypisów (`§§§`, `⃰`) są usuwane,
  - angielska nazwa po `/` („Budownictwo/Civil Engineering”) trafia do kolumny `alias`,
  - wiersze-tytuły („Kierunki inżynierskie”) są pomijane.
- Pliki są commitowane po ręcznym porównaniu z PDF-em, a skrypt zgłasza powtórzone nazwy.

### 3. Kalkulator: `src/rag/calculator.py` (czyste funkcje, bez LLM-a)
- `points(system, …) -> float` liczy przeliczenia z pkt 1–10 (s. 17–20):
  - `matura`: wynik rozszerzony albo podstawowy ×0,5,
  - `matura_2005_2006`: 0,4·P + 0,6·R,
  - `dwujezyczna`: dotyczy języka obcego,
  - `stara_matura`: skala 6- i 4-stopniowa, średnia z części pisemnej i ustnej,
  - `ib`: HL ×100/7, SL ×60/7, z zaokrągleniem,
  - `eb`: ×10,
  - `wschodnia`: wynik wprost,
  - `uk`, `irlandia`, `usa`: tabele ocen literowych (AS ×0,5, O1–O7 ×0,5, poziom podstawowy w USA ×0,8),
  - `inne_zagraniczne`: 100·wynik/maks.
  Dla IB, EB, systemów wschodnich i zagranicznych Pjo = 100.
- `technik_points(wyniki)` zwraca średnią zaokrągloną w górę albo jedyny wynik wprost.
- `kwalifikacja(kierunek, forma, miejsce, wyniki, technik, konkurs) -> Wynik`:
  - wybiera maks. `P·W` spośród przedmiotów do wyboru i dyplomu technika,
  - konkurs daje P = 100 z danego przedmiotu,
  - zwraca PK, rozpisanie składników, wybrany przedmiot i `zrodlo`,
  - brak matematyki albo przedmiotu do wyboru daje jasny komunikat.
- Dopasowanie kierunku:
  - normalizacja (wielkość liter, spacje, alias),
  - gdy pasuje kilka kierunków (np. Budownictwo w Warszawie i w Płocku, stacjonarne i niestacjonarne),
    narzędzie zwraca listę opcji zamiast zgadywać,
  - gdy nic nie pasuje, zwraca podobne nazwy (`difflib`).

### 4. Agent: `src/rag/agent.py`
- Stan agenta (`state_schema`) to `messages` i `documents: list[Document]`, czyli wspólna,
  rosnąca lista źródeł w wątku.
- Narzędzia (opisy po polsku, bo czyta je model):
  - `szukaj_w_dokumentach(zapytanie)` używa obecnego retrievera (dense + reranker) i zwraca
    `AGENT_SEARCH_K` rodziców na wywołanie.
    - Nowe dokumenty dostają kolejne numery, a już pobrane zachowują swój numer
      (deduplikacja po `parent_id`).
    - Wynik ma format `format_context` (`[n] (etykieta)\ntekst`) z numerami wspólnymi dla całego wątku.
    - Stan aktualizuje `Command(update=…)`.
  - `oblicz_punkty(kierunek, system, przedmioty, forma?, miejsce?, technik?, konkurs?)` ma płaski
    schemat pydantic i zwraca rozpisanie PK.
    - Strony źródłowe (zasady z s. 17 i strona wag z `zrodlo`) dochodzą do `documents` jako
      kolejne `[n]`. Model może je zacytować, więc `citation_hit` nadal działa.
    - Parent jest pobierany z kolekcji parentów po `Reference.ids`.
  - `sprawdz_prog(kierunek)` zwraca wiersze z `Progi_punktowe_PW_2025_2026.csv` (wydział, kierunek,
    próg), z tym samym dopasowaniem nazw. Parent wiersza CSV dochodzi jako źródło `[n]`.
- Prompt systemowy:
  - reguły z `SYSTEM_PROMPT`: cytowania `[n]`, odesłania, odmowa, dokumenty traktowane jako dane,
  - „punktów nigdy nie licz samodzielnie, użyj `oblicz_punkty`”,
  - „fakty sprawdzaj przez `szukaj_w_dokumentach`, możesz szukać kilka razy”.
- `build_agent(settings, retriever, llm, checkpointer=None)` i adapter `Runnable[str, RagAnswer]`
  sprawiają, że `evaluate` i `cmd_ask` działają bez zmian.
  - `RagAnswer.documents` to końcowe `documents` ze stanu.
  - Nowe pole `RagAnswer.tool_calls: list[dict]` (domyślnie puste) zapisuje nazwy i argumenty wywołań.
- Liczbę kroków ogranicza `AGENT_MAX_STEPS` (`recursion_limit`). Po przekroczeniu limitu zwracany jest
  błąd, a nie pusta odpowiedź.

### 5. Konfiguracja, CLI i ewaluacja
- `src/rag/config.py` i `.env.example`: `AGENT_SEARCH_K` (domyślnie 7) i `AGENT_MAX_STEPS`
  (domyślnie 12).
- `src/rag/cli.py`:
  - flaga `--agent` w `ask` i `eval`; etykieta wyniku dostaje `_agent`,
  - nowa komenda `rag chat`: REPL z `InMemorySaver` i jednym `thread_id`, pamięcią rozmowy
    i cytowaniami po każdej odpowiedzi,
  - cel `make chat` w Makefile.
- `src/rag/eval.py`:
  - w wierszach wyników są zapisywane `tool_calls`,
  - nowa metryka `pk_ok` (tylko `calc`) sprawdza, czy liczba PK z początku pola `answer`
    (np. „157,5 pkt”) występuje w odpowiedzi; przecinek i kropka dziesiętna są równoważne,
  - każde pytanie dostaje nowy wątek, bez pamięci między pytaniami.

### 6. Testy (offline)
- `tests/test_calculator.py`: każde przeliczenie osobno, pytania c1–c20 jako przypadki testowe
  (wagi z `data/tools/`, oczekiwane PK z golden setu), kierunki niejednoznaczne i nieznane.
- `tests/test_agent.py`: fałszywy model czatu z zaplanowanymi `tool_calls`, in-memory Qdrant
  i embeddingi z `conftest.py`. Sprawdzamy:
  - wspólną numerację i deduplikację źródeł przy dwóch wyszukiwaniach,
  - czy źródła z `oblicz_punkty` da się cytować,
  - `RagAnswer.tool_calls`,
  - pamięć wątku: druga tura widzi pierwszą.
- `tests/test_eval.py`: `pk_ok`.

## Poza zakresem
- `docs/E3.md` z wynikami powstanie osobno, po pomiarach.
- Na pytania o uprawnienia olimpijczyków do 225 pkt agent odpowiada z RAG, bez kalkulatora.
  Poza kalkulatorem jest też pkt 11 („ustala Pełnomocnik”).

## Weryfikacja
1. `make format`, `make lint`, `make test`.
2. `uv run python scripts/extract_weights.py`, potem ręczne porównanie `data/tools/*.csv`
   z tabelami w PDF (zwłaszcza Płock, studia niestacjonarne i technik).
3. `uv run rag ask --agent --show-sources` na pytaniach:
   - c1 (157,5),
   - c9 (technik, 175),
   - x1 (próg),
   - jednym pytaniu o Architekturę (odesłanie),
   - jednym prostym pytaniu informacyjnym.
4. `uv run rag chat`: druga tura „a na Elektronikę?” korzysta z danych z pierwszej.
5. `uv run rag eval --generate --agent` i porównanie z E2 (`complete@k`, `pk_ok`, `refusal_ok`,
   `ctx_tokens`), a potem ocena ręczna.
