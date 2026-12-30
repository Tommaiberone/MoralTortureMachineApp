---
id: TASK-408
title: 'Pagina con dilemmi veri e come ha risposto chi gioca'
status: To Do
assignee: []
created_date: '2026-12-30 12:00'
labels:
  - growth
  - seo
  - content
dependencies: []
priority: high
ordinal: 308000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Google mostra gia' il sito per ricerche come "moral dilemma questions" e "moral dilemma game questions", in posizione 8-10, con pochi o zero clic: nessuna pagina ha davvero le domande. Un elenco di dilemmi con le percentuali di voto vere e' un contenuto che gli altri siti non hanno.

Proposta: UNA pagina utile, non decine di pagine quasi uguali (doc-2). Una selezione di dilemmi del gioco: per ciascuno la domanda, come si e' divisa la gente, una riga di commento, e l'invito a rispondere o a sfidare qualcuno.

Attenzione: testo e percentuali vanno presi insieme da `GET /dilemmas/by-ids`. In `dilemmas_en.json` alcune risposte sono invertite rispetto alla produzione (TASK-371): mescolare le due fonti mostrerebbe la percentuale sulla risposta sbagliata. Se la chiamata fallisce, la pagina resta leggibile senza percentuali. Non mostrare percentuali sotto un minimo di voti.

Misura: aggiungere la pagina a `SEO_LANDINGS`; per vederla nel riepilogo serve anche il suo nome in `SEARCH_LANDINGS` di scripts/weekly_growth_snapshot.py, file che la passata non puo' toccare: fino ad allora conta in `search_landing` ma non in `bySearchLanding`.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Pagina raggiungibile, collegata dalle altre pagine per Google e presente nella sitemap, in inglese e in italiano
- [ ] #2 Testo e percentuali dalla stessa fonte, con minimo di voti e ripiego se la chiamata fallisce
- [ ] #3 Invito a giocare e a sfidare qualcuno, con eventi
- [ ] #4 Nessun numero inventato o fissato a mano
<!-- AC:END -->
