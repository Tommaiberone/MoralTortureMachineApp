---
id: TASK-400
title: 'Party Room: un tasto per mandare l''invito dalla sala d''attesa'
status: To Do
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
- [ ] #1 Dalla lobby si manda l'invito con un tocco (condivisione nativa, o copia del link)
- [ ] #2 Evento analytics per l'invito mandato, visibile nella sezione Party della dashboard
- [ ] #3 Testi solo in en.json
- [ ] #4 Dopo due settimane: quota di stanze con almeno un ospite confrontata con 15 su 34
<!-- AC:END -->
