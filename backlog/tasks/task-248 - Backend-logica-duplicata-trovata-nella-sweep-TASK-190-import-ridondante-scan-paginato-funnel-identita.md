---
id: TASK-248
title: >-
  Backend: logica duplicata trovata nella sweep TASK-190 (import ridondante,
  scan paginato, funnel identita')
status: To Do
assignee: []
created_date: '2026-09-04 15:01'
labels:
  - backend
  - cleanup
dependencies: []
priority: low
ordinal: 144000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agenti backend 1+2), tre duplicazioni indipendenti nello stesso file, nessuna coperta da TASK-187/188:
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 backend_fastapi.py:4782 rimuovi 'import random' locale dentro get_dilemma() - random e' gia' importato a livello di modulo (riga 7) e usato altrove senza re-import (es. random.sample riga 3038)
- [ ] #2 backend_fastapi.py: _scan_all_rows(table) (righe ~3889-3899, usata solo righe 4634/4636) sostituita con chiamate a _scan_all(table) - stessa identica paginazione DynamoDB, **scan_kwargs di _scan_all defaulta gia' a vuoto
- [ ] #3 backend_fastapi.py: build_daily_moral_crime_analytics (righe ~4040-4069) migrata a usare _build_identity_funnel (righe ~4101-4126) invece del proprio loop inline duplicato - il docstring dell'helper stesso ammette che la duplicazione era nota quando e' stato estratto per Party Room/Moral Duel ma Daily non e' mai stata migrata
- [ ] #4 backend full test suite passa dopo la consolidazione
<!-- AC:END -->
