---
id: TASK-286
title: Illustrazioni AI a stile coerente per ogni dilemma
status: Backlog
assignee: []
created_date: '2026-09-08 14:45'
labels:
  - content
  - design
  - ai
  - cost
dependencies: []
priority: medium
type: feature
ordinal: 182000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Generare un'illustrazione AI per ciascun dilemma morale (attualmente 115 in dilemmas_en.json, TASK-280), con uno stile visivo coerente tra tutte (stessa palette/tecnica/aspect ratio, allineato al tema horror dell'app) invece che immagini eterogenee o assenti come oggi. Le immagini vanno chiavate su dilemmaBaseId (condiviso tra dilemmas_en.json e dilemmas_it.json per doc-1) cosi' una sola immagine copre entrambe le lingue, generate una volta sola e riusate (mai rigenerate ad ogni view, vincolo costi CLAUDE.md), e servite da storage statico (S3/CloudFront, gia' in uso per il frontend). Il servizio di generazione AI da usare e' da scegliere rispettando il vincolo AWS/AI Free Tier: Groq oggi e' text-only, quindi va verificato se esiste un'opzione di image generation gratuita adeguata prima di procedere, altrimenti va fermato il lavoro e portata la scelta (costo atteso, alternative gratuite, owner, guardrail di budget, kill switch) all'utente per approvazione esplicita, come da CLAUDE.md.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Stile visivo/art direction definito e documentato (palette, tecnica, aspect ratio) cosi' tutte le immagini restano coerenti tra loro e con il tema horror dell'app
- [ ] #2 Servizio/modello di generazione immagini scelto con verifica esplicita di costo e Free Tier (CLAUDE.md); se non esiste opzione gratuita adeguata, la scelta a pagamento e' approvata esplicitamente dall'utente prima di generare qualsiasi immagine
- [ ] #3 Immagini generate una sola volta, chiavate su dilemmaBaseId condiviso EN/IT, persistite in storage statico e riusate (mai rigenerate ad ogni caricamento pagina)
- [ ] #4 Copertura: ogni dilemma attualmente servito in produzione ha un'immagine associata; il processo di aggiunta di nuovi dilemmi (es. come TASK-280) documenta il passo di generazione immagine cosi' i futuri dilemmi non restano senza
- [ ] #5 Le immagini si vedono correttamente nella UI del test/dilemma su web e Android, senza regressioni di performance percepite, con fallback sensato se un'immagine manca
<!-- AC:END -->
