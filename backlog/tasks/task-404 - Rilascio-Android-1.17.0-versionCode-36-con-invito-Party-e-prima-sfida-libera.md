---
id: TASK-404
title: 'Rilascio Android 1.17.0 (versionCode 36) con invito Party e prima sfida libera'
status: Done
assignee: []
created_date: '2026-12-26 10:20'
labels:
  - release
  - android
  - virality
dependencies:
  - TASK-400
  - TASK-403
priority: high
ordinal: 304000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Porta agli utenti Android il tasto per invitare dalla sala d'attesa del Party (TASK-400) e il conteggio delle sfide lanciate dal confronto (TASK-403; la parte server valeva gia' anche per 1.15.0). Alzare versionCode pubblica direttamente su Google Play produzione (ADR-017).
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 L'utente conferma il rilascio
- [x] #2 versionCode portato a 36, push su main, pipeline verde e build pubblicata
- [x] #3 Le analytics mostrano app_version 1.17.0 su Android
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-26: l'utente ha confermato il rilascio in chat. Versione: 1.15.0 (versionCode 35, distribuita il 2026-12-18) -> 1.17.0 (versionCode 36). Stesso codice gia' online sul web dal commit d02bbf2; questo push alza solo versionCode. Nessuna prova su un dispositivo vero.

2026-12-26: run 51927477447 verde, 'Publish to Google Play (production)' riuscito alle 09:26 UTC. Resta aperto AC 3: controllare nelle analytics che compaia 1.17.0 su Android.

2026-12-30: nei totali della settimana la 1.17.0 compare su 11 delle 28 installazioni Android attive.
<!-- SECTION:NOTES:END -->
