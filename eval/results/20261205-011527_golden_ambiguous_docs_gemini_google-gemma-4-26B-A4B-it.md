# 20261205-011527_golden_ambiguous_docs_gemini_google-gemma-4-26B-A4B-it

## Średnie według `expected`

| metryka | razem | answer |
|---|---|---|
| questions | 20 | 20 |
| errors | 0 | 0 |
| recall@1 | 0.10 | 0.10 |
| recall@3 | 0.24 | 0.24 |
| recall@5 | 0.28 | 0.28 |
| recall@7 | 0.34 | 0.34 |
| complete@7 | 0.15 | 0.15 |
| mrr | 0.39 | 0.39 |
| ctx_tokens | 16357 | 16357 |
| refusal_ok | 0.65 | 0.65 |
| citation_hit | 0.60 | 0.60 |
| citation_precision | 0.44 | 0.44 |
| latency_s | 2.44 | 2.44 |

## Średnie według kategorii

| metryka | razem | ambiguous |
|---|---|---|
| questions | 20 | 20 |
| errors | 0 | 0 |
| recall@1 | 0.10 | 0.10 |
| recall@3 | 0.24 | 0.24 |
| recall@5 | 0.28 | 0.28 |
| recall@7 | 0.34 | 0.34 |
| complete@7 | 0.15 | 0.15 |
| mrr | 0.39 | 0.39 |
| ctx_tokens | 16357 | 16357 |
| refusal_ok | 0.65 | 0.65 |
| citation_hit | 0.60 | 0.60 |
| citation_precision | 0.44 | 0.44 |
| latency_s | 2.44 | 2.44 |

## Pytania

| id | pytanie | recall@1 | recall@3 | recall@5 | recall@7 | complete@7 | mrr | ctx_tokens | refusal_ok | citation_hit | citation_precision | latency_s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| a1 | Kiedy są zapisy na Informatykę? | 0.00 | 0.00 | 0.00 | 0.00 | ✗ | 0.00 | 19237 | ✗ | ✗ | - | 1.58 |
| a2 | Mam 80% z matematyki, 70% z fizyki i 60% z angielskiego. Ile punktów dostanę na Mechatronikę? | 0.00 | 0.50 | 0.50 | 0.50 | ✗ | 0.50 | 23212 | ✓ | ✓ | 0.33 | 2.15 |
| a3 | Ile mam punktów na Informatykę z matmy 90 i fizyki 80? | 0.00 | 0.50 | 0.50 | 0.50 | ✗ | 0.33 | 23155 | ✓ | ✓ | 0.25 | 3.40 |
| a4 | Jaki był próg na kierunek Sztuczna Inteligencja na PW? | 0.00 | 0.33 | 0.33 | 0.33 | ✗ | 0.33 | 9193 | ✗ | ✗ | - | 0.80 |
| a5 | Jakie są zasady rekrutacji na Medycynę na Politechnice? | 0.00 | 0.00 | 0.00 | 0.00 | ✗ | 0.00 | 7663 | ✗ | ✗ | - | 0.75 |
| a6 | Ile punktów trzeba było mieć na Inżynierię Biomedyczną? | 0.00 | 0.00 | 0.00 | 0.00 | ✗ | 0.00 | 14692 | ✗ | ✗ | - | 0.99 |
| a7 | Jaki był próg na Budownictwo? | 0.00 | 0.00 | 0.00 | 0.00 | ✗ | 0.00 | 19619 | ✗ | ✗ | - | 1.33 |
| a8 | Ile jest miejsc na Technologii Chemicznej? | 0.00 | 0.00 | 0.00 | 0.17 | ✗ | 0.17 | 25198 | ✓ | ✓ | 1 | 1.80 |
| a9 | Jakie dokumenty muszę złożyć? | 0.00 | 0.50 | 0.50 | 1.00 | ✓ | 0.50 | 9805 | ✓ | ✓ | 0.29 | 9.58 |
| a10 | Czy studia na PW są płatne? | 0.00 | 0.00 | 0.00 | 0.00 | ✗ | 0.00 | 8392 | ✓ | ✗ | 0 | 1.58 |
| a11 | Ile trwają studia na Transporcie? | 0.25 | 0.50 | 0.75 | 1.00 | ✓ | 1.00 | 11394 | ✓ | ✓ | 0.80 | 1.64 |
| a12 | Mam 85% z rozszerzonej matmy, 75% z informatyki i 90% z angielskiego. Czy dostanę się na Informatykę Stosowaną? | 0.33 | 0.33 | 0.33 | 0.33 | ✗ | 1.00 | 21941 | ✓ | ✓ | 0.33 | 3.67 |
| a13 | Kiedy jest rekrutacja na Mechanikę i Budowę Maszyn? | 0.00 | 0.00 | 0.00 | 0.00 | ✗ | 0.00 | 15556 | ✗ | ✗ | - | 1.16 |
| a14 | Czy mogę zacząć studia w lutym? | 0.20 | 0.20 | 0.20 | 0.40 | ✗ | 1.00 | 7801 | ✓ | ✓ | 0.25 | 2.43 |
| a15 | Ile punktów trzeba mieć na Robotykę? | 0.00 | 0.00 | 0.60 | 0.60 | ✗ | 0.20 | 21761 | ✓ | ✓ | 1 | 2.30 |
| a16 | Jak dostać się na Data Science? | 0.20 | 0.40 | 0.40 | 0.40 | ✗ | 1.00 | 10134 | ✓ | ✓ | 0.50 | 2.61 |
| a17 | Jaki był próg na Informatykę na Wydziale Elektrycznym? | 0.00 | 0.00 | 0.00 | 0.00 | ✗ | 0.00 | 22343 | ✗ | ✗ | - | 1.60 |
| a18 | Mam 4 z matmy i 5 z fizyki. Ile mam punktów na Fizykę Techniczną? | 0.00 | 0.33 | 0.33 | 0.33 | ✗ | 0.50 | 23469 | ✓ | ✓ | 0.50 | 3.30 |
| a19 | Czy z dyplomem technika mogę się dostać na Informatykę? | 1.00 | 1.00 | 1.00 | 1.00 | ✓ | 1.00 | 21122 | ✓ | ✓ | 0.33 | 3.06 |
| a20 | Do kiedy muszę zapłacić opłatę rekrutacyjną? | 0.00 | 0.25 | 0.25 | 0.25 | ✗ | 0.33 | 11462 | ✓ | ✓ | 0.17 | 3.13 |
