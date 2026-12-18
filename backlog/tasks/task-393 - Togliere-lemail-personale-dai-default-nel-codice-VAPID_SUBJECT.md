---
id: TASK-393
title: Togliere l'email personale dai default nel codice (VAPID_SUBJECT)
status: Backlog
assignee: []
created_date: '2026-12-18 15:33'
labels:
  - privacy
  - tech-debt
dependencies: []
priority: low
ordinal: 294000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Trovato il 2026-12-18. backend_fastapi.py ha l'email personale come default di VAPID_SUBJECT e backend/terraform/main.tf la imposta in tre Lambda; arriva ai servizi push dei browser come contatto tecnico. Il controllo privacy delle sessioni Claude blocca i comandi shell che toccano quel file: il 2026-12-16 la routine settimanale non ha potuto compilare ne' testare il backend. VAPID accetta anche un URL https come contatto.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Nessuna email personale nel codice backend e nei file Terraform; il contatto VAPID e' l'URL pubblico del sito o una variabile
- [ ] #2 Le push continuano a partire dopo il deploy
<!-- AC:END -->
