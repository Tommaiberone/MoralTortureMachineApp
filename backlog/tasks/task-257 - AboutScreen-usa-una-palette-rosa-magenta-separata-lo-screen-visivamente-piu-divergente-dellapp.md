---
id: TASK-257
title: >-
  AboutScreen usa una palette rosa/magenta separata, lo screen visivamente piu'
  divergente dell'app
status: To Do
assignee: []
created_date: '2026-09-04 15:03'
labels:
  - frontend
  - design
  - consistency
dependencies: []
priority: medium
ordinal: 153000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente frontend growth/account): AboutScreen.css usa una palette hardcoded interamente separata (#ff0066, gradienti) senza alcuna CSS custom property condivisa, rendendo /about lo screen singolarmente piu' divergente rispetto a ogni altro screen rivisto. Stesso principio di TASK-214/ADR-095 (reuse and unify): quando uno screen diverge visibilmente dai suoi fratelli, va sistemato invece di lasciare la divergenza.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 AboutScreen.css usa i token/classi condivisi di horrorTheme.css/shared.css invece della propria palette hardcoded, salvo scelte deliberate di design da confermare col product owner
<!-- AC:END -->
