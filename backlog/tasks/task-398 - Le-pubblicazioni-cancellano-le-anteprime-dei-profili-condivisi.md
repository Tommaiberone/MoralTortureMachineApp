---
id: TASK-398
title: Le pubblicazioni cancellano le anteprime dei profili condivisi
status: In Progress
assignee: []
created_date: '2026-12-18 17:58'
labels: []
dependencies: []
priority: high
ordinal: 299000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Trovato il 2026-12-18 leggendo i log di deploy.yml: 'aws s3 sync dist/ --delete' cancella anche og/profiles/*.html, le anteprime per WhatsApp e simili scritte dall'API alla creazione di un profilo (TASK-30). In otto pubblicazioni tra ottobre e dicembre ne sono sparite da 7 a 59 per volta. Dopo ogni pubblicazione chi riceve un link vede l'anteprima generica invece dell'archetipo. La cancellazione accidentale era anche l'unica che toglieva l'anteprima di un profilo eliminato, quindi serve una rimozione esplicita.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 La pubblicazione non cancella og/profiles/
- [ ] #2 Cancellando l'account, o alla scadenza del profilo, sparisce anche la sua anteprima (test)
- [ ] #3 Le anteprime rimaste scadono dopo 365 giorni
- [ ] #4 Verificato nel log di una pubblicazione che nessuna anteprima viene cancellata
<!-- AC:END -->
