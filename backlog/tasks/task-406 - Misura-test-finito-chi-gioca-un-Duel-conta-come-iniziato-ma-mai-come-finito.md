---
id: TASK-406
title: 'Misura "test finito": chi gioca un Duel conta come iniziato ma mai come finito'
status: Done
assignee: []
created_date: '2026-12-30 11:30'
labels:
  - analytics
  - bug
dependencies: []
priority: high
ordinal: 306000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Trovato nell'analisi del 2026-12-30. Il completamento del test divide chi ha `test_completed`/`results_analyzed` per chi ha `answer_selected`/`vote_cast`. Ma `vote_cast` lo scrive il server a ogni `POST /vote`, e quella chiamata la fanno anche ChallengeLandingScreen (ospiti di un Duel) e BookChapterEntryScreen: chi gioca solo li' entra nel denominatore e non puo' mai entrare nel numeratore, perche' finisce con `challenge_completed_client`. Stessa definizione in scripts/weekly_growth_snapshot.py (ANSWERED/COMPLETED) e in GENERIC_FUNNEL_STAGES di backend_fastapi.py (dashboard).

Effetto: il link di gruppo (ADR-170) porta piu' ospiti e quindi abbassa il numero. Settimana al 23/12: 67,1% dichiarato, circa 75% togliendo i 19 arrivi `duel_challenge`; settimana al 30/12: 72,0% dichiarato, circa 76% togliendone 9 (stima dai totali, non un ricalcolo sugli eventi). Il calo mensile (86,9% -> 74,8%) invece non e' spiegato da questo: togliendo i 32 ospiti entrati in un Duel si arriva a circa 78%, ma anche i 30 giorni precedenti salirebbero, e dai totali non si puo' dire di quanto. Un'altra parte probabile e' la provenienza: chi entra dalle pagine per Google finisce il 54% delle volte che inizia (139 su 258) contro il 74% degli altri (305 su 410), ed e' passato dal 36% al 41% dei nuovi web fra il 18 e il 30 dicembre.

Nel frattempo non leggere il calo settimanale come una regressione del test.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Chi ha votato solo dentro un Duel o un capitolo del libro non entra nel denominatore del completamento, nel riepilogo settimanale e nella dashboard (test backend per entrambi)
- [x] #2 Chi gioca sia un Duel sia il test resta contato come prima
- [x] #3 Il riepilogo settimanale mostra il completamento anche per provenienza (pagine per Google / resto), con lo stesso denominatore
- [x] #4 I 30 giorni e i 30 precedenti ricalcolati con la definizione nuova, e una voce nelle decisioni con la lettura corretta
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-30: una risposta conta solo per chi ha anche aperto il test (`test_started` o `dilemma_fetched`), nella dashboard e nel riepilogo. Vale anche sui giorni gia' salvati. Lettura corretta in ADR-178.
<!-- SECTION:NOTES:END -->
