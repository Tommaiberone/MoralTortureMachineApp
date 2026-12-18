---
id: TASK-394
title: >-
  CI: eseguire tutti i test backend prima del deploy, non solo
  test_analytics_models
status: Done
assignee: []
created_date: '2026-12-18 15:51'
updated_date: '2026-12-18 16:13'
labels:
  - ci
  - technical-debt
dependencies: []
priority: medium
ordinal: 295000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Trovato il 2026-12-18 lavorando a TASK-391. In .github/workflows/deploy.yml il passo Run backend unit tests lancia solo backend.tests.test_analytics_models: i test di Duel, Party, Daily, utenti, push, archetipi e compatibilita' non girano mai nella pipeline, quindi una regressione puo' arrivare in produzione con la pipeline verde. In locale passano tutti lanciando i moduli per nome (unittest discover non funziona: backend/tests non e' importabile in quel modo).
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Il passo della pipeline esegue tutti i moduli in backend/tests
- [x] #2 I test non chiamano servizi reali (AWS, Groq, push) e passano senza credenziali
- [x] #3 La pipeline resta verde su main
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-18: il passo lancia per nome tutti i 15 moduli; AWS_ENDPOINT_URL punta a un indirizzo irraggiungibile, quindi nessun test puo' parlare con AWS. Run 50334094879 verde: 325 test.
<!-- SECTION:NOTES:END -->
