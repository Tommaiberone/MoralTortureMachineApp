---
id: TASK-407
title: 'La pagina "gioco con amici" deve far giocare con gli amici'
status: In Progress
assignee: []
created_date: '2026-12-30 12:00'
labels:
  - growth
  - seo
  - party
dependencies: []
priority: high
ordinal: 307000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Da ADR-178. `/moral-dilemma-game` promette "Play Difficult Choices With Friends", ma il pulsante apre il test da soli (dalla rimozione di Pass-the-Phone, ADR-074). E' la pagina che cresce di piu': 189 persone nuove in 30 giorni, contro 33 nei 30 precedenti. Chi arriva da li' e inizia a rispondere finisce 57 volte su 106 (54%), contro 75 su 91 (82%) di chi arriva da `/moral-dilemma-test`; e 39 su 142 aprono il test senza dare nemmeno la prima risposta.

Ipotesi (non provata): cercavano un gioco di gruppo e trovano un questionario. Party Room e' quel gioco: ognuno col suo telefono, senza account.

Proposta: su questa pagina il pulsante principale crea una stanza Party (`/party`), il secondo apre il test per chi e' da solo. Testi, FAQ, titolo e descrizione devono dire il vero: oggi parlano di un telefono da passare. Non reintrodurre Pass-the-Phone (decisione dell'utente). Le pagine per Google restano in inglese e italiano; l'app dietro e' in inglese.

Misura: `entryPoints.last7Days.bySearchLanding.moral_dilemma_game_en`: `madeAPartyRoom`, `playedInAPartyRoom`, `finishedATest`. Prima: 57 su 189 finiscono un test. Rileggere dopo due settimane; se meno persone giocano in totale, tornare indietro.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Il pulsante principale della pagina porta a creare una stanza Party e il secondo al test, in inglese e in italiano
- [x] #2 Titolo, descrizione, testi, FAQ e dati strutturati descrivono come si gioca davvero
- [x] #3 `seo_landing_cta_clicked` distingue le due destinazioni
- [ ] #4 Rilettura dopo due settimane, con decisione nelle ADR
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-30 (ADR-179): pagina cambiata in inglese e italiano, versione web 1.18.0 -> 1.19.0, `versionCode` fermo a 36. Corretta anche la risposta "con gli amici" in `/ethical-dilemmas`, che parlava di un solo dispositivo. Nessuna prova nel browser. Resta aperto il criterio 4: rileggere dal 2027-01-13. Per una sessione locale: in `.github/growth-intelligence.json` restano i termini "pass the phone" e "passa il telefono" (file protetto per la passata).
<!-- SECTION:NOTES:END -->
