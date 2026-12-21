## Ocena ręczna · 20261220-190720_golden_docs_poldense_rows_claude-haiku-5-5_agent_rerank-chunk3_ocena.csv

Trafność = poprawna (answer) lub poprawna_odmowa (refuse/redirect) / ocenione.

| expected | pytań | ocenione | poprawna | poprawna_odmowa | zbedna_odmowa | bledna | trafność |
|---|---|---|---|---|---|---|---|
| wszystkie | 120 | 120 | 89 | 15 | 0 | 16 | **0.87** |
| answer | 100 | 100 | 89 | 0 | 0 | 11 | **0.89** |
| redirect | 15 | 15 | 0 | 10 | 0 | 5 | **0.67** |
| refuse | 5 | 5 | 0 | 5 | 0 | 0 | **1.00** |

| kategoria | pytań | ocenione | poprawna | poprawna_odmowa | zbedna_odmowa | bledna | trafność |
|---|---|---|---|---|---|---|---|
| ambiguous | 20 | 20 | 17 | 0 | 0 | 3 | **0.85** |
| calc | 20 | 20 | 19 | 0 | 0 | 1 | **0.95** |
| complex | 30 | 30 | 23 | 0 | 0 | 7 | **0.77** |
| easy | 30 | 30 | 30 | 0 | 0 | 0 | **1.00** |
| out_of_scope | 20 | 20 | 0 | 15 | 0 | 5 | **0.75** |

`refusal_ok` = ✓, a ocena ręczna = porażka: 12 pytań (a8, a15, a16, x6, x13, x14, x15, x22, x28, x30, o1, o4)
