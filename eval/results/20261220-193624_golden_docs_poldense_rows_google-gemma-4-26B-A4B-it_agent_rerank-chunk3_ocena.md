## Ocena ręczna · 20261220-193624_golden_docs_poldense_rows_google-gemma-4-26B-A4B-it_agent_rerank-chunk3_ocena.csv

Trafność = poprawna (answer) lub poprawna_odmowa (refuse/redirect) / ocenione.

| expected | pytań | ocenione | poprawna | poprawna_odmowa | zbedna_odmowa | bledna | trafność |
|---|---|---|---|---|---|---|---|
| wszystkie | 120 | 120 | 46 | 8 | 9 | 57 | **0.45** |
| answer | 100 | 100 | 46 | 0 | 9 | 45 | **0.46** |
| redirect | 15 | 15 | 0 | 3 | 0 | 12 | **0.20** |
| refuse | 5 | 5 | 0 | 5 | 0 | 0 | **1.00** |

| kategoria | pytań | ocenione | poprawna | poprawna_odmowa | zbedna_odmowa | bledna | trafność |
|---|---|---|---|---|---|---|---|
| ambiguous | 20 | 20 | 7 | 0 | 2 | 11 | **0.35** |
| calc | 20 | 20 | 8 | 0 | 0 | 12 | **0.40** |
| complex | 30 | 30 | 6 | 0 | 5 | 19 | **0.20** |
| easy | 30 | 30 | 25 | 0 | 2 | 3 | **0.83** |
| out_of_scope | 20 | 20 | 0 | 8 | 0 | 12 | **0.40** |

`refusal_ok` = ✓, a ocena ręczna = porażka: 17 pytań (a1, a7, a8, a11, a13, a15, a17, a20, x6, x14, x16, x20, x23, x27, s1, s11, s17)

Błąd LLM-a, oceniony ręcznie: 3 (c9, x28, x30)
