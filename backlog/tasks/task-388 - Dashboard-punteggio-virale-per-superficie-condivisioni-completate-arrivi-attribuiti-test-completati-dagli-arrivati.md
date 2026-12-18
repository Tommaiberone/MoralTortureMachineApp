---
id: TASK-388
title: >-
  Dashboard: punteggio virale per superficie (condivisioni completate, arrivi
  attribuiti, test completati dagli arrivati)
status: To Do
assignee: []
created_date: '2026-12-09 21:44'
updated_date: '2026-12-18 15:34'
labels:
  - analytics
  - growth
  - virality
dependencies: []
priority: high
ordinal: 289000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Da ADR-168 (2026-12-09): le analisi precedenti hanno letto il Daily Moral Crime come la superficie che condivide di piu' (33-44%) perche' contavano i tap sul pulsante, compresi pannelli chiusi e download Android che non facevano nulla: condivisioni vere 23 su 311 in 90 giorni, arrivi 3. Da 1.14.0 gli eventi *_shared partono solo per condivisioni completate (share_sheet_dismissed e share_failed a parte). Manca una vista che per ogni superficie (campagna utm: duel_challenge, duel_rematch, result_share, duel_compare, ask_the_audience, spread_the_guilt, party_recap) metta in fila: condivisioni completate, identita' nuove arrivate con quella campagna, e quante di quelle hanno finito il test o creato una sfida. E' il numero da guardare per decidere dove investire.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 La risposta di /admin/analytics/overview include, per campagna utm, condivisioni completate, arrivi (prima visita attribuita) e arrivi che completano il test o creano una sfida
- [ ] #2 AnalyticsAdminScreen mostra la tabella, con la soglia minima di campione gia' usata altrove
- [ ] #3 Funziona anche sul percorso a rollup (analytics_daily_aggregates) o dichiara esplicitamente perche' resta Scan-derived
- [ ] #4 Test backend aggiornati
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-18: la routine del 2026-12-16 l'aveva quasi scritto ma si e' fermata per il limite di utilizzo prima del commit; non e' rimasto nulla su origin, va rifatto.
<!-- SECTION:NOTES:END -->
