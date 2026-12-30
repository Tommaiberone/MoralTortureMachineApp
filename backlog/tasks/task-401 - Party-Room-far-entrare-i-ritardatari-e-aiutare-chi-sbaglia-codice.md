---
id: TASK-401
title: 'Party Room: far entrare i ritardatari e aiutare chi sbaglia codice'
status: Done
assignee: []
created_date: '2026-12-18 18:10'
labels:
  - growth
  - party
dependencies: []
priority: medium
ordinal: 302000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Dagli avvisi di ops_error_alerts (TASK-399). Il 2026-12-18 alle 13:29 UTC, in un gruppo di 7 persone, qualcuno ha provato a entrare due volte 15 secondi dopo l'inizio ed e' stato respinto (409 'already started'). Inoltre 14 volte in un mese qualcuno ha digitato un codice inesistente: finisce su una pagina con il solo testo d'errore e un link indietro, e deve ricominciare. Proposta: (1) POST /party-rooms/{code}/join ammette un nuovo giocatore anche a partita iniziata, che vota dal round corrente; verificare conteggio dei votanti, premi e verdetto finale per chi non ha votato tutti i round; (2) codice inesistente: errore sotto il campo, codice ancora modificabile, e un tasto per creare una stanza. Il campo accetta solo l'alfabeto senza 0/O/1/I/L: segnalare subito un carattere impossibile.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Chi arriva a partita iniziata puo' entrare e votare dal round corrente (test backend)
- [x] #2 Premi e verdetto corretti con un giocatore che ha saltato dei round (test backend)
- [x] #3 Un codice inesistente si corregge senza cambiare pagina
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-30 (ADR-182): cinque prove nuove in backend/tests/test_party_room.py al posto di quella che voleva il rifiuto. Versione web 1.21.0 -> 1.22.0, `versionCode` fermo a 36. L'esempio nel campo era ABC123, un codice impossibile: ora ABC234. Nessuna prova nel browser.
<!-- SECTION:NOTES:END -->
