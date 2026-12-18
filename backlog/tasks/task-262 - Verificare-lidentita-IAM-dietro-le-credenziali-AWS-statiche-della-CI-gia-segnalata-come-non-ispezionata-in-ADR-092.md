---
id: TASK-262
title: >-
  Verificare l'identita' IAM dietro le credenziali AWS statiche della CI, gia'
  segnalata come non ispezionata in ADR-092
status: Done
assignee: []
created_date: '2026-09-04 15:04'
updated_date: '2026-12-18 18:32'
labels:
  - infra
  - security
  - decision
dependencies: []
priority: high
ordinal: 158000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente infra + verifica diretta): deploy.yml/tail-logs.yml dichiarano permissions: id-token:write ma autenticano con i secret statici AWS_ACCESS_KEY_ID/SECRET (nessun role-to-assume in nessun workflow) - il permesso OIDC dichiarato e' morto. ADR-092 aveva gia' segnalato l'identita' dietro quelle chiavi come 'not inspected here', lasciata come domanda aperta. Verifica diretta fatta ora (aws iam list-users/list-attached-group-policies --profile personal): esiste un utente IAM dedicato admin-cli (creato 2026-08-10, access key AKIAYQ72F4S2AJ34XF4N attiva) - NON e' root, ma appartiene al gruppo IAM 'admin' che ha la policy AWS-managed AdministratorAccess allegata: accesso completo e illimitato all'intero account AWS. Per esclusione (gli altri utenti sono Tommaiberone = account personale del proprietario, mtm-analytics-readonly/mtm-ops-alerts-writer/mtm-ops-readonly = utenti scoped gia' noti per gli script delle skill locali, TASK-224), admin-cli e' il candidato quasi certo per le credenziali CI, anche se il valore del secret GitHub non e' verificabile da qui per confermarlo con certezza assoluta. Anche se tecnicamente non root, una chiave statica CI con AdministratorAccess viola nella sostanza il mandato least-privilege di CLAUDE.md ('Apply least-privilege IAM to every new table/service' + evitare le credenziali root per l'automazione di routine) - un compromesso di quella chiave (leak, dipendenza compromessa nella pipeline, ecc.) darebbe controllo completo dell'account.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Verificato quale utente/ruolo IAM sta dietro AWS_ACCESS_KEY_ID/SECRET oggi (root o IAM user dedicato? quali permessi ha davvero?)
- [x] #2 Deciso se migrare a OIDC (role-to-assume, sfruttando l'id-token:write gia' dichiarato ma inutilizzato) invece delle chiavi statiche, o se restare su chiavi statiche con un IAM user scoped e la rotazione documentata - entrambe opzioni valide, ma la scelta va fatta esplicitamente
- [x] #3 Confermato (via GitHub Actions run log o rotazione della chiave) che admin-cli e' davvero l'identita' dietro AWS_ACCESS_KEY_ID/SECRET nei repo secrets
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-18: identita' verificata con una run reale (TASK-396). Non e' quella ipotizzata qui; l'esito e' stato comunicato all'utente e non e' scritto nel task perche' il repository e' pubblico. La scelta dell'AC 2 ora e' urgente: consigliato OIDC, a partire da un ruolo di sola lettura sulle due tabelle analytics.

2026-12-18: primo passo fatto, la lettura delle analytics usa OIDC senza chiavi (ADR-172). Resta: un ruolo OIDC per deploy.yml e tail-logs.yml limitato ai servizi che Terraform gestisce, una pubblicazione di prova, poi eliminare le chiavi salvate. I job con environment: prod hanno un sub diverso (repo:...:environment:prod). Da' accesso ampio, quindi serve l'ok dell'utente.

2026-12-18: fatto. Ruolo OIDC moral-torture-machine-github-deploy (backend/terraform/github_deploy.tf, ADR-173), limitato alle risorse del progetto e non modificabile da se stesso. Prova: prima pubblicazione di prova fermata da un solo permesso mancante (cognito-idp:ListUserPoolClients), seconda riuscita (run 50358173882), poi deploy.yml e tail-logs.yml passati al ruolo (run 50360293324 e 50360296608). I due secret AWS sono stati eliminati da GitHub.
<!-- SECTION:NOTES:END -->
