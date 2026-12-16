---
id: TASK-277
title: >-
  Esplorare monetizzazione narrativa AI premium stile app di astrologia (Co-Star
  playbook)
status: Backlog
assignee: []
created_date: '2026-09-08 13:12'
labels: []
dependencies: []
references:
  - backlog/docs/doc-2
priority: medium
type: task
ordinal: 173000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Idea emersa da una sessione di brainstorming (2026-09-08) sulla monetizzazione del prodotto. Playbook: app di astrologia/personalita (Co-Star, Chani) monetizzano rivelando gratis solo una parte del risultato, poi vendono una narrativa AI piu approfondita, notifiche push giornaliere personalizzate, e analisi premium del confronto/duello. Groq e gia in stack per l'enrichment del risultato, quindi l'upsell sarebbe un'estensione di una feature esistente, non una superficie prodotto nuova.

Vincolo esplicito da rispettare (doc-2, Social Growth Strategy): 'A subscription is not eligible for launch until the product demonstrates weekly recurring value and sufficient retention' e il gate D7 retention e almeno 12-15% prima di paid acquisition. TASK-273 (HIGH, spike aperto) sta indagando perche la D7 retention attuale sia quasi nulla (0,3%). Questo task NON deve procedere a implementazione finche TASK-273 non e risolto e il gate di retention non e verificato, per evitare di costruire monetizzazione su un loop che non trattiene ancora gli utenti.

Vincolo prodotto da rispettare (doc-1/CLAUDE.md): l'AI puo arricchire la presentazione ma non deve mai determinare il punteggio morale — l'upsell deve restare narrativa/presentazione, mai il risultato/punteggio stesso.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Verificato lo stato di TASK-273 e del gate D7 retention (doc-2) prima di qualsiasi lavoro di implementazione
- [ ] #2 Definita una bozza di modello di pricing/paywall (cosa resta gratis nel risultato vs cosa diventa premium)
- [ ] #3 Confermato che l'upsell riguarda solo narrativa/presentazione AI, mai il punteggio morale o l'archetipo deterministico sottostante
- [ ] #4 Stima approssimativa del costo AI incrementale per utente pagante (Groq free tier vs eventuale upgrade a pagamento, che richiede approvazione esplicita per CLAUDE.md)
<!-- AC:END -->
