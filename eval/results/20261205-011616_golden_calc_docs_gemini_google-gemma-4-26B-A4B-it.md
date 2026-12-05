# 20261205-011616_golden_calc_docs_gemini_google-gemma-4-26B-A4B-it

## Średnie według `expected`

| metryka | razem | answer |
|---|---|---|
| questions | 20 | 20 |
| errors | 0 | 0 |
| recall@1 | 0.23 | 0.23 |
| recall@3 | 0.35 | 0.35 |
| recall@5 | 0.39 | 0.39 |
| recall@7 | 0.45 | 0.45 |
| complete@7 | 0.05 | 0.05 |
| mrr | 0.70 | 0.70 |
| ctx_tokens | 18503 | 18503 |
| refusal_ok | 0.85 | 0.85 |
| citation_hit | 0.70 | 0.70 |
| citation_precision | 0.58 | 0.58 |
| latency_s | 2.28 | 2.28 |

## Średnie według kategorii

| metryka | razem | calc |
|---|---|---|
| questions | 20 | 20 |
| errors | 0 | 0 |
| recall@1 | 0.23 | 0.23 |
| recall@3 | 0.35 | 0.35 |
| recall@5 | 0.39 | 0.39 |
| recall@7 | 0.45 | 0.45 |
| complete@7 | 0.05 | 0.05 |
| mrr | 0.70 | 0.70 |
| ctx_tokens | 18503 | 18503 |
| refusal_ok | 0.85 | 0.85 |
| citation_hit | 0.70 | 0.70 |
| citation_precision | 0.58 | 0.58 |
| latency_s | 2.28 | 2.28 |

## Pytania

