---
id: TASK-399
title: Mail di avviso solo per errori che possono essere guasti
status: Done
assignee: []
created_date: '2026-12-18 18:08'
updated_date: '2026-12-18 18:32'
labels: []
dependencies: []
priority: high
ordinal: 300000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
L'utente il 2026-12-18: 'Mi continuano ad arrivare mail di errori 400 e errori 404'. Letti i 40 avvisi di un mese in ops_error_alerts: nessuno e' un guasto. 404 su GET /party-rooms/{room_code} (14) = codice stanza inesistente digitato dalla home; 409 join (2) = ritardatari a partita iniziata; 409 advance (5) = doppio tocco; 429 analyze-results (8) = limite gratuito Groq, il risultato si vede lo stesso; 405 gamebook-waitlist (3) = richieste di bot; 404 unmatched e 400 daily (2) = prove manuali di Claude il 2026-12-18.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Una mail parte solo per 5xx, o per 400/404/422 su una scrittura verso una route reale (test)
- [x] #2 Gli altri 4xx restano registrati in ops_error_alerts (test)
- [x] #3 Runbook e ADR aggiornati
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-18: in linea dal deploy 50357083133. Con la regola nuova i 40 avvisi dell'ultimo mese non avrebbero mandato nessuna mail. Dalla tabella tolti 10 avvisi gia' spiegati (doppi tocchi, bot, prove manuali).
<!-- SECTION:NOTES:END -->
