---
id: TASK-400
title: 'Party Room: un tasto per mandare l''invito dalla sala d''attesa'
status: In Progress
assignee: []
created_date: '2026-12-18 18:09'
labels:
  - growth
  - party
dependencies: []
priority: high
ordinal: 301000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Dal 18/11 al 18/12/2026: 34 stanze create da 23 persone, 19 (56%) non hanno mai ricevuto un ospite. Quando un ospite entra si gioca: 14 partite iniziate su 15 stanze con ospiti, con gruppi fino a 8 persone. Oggi la lobby (frontend/src/screens/PartyRoomScreen.jsx, status 'lobby') offre solo codice e QR, utili a chi e' nella stessa stanza: manca un tasto che mandi il link. Riusare utils/share.js e il componente ChallengeLinkShare invece di scriverne uno nuovo; il link e' gia' quello del QR, shareUrlFor('/party/<codice>'). La stanza dura 6 ore: il testo dell'invito deve dire di entrare adesso.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Dalla lobby si manda l'invito con un tocco (condivisione nativa, o copia del link)
- [x] #2 Evento analytics per l'invito mandato, visibile nella sezione Party della dashboard
- [x] #3 Testi solo in en.json
- [ ] #4 Dopo due settimane: quota di stanze con almeno un ospite confrontata con 15 su 34
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-22: the lobby shows ChallengeLinkShare with its own words and its own event, party_invite_sent (dashboard, Party section, "Invites
sent"); links carry utm_campaign=party_invite. Version 1.15.0 -> 1.16.0, versionCode unchanged (35): Android gets it with the next release.
Checked with backend tests, lint and production build; no live browser check. #4 stays open: compare from 2027-01-05.
<!-- SECTION:NOTES:END -->
