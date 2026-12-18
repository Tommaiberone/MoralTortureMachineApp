---
id: TASK-383
title: '[bug] I link condivisi dall''app Android puntano a https://localhost'
status: Done
assignee: []
created_date: '2026-12-09 21:37'
updated_date: '2026-12-18 15:34'
labels:
  - bug
  - growth
  - android
  - virality
dependencies: []
priority: high
ordinal: 284000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Trovato il 2026-12-09 (piano viralita'). capacitor.config.ts non imposta server.hostname, quindi nell'APK window.location.origin vale https://localhost. Ogni link costruito da window.location.origin e mandato a un'altra persona e' quindi morto quando parte da Android: link sfida (ResultsScreen, ChallengeLandingScreen), rivincita e card confronto (ChallengeCompareScreen), card Daily (DailyMoralCrimeScreen), Spread the guilt (EvaluationDilemmasScreen) e QR/link di invito della Party Room (PartyRoomScreen). Su web l'origine e' gia' quella giusta. La correzione e' solo JavaScript ma raggiunge gli utenti Android solo con un nuovo APK (versionCode da confermare con l'utente, ADR-017).
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Un helper condiviso restituisce https://moraltorturemachine.com su piattaforma nativa e window.location.origin su web
- [x] #2 Tutti i link mandati ad altre persone (sfida, rivincita, card, Daily, Spread the guilt, Party) usano l'helper; i redirect di login (authClient) restano invariati
- [x] #3 pnpm lint e pnpm build:prod passano
- [x] #4 Il fix e' in un APK distribuito (TASK-386, serve la conferma del versionCode)
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-09: helper shareUrlFor/getShareOrigin in frontend/src/utils/share.js; usato da ResultsScreen, ChallengeLandingScreen, ChallengeCompareScreen, DailyMoralCrimeScreen, EvaluationDilemmasScreen (Spread the guilt), PartyRoomScreen (QR e link del recap). authClient non toccato. Versione 1.14.0, versionCode 33 in attesa di TASK-386. Resta In Progress finche' l'APK non e' distribuito: su web il difetto non esisteva.

2026-12-18: distribuito con 1.14.0 (TASK-386). Nessuna condivisione Android completata e' ancora registrata, quindi l'arrivo da un link creato nell'app non e' ancora osservato nei dati.
<!-- SECTION:NOTES:END -->
