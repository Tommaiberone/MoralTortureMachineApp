---
id: TASK-386
title: >-
  Confermare il rilascio Android 1.14.0 (versionCode 34) con le correzioni di
  link e condivisioni
status: Done
assignee: []
created_date: '2026-12-09 21:44'
updated_date: '2026-12-18 15:34'
labels:
  - release
  - android
  - virality
dependencies:
  - TASK-383
  - TASK-384
priority: high
ordinal: 287000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Il codice di TASK-383 e TASK-384 e' su main come versione 1.14.0 (package.json e versionName), con versionCode ancora 33. Il web lo riceve con il deploy; gli utenti Android solo con un APK nuovo. Alzare versionCode a 34 pubblica direttamente su Google Play produzione (ADR-017), quindi serve la conferma esplicita dell'utente per quel push (CLAUDE.md). Fino ad allora, dall'app Android i link di sfida, rivincita, Party (QR compreso), Daily e Spread the guilt puntano a https://localhost e le card non si condividono.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 L'utente conferma il rilascio
- [x] #2 versionCode portato a 34, push su main, pipeline verde e build pubblicata
- [x] #3 Le analytics mostrano app_version 1.14.0 su Android
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-09: l'utente ha confermato il rilascio ('Procedi per il resto'). Versione: 1.13.1 (versionCode 33, distribuita il 2026-11-15) -> 1.14.0 (versionCode 34). Stesso contenuto del commit 6df7a5e gia' in produzione sul web; questo push alza solo versionCode e pubblica su Google Play produzione (ADR-017).

2026-12-18: run 48414608582 verde, 'Publish to Google Play (production)' riuscito il 2026-12-09. Nelle analytics 15 identita' Android su 1.14.0 (4 ancora su 1.13.1).
<!-- SECTION:NOTES:END -->
