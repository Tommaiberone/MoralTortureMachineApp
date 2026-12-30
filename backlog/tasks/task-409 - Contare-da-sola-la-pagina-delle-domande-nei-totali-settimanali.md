---
id: TASK-409
title: 'Contare da sola la pagina delle domande nei totali settimanali'
status: To Do
assignee: []
created_date: '2026-12-30 20:30'
labels:
  - analytics
  - seo
dependencies: []
priority: medium
ordinal: 309000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Da TASK-408 (ADR-180). Per una sessione locale: i file sono protetti per la passata settimanale. La pagina `/moral-dilemma-questions` (e `/it/domande-dilemmi-morali`) conta in `search_landing` ma non in `bySearchLanding`, quindi il suo effetto non si legge da solo.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 `moralDilemmaQuestions` e' in `SEARCH_LANDINGS` di scripts/weekly_growth_snapshot.py, con il test aggiornato
- [ ] #2 Le due pagine sono in `page_urls` di .github/growth-intelligence.json e i termini "pass the phone" / "passa il telefono" sono tolti (ADR-179)
- [ ] #3 I totali contano `daily_party_cta_clicked`, i clic su "Challenge someone else" e `compare_spectator_cta_clicked` (ADR-181, TASK-389)
<!-- AC:END -->
