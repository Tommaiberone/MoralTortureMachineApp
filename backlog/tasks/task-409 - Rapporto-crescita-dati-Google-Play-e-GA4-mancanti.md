---
id: TASK-409
title: 'Rapporto di crescita: mancano i dati di Google Play e GA4'
status: To Do
assignee: []
created_date: '2026-12-30 12:00'
labels:
  - analytics
  - ops
dependencies: []
priority: low
ordinal: 309000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Nel rapporto Growth Intelligence del 2026-12-28 i dati GA4 sono vuoti e "Google Play acquisition report" fallisce con ValueError. In scripts/growth_intelligence.py quell'errore nasce quando l'indirizzo configurato non inizia con `gs://` o quando sotto quell'indirizzo non c'e' nessun CSV delle ricerche. La causa non e' stata verificata: servono la configurazione del repository e l'accesso a Google Play, quindi una sessione con l'utente. Intanto non sappiamo quante persone vedono la scheda Android e quante installano.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Causa trovata e scritta qui
- [ ] #2 Il rapporto settimanale contiene di nuovo i dati di Google Play, o dice chiaramente perche' non puo'
<!-- AC:END -->
