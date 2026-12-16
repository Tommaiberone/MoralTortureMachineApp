---
id: TASK-244
title: >-
  CLAUDE.md: riga sui vincoli di costo dice ancora 'reserve WebSockets for Party
  Room', contraddetto da ADR-050/architettura reale
status: To Do
assignee: []
created_date: '2026-09-04 15:00'
labels:
  - docs
dependencies: []
priority: low
ordinal: 140000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente frontend gameplay): CLAUDE.md sezione Cost constraints contiene 'Use ordinary HTTP for asynchronous duels; reserve WebSockets for Party Room.' Party Room in realta' non usa mai WebSocket: e' polling HTTP via _advance_party_room_if_due (deliberato, ADR-050/051, per restare nel Free Tier), come gia' documentato correttamente in backlog/docs/doc-1. La riga in CLAUDE.md e' rimasta indietro rispetto alla decisione presa e puo' fuorviare un futuro agente che la legge come istruzione operativa.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 La riga in CLAUDE.md e' corretta per riflettere che Party Room usa HTTP polling, non WebSocket, coerentemente con doc-1/ADR-050
<!-- AC:END -->
