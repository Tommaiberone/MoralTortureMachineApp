---
id: TASK-261
title: >-
  Decidere il destino di POST /generate-dilemma: nessun chiamante reale nel
  prodotto spedito
status: Open Points
assignee: []
created_date: '2026-09-04 15:04'
labels:
  - backend
  - decision
dependencies: []
priority: medium
ordinal: 157000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente backend parte 2): POST /generate-dilemma (backend_fastapi.py:4817) e' completamente costruito - validazione, gestione errori (anche rafforzata da TASK-186), una chiamata Groq dedicata, un proprio bucket di rate-limit 'ai' (condiviso con /analyze-results) - ma grep su generate-dilemma/generateDilemma in tutto frontend/ (web e Android) trova zero chiamanti: solo codice/test/doc backend lo referenziano. EvaluationDilemmasScreen.jsx (il vero quiz Solo Evaluation) chiama solo /get-dilemma (il pool statico DynamoDB) e non ha alcuna UI di generazione dilemmi via AI. Stesso pattern dell'incidente TASK-138 (endpoint provato solo in isolamento, mai invocato da nessun client).
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Decisione presa: (a) costruire la UI che lo userebbe davvero, (b) tenerlo deliberatamente come capacita' di riserva/futura e documentarlo come tale in doc-1, o (c) rimuoverlo se non serve piu' - nessuna delle tre e' implicita, va scelta esplicitamente
<!-- AC:END -->
