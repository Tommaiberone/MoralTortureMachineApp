---
id: TASK-391
title: 'Duel: un link sfida giocabile da piu persone, non solo dal primo che lo apre'
status: Done
assignee: []
created_date: '2026-12-18 15:32'
updated_date: '2026-12-18 16:43'
labels:
  - virality
  - moral-duel
  - backend
dependencies: []
priority: high
ordinal: 292000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Da ADR-169 (2026-12-18). Oggi POST /challenges/{token}/join accetta un solo invitato: il secondo riceve 409 e vede un errore generico, oppure, a sfida finita, finisce sul confronto di altri due. In 90 giorni 35 dei 97 ospiti che hanno aperto un link Duel lo hanno trovato gia' preso (1 solo e' entrato); tra i 62 che lo hanno trovato libero sono entrati in 47 e hanno finito in 36. Un link mandato in un gruppo serve quindi una persona sola. Limite del dato: non si distingue un amico in piu' dalla stessa persona che riapre il link con un altro browser. Proposta: chi apre un link gia' preso gioca contro lo stesso creatore con una sfida gemella (stessi dilemmi, nuovo token), senza toccare il confronto gia' fatto.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Un secondo e un terzo ospite con identita' diverse possono giocare dallo stesso link e ognuno ottiene il proprio confronto col creatore
- [x] #2 Il confronto gia' completato resta invariato e nessun ospite vede risposte, email o ID degli altri
- [x] #3 La regola di login di ADR-063 resta: prima interazione anonima, dalla seconda serve l'account
- [x] #4 Idempotente: riaprire il link riporta lo stesso ospite alla sua sfida; scadenza e cancellazione account valgono anche per le sfide gemelle
- [x] #5 API additiva: l'APK 1.14.0 continua a funzionare; web e app usano il nuovo flusso nel codice
- [x] #6 Analytics: si conta quanti ospiti genera ogni link, senza token negli eventi
- [x] #7 Test backend e pnpm lint/build:prod passano; nessuna nuova risorsa AWS
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-18: fatto (ADR-170). Dal secondo ospite in poi lo stesso link crea una sfida gemella; il creatore vede la classifica degli ospiti e puo' rimandare lo stesso link senza login. Massimo 50 ospiti per link. Verifiche: 60 test Duel (14 nuovi, con tabella in memoria), 89 analytics, 25 utenti, lint e build:prod. Nessuna prova in un browser o su un telefono reale. Versione 1.14.0 -> 1.15.0, versionCode 34 invariato: il web ha il nuovo flusso col deploy, Android solo con un rilascio da confermare. Limite accettato: per i link nati prima di questo deploy il primo ospite non compare nella classifica.

2026-12-18: giro completo via HTTP su tabelle DynamoDB simulate con moto (schema letto da Terraform): creatore, tre ospiti sullo stesso link, spettatore e app 1.14.0 (409). Risultati corretti; le righe degli ospiti non contengono identita' e scadono tutte.
<!-- SECTION:NOTES:END -->
