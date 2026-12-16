---
id: TASK-256
title: >-
  LegalScreen e AnalyticsConsent usano ancora la vecchia palette beige/tan, mai
  allineata al tema horror
status: To Do
assignee: []
created_date: '2026-09-04 15:03'
labels:
  - frontend
  - design
  - consistency
dependencies: []
priority: medium
ordinal: 152000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente frontend growth/account): /privacy, /cookies, /terms (LegalScreen.jsx:163, App.css:100-177) e il modale AnalyticsConsent (visto da OGNI nuovo visitatore prima di poter interagire con l'app) rendono ancora sulla vecchia palette beige/tan (.legal-screen/.consent-card: border #938c7d, background #161616, color #f5f1e8), mai migrata alle CSS custom properties del tema horror (--creepy-charcoal, --horror-crimson, --text-danger-readable) usate da ogni altro screen. AccountDeleteScreen.css:1-3 documenta esplicitamente questa stessa vecchia palette come 'non ha mai avuto niente a che fare con il resto dell'app' quando TASK-177 l'ha sostituita su /account - ma le pagine legali e il banner di consenso non hanno mai ricevuto lo stesso trattamento. E' un'incoerenza visiva reale su pagine che ogni utente attraversa (banner consenso) o puo' leggere (pagine legali), esattamente il tipo di drift che la regola 'reuse and unify' di CLAUDE.md (2026-08-31, TASK-214/ADR-095) chiede di sistemare quando si nota.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 LegalScreen.jsx (/privacy, /cookies, /terms) usa le CSS custom properties del tema horror invece della vecchia palette beige/tan
- [ ] #2 AnalyticsConsent (banner/modale) usa la stessa palette del resto dell'app
- [ ] #3 Nessuna regressione di leggibilita'/contrasto (rispettare i token --text-danger-readable/--choice-a-text/--choice-b-text per il testo, per ADR-044)
<!-- AC:END -->
