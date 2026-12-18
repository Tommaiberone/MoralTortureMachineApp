---
id: TASK-397
title: >-
  Deploy: installare le dipendenze esatte dal lockfile (pnpm 8 non legge
  pnpm-lock.yaml v9)
status: To Do
assignee: []
created_date: '2026-12-18 17:18'
labels:
  - ci
  - technical-debt
dependencies: []
priority: medium
ordinal: 298000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Trovato il 2026-12-18 con TASK-396. deploy.yml usa pnpm 8 con --no-frozen-lockfile: pnpm 8 rifiuta il lockfile attuale (ERR_PNPM_LOCKFILE_BREAKING_CHANGE), quindi ogni deploy risolve di nuovo le versioni invece di usare quelle provate in locale. Una dipendenza aggiornata puo' arrivare in produzione, anche nell'app Android, senza che nessuno l'abbia scelta. routine-publish.yml usa per ora gli stessi valori di deploy.yml, cosi' controlla cio' che verra' pubblicato.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 deploy.yml e routine-publish.yml usano una versione di pnpm compatibile col lockfile e --frozen-lockfile
- [ ] #2 Build web e Android verdi con le versioni del lockfile
<!-- AC:END -->
