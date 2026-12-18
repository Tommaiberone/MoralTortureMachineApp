---
id: TASK-395
title: Rilascio Android 1.15.0 (versionCode 35) con il link Duel di gruppo
status: In Progress
assignee: []
created_date: '2026-12-18 16:16'
updated_date: '2026-12-18 16:16'
labels:
  - release
  - android
  - virality
dependencies:
  - TASK-391
priority: high
ordinal: 296000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Porta agli utenti Android TASK-391 (un link Duel giocabile da piu' persone): fino a 1.14.0 un secondo ospite che apre il link nell'app riceve 409. Alzare versionCode pubblica direttamente su Google Play produzione (ADR-017).
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 L'utente conferma il rilascio
- [ ] #2 versionCode portato a 35, push su main, pipeline verde e build pubblicata
- [ ] #3 Le analytics mostrano app_version 1.15.0 su Android
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-18: l'utente ha confermato il rilascio ('Vai pubblica'). Versione: 1.14.0 (versionCode 34, distribuita il 2026-12-09) -> 1.15.0 (versionCode 35). Stesso codice gia' online sul web dal commit 45000e3; questo push alza solo versionCode.
<!-- SECTION:NOTES:END -->