| id | pytanie | recall@1 | recall@3 | recall@5 | recall@7 | complete@7 | mrr | ctx_tokens | refusal_ok | citation_hit | citation_precision | latency_s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| c1 | Mam 80% z rozszerzonej matematyki, 60% z rozszerzonej fizyki i 70% z rozszerzonego angielskiego. Ile punktów kwalifikacyjnych uzyskam na kierunku Informatyka (Wydział EiTI)? | 0.50 | 0.50 | 0.50 | 0.50 | ✗ | 1.00 | 13503 | ✓ | ✓ | 1 | 1.90 |
| c2 | Mam 90% z rozszerzonej matematyki, 85% z rozszerzonej informatyki i 90% z angielskiego na poziomie podstawowym. Ile punktów będę mieć na Informatykę Stosowaną? | 0.50 | 0.50 | 0.50 | 0.50 | ✗ | 1.00 | 21941 | ✓ | ✓ | 0.33 | 1.90 |
| c3 | Zdawałem rozszerzoną matematykę (70%), fizykę (50%), chemię (90%) i angielski (80%). Ile punktów dostanę na Mechatronikę? | 0.00 | 0.50 | 0.50 | 0.50 | ✗ | 0.50 | 22459 | ✓ | ✓ | 0.50 | 2.20 |
| c4 | Mam z rozszerzeń: matematyka 75%, biologia 88%, chemia 60%, angielski 90%. Ile punktów uzyskam na Biotechnologii? | 0.50 | 0.50 | 0.50 | 0.50 | ✗ | 1.00 | 16712 | ✓ | ✓ | 0.50 | 4.19 |
| c5 | Ile punktów dostanę na Inżynierię i Analizę Danych, jeśli mam z rozszerzeń: matematyka 80%, informatyka 90%, angielski 100%? | 0.00 | 0.50 | 0.50 | 0.50 | ✗ | 0.50 | 17412 | ✓ | ✓ | 0.50 | 1.60 |
| c6 | Mam rozszerzoną matematykę na 60%, rozszerzoną fizykę na 70% i rozszerzony angielski na 80%. Ile punktów będę mieć na kierunku Matematyka? | 0.50 | 0.50 | 0.50 | 1.00 | ✓ | 1.00 | 10744 | ✓ | ✓ | 0.67 | 2.33 |
| c7 | Mam 80% z matematyki podstawowej, 70% z rozszerzonego WOS-u i 90% z rozszerzonego angielskiego. Ile punktów uzyskam na Administracji Zarządczej? | 0.50 | 0.50 | 0.50 | 0.50 | ✗ | 1.00 | 11930 | ✓ | ✓ | 0.33 | 1.51 |
| c8 | Na Gospodarkę Przestrzenną mam z rozszerzeń: matematyka 65%, geografia 90%, fizyka 70%, angielski 60%. Ile mam punktów? | 0.50 | 0.50 | 0.50 | 0.50 | ✗ | 1.00 | 17657 | ✓ | ✓ | 1 | 1.50 |
| c9 | Jestem technikiem elektronikiem. Na dyplomie mam wyniki egzaminów 86%, 91% i 77%. Z matury rozszerzonej mam matematykę 70%, fizykę 60% i angielski 80%. Ile punktów dostanę na Elektronikę? | 0.00 | 0.00 | 0.25 | 0.25 | ✗ | 0.25 | 21099 | ✓ | ✗ | 0 | 4.20 |
| c10 | Mam dyplom technika budownictwa z wynikami 81% i 88%. Z rozszerzeń mam matematykę 70%, fizykę 55% i angielski 60%. Ile punktów uzyskam na Budownictwie w Warszawie? | 0.25 | 0.25 | 0.25 | 0.50 | ✗ | 1.00 | 23450 | ✓ | ✓ | 1 | 2.97 |
| c11 | Mam dyplom technika logistyka z wynikiem 90%. Z rozszerzeń: matematyka 60%, geografia 80%, angielski 70%. Ile punktów dostanę na Transport? | 0.25 | 0.50 | 0.50 | 0.50 | ✗ | 1.00 | 24750 | ✓ | ✓ | 0.50 | 2.03 |
| c12 | Zdałam maturę IB: Mathematics HL na 6 i Physics HL na 5. Ile punktów uzyskam na Informatykę Stosowaną? | 0.00 | 0.33 | 0.33 | 0.33 | ✗ | 0.33 | 16712 | ✓ | ✓ | 1 | 1.62 |
| c13 | Jestem wyróżnionym finalistą Konkursu Chemicznego PW. Na maturze rozszerzonej mam matematykę 75%, chemię 55% i angielski 80%. Ile punktów dostanę na Inżynierię Chemiczną i Procesową? | 0.33 | 0.33 | 0.33 | 0.33 | ✗ | 1.00 | 14719 | ✓ | ✓ | 1 | 1.59 |
| c14 | Mam maturę europejską (EB): matematyka 8,5, fizyka 7,2 (egzaminy pisemne). Ile punktów uzyskam na Mechanikę i Budowę Maszyn (Wydział Mechaniczny Technologiczny)? | 0.00 | 0.00 | 0.00 | 0.33 | ✗ | 0.14 | 23384 | ✗ | ✗ | - | 1.84 |
| c15 | Zdawałem angielski na poziomie dwujęzycznym i z części pisemnej mam 84%. Mam też rozszerzoną matematykę 80% i informatykę 70%. Ile punktów będę mieć na Telekomunikacji? | 0.33 | 0.33 | 0.33 | 0.33 | ✗ | 1.00 | 25855 | ✓ | ✗ | 0 | 4.29 |
| c16 | Zdawałem maturę w 2005 roku. Matematyka: podstawowa 80%, rozszerzona 60%. Geografia: podstawowa 80%, rozszerzona 70%. Angielski: tylko podstawowa 90%. Ile punktów uzyskam na Inżynierii Środowiska (Warszawa)? | 0.00 | 0.33 | 0.33 | 0.33 | ✗ | 0.50 | 20692 | ✗ | ✗ | - | 1.45 |
| c17 | Mam starą maturę (świadectwo dojrzałości ze szkoły, skala 6-stopniowa): matematyka bardzo dobry, fizyka celujący, angielski dobry. Ile punktów dostanę na Fizykę Techniczną? | 0.00 | 0.00 | 0.33 | 0.33 | ✗ | 0.25 | 23469 | ✓ | ✗ | 0 | 1.74 |
| c18 | Mam zagraniczne świadectwo (spoza systemów wymienionych osobno), na którym maksymalny wynik z przedmiotu to 20. Z matematyki mam 16, a z fizyki 18. Ile punktów uzyskam na Energetykę? | 0.33 | 0.33 | 0.67 | 0.67 | ✗ | 1.00 | 17485 | ✓ | ✓ | 1 | 3.42 |
| c19 | Chcę iść na Przemysłowe Zastosowania Informatyki w PW Filii w Płocku. Mam z rozszerzeń: matematyka 70%, informatyka 90%, angielski 80%. Ile punktów uzyskam? | 0.00 | 0.50 | 0.50 | 0.50 | ✗ | 0.50 | 19428 | ✓ | ✓ | 0.50 | 2.58 |
| c20 | Jeśli na niestacjonarnym Zarządzaniu w Warszawie zostanie uruchomiona procedura kwalifikacyjna, ile punktów dostanę z rozszerzeń: matematyka 50%, geografia 60%, angielski 90%? | 0.00 | 0.00 | 0.00 | 0.00 | ✗ | 0.00 | 6661 | ✗ | ✗ | - | 0.68 |
