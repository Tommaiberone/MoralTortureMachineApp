---
id: TASK-403
title: 'Moral Duel: chi finisce la sfida di un amico ne lancia una sua senza account'
status: In Progress
assignee: []
created_date: '2026-12-26 09:20'
labels:
  - growth
  - duel
dependencies: []
priority: high
ordinal: 303000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Nella settimana al 23/12/2026 il link di gruppo ha portato 23 ospiti e 18 hanno finito, ma il passo dopo ("Challenge someone else" nel confronto) chiedeva subito l'account (ADR-063). L'utente ha deciso il 2026-12-26 che la prima sfida lanciata da un ospite e' libera; dalla seconda si chiede l'account. Trovato lavorandoci: i link creati da quella schermata non mandavano `challenge_share_ready`, quindi la misura "ospiti che creano una loro sfida" (dashboard e snapshot settimanale) non li ha mai contati.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Un ospite al suo primo Duel ottiene un link suo senza account; ripetere la richiesta restituisce lo stesso link
- [x] #2 Chi ha gia' giocato altri Duel, o ha creato la sfida di partenza, continua a dover entrare
- [x] #3 I link creati dal confronto contano nella misura degli ospiti che rilanciano
- [ ] #4 Dal 2027-01-13: quota di ospiti che rilanciano e nuovi giocatori portati da altri, confrontate con la settimana al 23/12
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-26: version 1.16.0 -> 1.17.0, versionCode unchanged (35): the server part also works in the Android app already distributed, the
new count arrives there with the next release. Checked with backend tests, lint and production build; no live browser check.
<!-- SECTION:NOTES:END -->
