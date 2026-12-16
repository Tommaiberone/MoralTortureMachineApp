---
id: TASK-254
title: >-
  API Gateway CORS: max_age=0 forza preflight OPTIONS su ogni chiamata reale,
  piu' origin CORS stale con credentials abilitate
status: To Do
assignee: []
created_date: '2026-09-04 15:02'
labels:
  - infra
  - cost
  - security
dependencies: []
priority: low
ordinal: 150000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente infra), due problemi CORS correlati nello stesso blocco: main.tf:1034-1040 imposta allow_headers=[*] e max_age=0. Siccome il frontend manda header non-'simple' su quasi ogni richiesta (X-Anonymous-User-Id, X-Session-Id, Authorization), quasi ogni chiamata reale richiede un preflight CORS, e max_age=0 dice esplicitamente ai browser di non cachearlo mai - quindi ogni richiesta reale raddoppia in OPTIONS+reale contro lo stesso Lambda/API Gateway, in un progetto esplicitamente attento ai costi Free Tier (CLAUDE.md). Separatamente, variables.tf:62-70 cors_allowed_origins include https://tommaiberone.github.io e http://localhost:3000, nessuno dei due appare altrove nel repo (nessun deploy GitHub Pages esiste, la porta reale del dev server, 5173, e' gia' elencata separatamente); con allow_credentials=true (main.tf:1035), ogni origin nella lista puo' fare richieste cross-origin con credenziali - un vecchio username GitHub morto in quella lista e' superficie d'attacco facilmente rimovibile se mai reclamato da qualcun altro.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 max_age impostato a un valore non-zero ragionevole (es. 300-3600s) cosi' i browser possono cachare il preflight
- [ ] #2 https://tommaiberone.github.io e http://localhost:3000 rimossi da cors_allowed_origins se confermati non piu' in uso
<!-- AC:END -->
