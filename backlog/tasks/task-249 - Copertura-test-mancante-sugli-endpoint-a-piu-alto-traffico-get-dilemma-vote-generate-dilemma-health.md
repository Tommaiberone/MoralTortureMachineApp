---
id: TASK-249
title: >-
  Copertura test mancante sugli endpoint a piu' alto traffico: /get-dilemma,
  /vote, /generate-dilemma, /health
status: To Do
assignee: []
created_date: '2026-09-04 15:01'
labels:
  - backend
  - testing
dependencies: []
priority: medium
ordinal: 145000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente backend parte 2): il loop del quiz Solo Evaluation originale - GET /get-dilemma, POST /vote, POST /generate-dilemma, GET /health - sono gli endpoint a piu' alto traffico del prodotto (ogni visitatore per la prima volta) ma non hanno alcun file di test dedicato in backend/tests/ (verificato via grep, solo get_dilemmas_by_ids, funzione Duel non correlata, matcha). Ogni area piu' recente ne ha uno: test_party_room.py/test_party_awards.py, test_daily_moral_crime.py, test_analytics_models.py, test_ops_error_notifications.py, test_duel.py, test_archetype_engine.py. TASK-24 traccia genericamente 'preservare progresso test'; questo individua la specifica superficie di codice scoperta.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Creato backend/tests/test_evaluation_dilemmas.py (o nome coerente con la convenzione esistente) con copertura di /get-dilemma, /vote
- [ ] #2 Aggiunta copertura minima per /generate-dilemma (fallback deterministico quando Groq non disponibile, come richiesto da doc-1) e /health (stati ok/degraded)
- [ ] #3 Backend full test suite passa con la nuova copertura inclusa
<!-- AC:END -->
