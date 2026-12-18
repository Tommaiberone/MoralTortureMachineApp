---
id: TASK-384
title: >-
  [bug] Condivisioni che non partono o perdono il link: card su Android,
  immagine senza link su web, tentativi annullati contati come condivisioni
status: Done
assignee: []
created_date: '2026-12-09 21:37'
updated_date: '2026-12-18 15:34'
labels:
  - bug
  - growth
  - analytics
  - android
  - virality
dependencies: []
priority: high
ordinal: 285000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Trovato il 2026-12-09 (piano viralita', ADR-168). In 90 giorni il pulsante del Daily Moral Crime ha registrato 311 condivisioni, ma 155 erano il pannello di condivisione chiuso (native_share_cancelled) e 123 erano 'download' su Android, dove la WebView non implementa navigator.share ne' salva un <a download>: il tap non faceva nulla. Condivisioni vere: 23. Arrivi attribuiti (utm_campaign=ask_the_audience): 3 persone. Le analisi precedenti (ADR-156, ADR-160) avevano letto il Daily come la superficie che condivide di piu': era un artefatto di misura. Stesso difetto per card risultato, card Duel e recap Party su Android. Su web, quando un'app riceve un'immagine spesso scarta il testo che contiene il link; in caso di download desktop il link si perde del tutto. Spread the guilt (354 tap) condivide un link senza utm: zero arrivi misurabili.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Su Android (Capacitor) ogni condivisione usa il plugin @capacitor/share gia' presente nell'APK, con testo e link
- [x] #2 Su web, condividendo una card, il link viene anche copiato negli appunti (best effort) e un download desktop non perde piu' il link
- [x] #3 Gli eventi daily_moral_crime_audience_shared, party_room_recap_shared e share_card_downloaded partono solo per condivisioni non annullate; un annullamento manda share_sheet_dismissed con la superficie
- [x] #4 Spread the guilt manda un link con utm (campaign spread_the_guilt) e traccia il metodo
- [x] #5 pnpm lint e pnpm build:prod passano
- [x] #6 La parte Android e' in un APK distribuito (TASK-386)
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-09: shareMessage/trackShareOutcome/copyToClipboard in utils/share.js; shareOrDownloadDataUrl (shareCard.js) usa @capacitor/share su nativo (testo e link, immagine rimandata a TASK-387) e su web copia testo e link negli appunti prima del file share o del download. Nuovi eventi: share_sheet_dismissed {surface}, share_failed {surface}. Spread the guilt: utm_source=audience_share, utm_campaign=spread_the_guilt. Recap Party: link /party con utm_campaign=party_recap. Rimosso shareContent (duplicato, senza chiamanti) da nativeFeatures.js. Il web riceve tutto al deploy; resta In Progress per la parte Android (TASK-386).

2026-12-18: distribuito con 1.14.0 (TASK-386). Su Android il pannello si apre (12 share_sheet_dismissed), 0 condivisioni completate finora: provare una condivisione da un telefono.
<!-- SECTION:NOTES:END -->
