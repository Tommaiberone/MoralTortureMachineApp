---
id: TASK-243
title: >-
  TutorialScreen: il parametro mode e' plumbing morto, trappola per contenuti
  Daily/Party mai implementati
status: To Do
assignee: []
created_date: '2026-09-04 15:00'
labels:
  - frontend
  - tech-debt
dependencies: []
priority: low
ordinal: 139000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04): TutorialScreen.jsx:12,36-60 destruttura mode da location.state e lo usa per costruire la chiave localStorage tutorial_completed_${mode} (riga 82), lasciando intendere supporto multi-modalita', ma tutorialSteps (riga 59) e targetRoute (riga 60) sono costanti hardcoded su evaluationTutorialSteps/'/evaluation-dilemmas' che non ramificano mai sul valore reale di mode. Oggi innocuo: ogni chiamante esistente (HomeScreen.jsx:48, SeoLandingScreen.jsx:58, PublicProfileScreen.jsx:54, AccountDeleteScreen.jsx:186,193) passa sempre mode:'evaluation'; i bottoni Daily/Party su HomeScreen.jsx bypassano /tutorial del tutto. E' pero' una trappola reale per un futuro chiamante che passasse mode:'daily' o 'party': vedrebbe il tutorial di evaluation e verrebbe instradato silenziosamente su /evaluation-dilemmas invece della modalita' scelta.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Decisa una linea: o TutorialScreen smette di fingere generalita' (rimuove il parametro mode, nomi onesti su cio' che fa oggi) o implementa davvero contenuti/route per-mode
- [ ] #2 Nessun futuro chiamante puo' piu' silenziosamente ricevere il tutorial/route sbagliati passando un mode diverso da evaluation
<!-- AC:END -->
