---
id: TASK-389
title: Rimisurare il loop virale dopo il rilascio 1.14.0 (non prima del 2026-12-23)
status: Blocked
assignee: []
created_date: '2026-12-09 21:44'
updated_date: '2026-12-18 17:19'
labels:
  - analytics
  - growth
  - virality
dependencies: []
priority: high
ordinal: 290000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Da ADR-168. Due settimane dopo il deploy web di 1.14.0 (2026-12-09), e separando Android prima/dopo il suo APK, rimisurare con la skill analytics-optimize: condivisioni completate per superficie, arrivi attribuiti per campagna (spread_the_guilt e party_recap partono da zero), invitati che creano un'altra sfida (base 1/54 su 90 giorni), click su 'Challenge someone else' e sulla CTA spettatori (compare_spectator_cta_clicked contro challenge_compare_viewed con is_participant false), result-to-share. Confronto prima/dopo, non A/B: a ~200 nuovi utenti a settimana un test di copy non arriva a significativita' in tempi utili.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Numeri prima/dopo riportati per ciascuna metrica, con campioni e soglia minima
- [x] #2 ADR con l'esito e decisione su cosa tenere, cambiare o togliere
- [x] #3 Prossima leva scelta e trasformata in task
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
Lettura intermedia 2026-12-18 in ADR-169 (8,7 giorni, campioni piccoli). Resta aperto: rileggere dal 2026-12-23, togliendo le visite del report PageSpeed (TASK-392).

2026-12-18: la misura la fa la routine settimanale coi totali del branch growth-data (ADR-171); in una sessione locale: scripts/weekly_growth_snapshot.py.

2026-12-30, numeri pronti per chiudere (ADR-178, `shares.sinceSharesAreReal` dal 2026-12-09):
- Spread the guilt: 27 condivisioni completate, 129 annullate, 0 persone arrivate.
- Daily "ask the audience": 14 completate, 36 annullate, 0 persone arrivate.
- Sfida Duel: 30 completate, 4 annullate, 33 persone arrivate con `duel_challenge`.
- Link Duel di gruppo dal 2026-12-18: 32 ospiti, contro 5 nel periodo di confronto; 22 hanno finito.
- Invito Party dal 2026-12-22: 10 inviati, 4 persone arrivate.

2026-12-30, deciso (ADR-181): "Spread the guilt" tolto dal test, nel Daily il primo pulsante apre una stanza Party. Leva scelta: giocare in gruppo (TASK-407, TASK-401). Versione web 1.20.0 -> 1.21.0. Resta aperto il criterio 1: i clic su "Challenge someone else" e sulla CTA degli spettatori non sono nei totali settimanali; serve una sessione locale (TASK-409).
<!-- SECTION:NOTES:END -->
