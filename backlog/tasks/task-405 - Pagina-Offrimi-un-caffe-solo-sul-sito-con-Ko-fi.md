---
id: TASK-405
title: 'Pagina "Buy me a coffee", solo sul sito, con Ko-fi'
status: Done
assignee: []
created_date: '2026-12-26 11:00'
labels:
  - monetization
  - web
dependencies: []
priority: medium
ordinal: 305000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Chiesta dall'utente il 2026-12-26 per tutti i suoi siti. Una pagina /coffee che porta al suo Ko-fi, con link discreti in fondo alla home e nella pagina About. Non nell'app Android: Google Play non permette di portare le persone a un pagamento fuori dal suo.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 /coffee spiega che e' una mancia, non sblocca nulla, e apre Ko-fi in un'altra scheda
- [x] #2 Nell'app Android non compaiono ne' la pagina ne' i link
- [x] #3 Eventi support_page_viewed e support_link_clicked; Privacy notice aggiornata; testi solo in en.json
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-26: version 1.17.0 -> 1.18.0, versionCode unchanged (36). Checked with backend tests, lint and production build; no live browser check.
<!-- SECTION:NOTES:END -->
