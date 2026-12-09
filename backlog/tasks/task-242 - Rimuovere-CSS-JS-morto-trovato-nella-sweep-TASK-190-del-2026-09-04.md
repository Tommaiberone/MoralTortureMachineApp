---
id: TASK-242
title: Rimuovere CSS/JS morto trovato nella sweep TASK-190 del 2026-09-04
status: To Do
assignee: []
created_date: '2026-09-04 15:00'
updated_date: '2026-12-09 21:45'
labels:
  - frontend
  - cleanup
dependencies: []
priority: low
ordinal: 138000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough (TASK-190) del 2026-09-04: classi CSS e export JS confermati non referenziati in nessun JSX/file della codebase (verificato via grep repo-wide da 2 agenti di ricerca indipendenti).
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 ResultsScreen.css:40-71,185-196,233-249,292-299 (.results-summary/.results-summary-item/-label/-value) rimosse - probabile residuo pre-TASK-121
- [ ] #2 EvaluationDilemmasScreen.css:58-67,146-148,174-176 (.evaluation-generated-text-label) rimossa
- [ ] #3 HomeScreen.css:125-143,205-213 (.badge-container, .badge-text) rimosse
- [ ] #4 PartyRoomScreen.css:153-169 (.party-awards-list e li) rimossa - superata dal rendering one-at-a-time di TASK-209
- [ ] #5 AccountDeleteScreen.css: .account-duel-meta, .account-challenge-link, .account-legal-links rimosse - residuo di TASK-194
- [ ] #6 frontend/src/utils/structuredData.js: getOrganizationSchema rimossa (mai importata, a differenza delle sue sorelle usate da HomeScreen.jsx)
- [ ] #7 frontend/src/utils/mobileInit.js: setStatusBarStyle e showSplashScreen rimosse (mai chiamate, initializeMobileFeatures usa solo setupStatusBar/hideSplashScreen)
- [ ] #8 pnpm lint e pnpm build:prod passano dopo la rimozione
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-09 (TASK-384): frontend/src/utils/nativeFeatures.js non ha nessun importatore in src/. shareContent e' stato rimosso perche' duplicava utils/share.js; il resto del modulo (haptic*, openInBrowser, closeBrowser) e' ancora codice morto.
<!-- SECTION:NOTES:END -->
