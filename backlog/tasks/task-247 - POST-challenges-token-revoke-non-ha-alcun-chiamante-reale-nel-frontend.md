---
id: TASK-247
title: 'POST /challenges/{token}/revoke non ha alcun chiamante reale nel frontend'
status: To Do
assignee: []
created_date: '2026-09-04 15:01'
labels:
  - backend
  - frontend
  - gap
dependencies: []
priority: medium
ordinal: 143000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente backend parte 1): backend_fastapi.py:2933-2954 implementa revoke, aggiunto per soddisfare l'acceptance criterion 'revocabile' di TASK-34 (ADR-038). Verificato via grep -rn '/revoke' su frontend/src (zero match) e git log -S'/revoke' -- frontend/src (nessun commit ha mai aggiunto un chiamante). L'endpoint e' testato lato backend ma nessuna azione UI (es. un 'Annulla questa sfida' sulla vista di chi l'ha creata) e' mai stata collegata. Stesso pattern dell'incidente TASK-138 che il DoD di CLAUDE.md richiede esplicitamente di controllare: un endpoint client-facing provato corretto solo in isolamento, mai invocato da web o Android.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Deciso se costruire l'azione UI mancante (es. bottone 'Annulla sfida' su ChallengeLandingScreen/creator view) oppure rimuovere l'endpoint se non serve piu'
- [ ] #2 Se implementata la UI, verificato che revoke funzioni end-to-end da web (e Android se applicabile)
<!-- AC:END -->
