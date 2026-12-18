---
id: TASK-396
title: >-
  Progetto autonomo: la routine settimanale misura, decide e pubblica senza
  l'utente
status: In Progress
assignee: []
created_date: '2026-12-18 16:43'
updated_date: '2026-12-18 17:32'
labels:
  - growth
  - ci
dependencies: []
priority: high
ordinal: 297000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Richiesta dell'utente del 2026-12-18: 'devi fare tutto tu autonomamente, non voglio piu' aprire sto progetto'. Alla routine cloud mancano due cose: i dati (non ha accesso ad AWS) e la pubblicazione (le sue pull request aspettano una persona). Disegno: un workflow settimanale legge le tabelle analytics e salva solo totali dove la routine li puo' leggere; un secondo workflow unisce a main il branch della routine solo se i controlli passano, rifiuta cio' che richiede l'utente (versionCode, Terraform, dipendenze, workflow, regole degli agenti), pubblica e torna indietro se il sito non risponde. Entrambi danno piu' autonomia e richiedono l'autorizzazione dell'utente. Il repository e' pubblico: i totali sarebbero visibili a tutti.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Uno script produce i totali di crescita con un solo comando, senza dati di singole persone
- [x] #2 La routine legge ogni settimana numeri aggiornati senza credenziali AWS
- [ ] #3 Il lavoro finito della routine arriva online senza una persona, con controlli e ritorno indietro automatico
- [x] #4 versionCode, infrastruttura e dipendenze restano fuori dalla pubblicazione automatica
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-18: scripts/weekly_growth_snapshot.py pronto, 8 test, numeri uguali ad ADR-169; si usa in locale con --profile mtm-analytics-ro. I due workflow non sono stati aggiunti: il controllo dei permessi li ha bloccati (pubblicazione senza revisione; totali in un repository pubblico) e servono l'autorizzazione dell'utente. Fino ad allora la routine lavora con una pull request e le misure si fanno in locale.

2026-12-18: i due workflow sono su main con l'autorizzazione dell'utente. Regole di pubblicazione provate su 15 casi. L'esportazione dei totali si e' fermata da sola per il tipo di credenziali della pipeline (TASK-262): AC 2 resta aperto. La prova dal vivo del percorso di pubblicazione e' questo stesso commit, di soli documenti.

2026-12-18: esportazione attiva con il ruolo di sola lettura di ADR-172 (run 50350131305); i totali coincidono con la lettura locale. AC 3 si chiude quando la routine pubblica la prima modifica di codice: finora e' stato provato dal vivo solo il percorso dei documenti.
<!-- SECTION:NOTES:END -->
