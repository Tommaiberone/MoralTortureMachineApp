---
id: TASK-385
title: >-
  Confronto Duel: sfida qualcun altro in evidenza, CTA spettatori, link sfida
  unificato
status: Done
assignee: []
created_date: '2026-12-09 21:37'
updated_date: '2026-12-09 21:45'
labels:
  - feature
  - growth
  - virality
dependencies: []
priority: high
ordinal: 286000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Trovato il 2026-12-09 (piano viralita'). Il gate doc-2 'invitees creating another challenge' e' 1/54 su 90 giorni: il loop Duel non si chiude. Su 80 identita' che hanno visto il confronto, solo 4 hanno toccato 'Rematch someone else' (prompt login challenge_rematch), 1 ha fatto login. Il pulsante e' in fondo alla pagina, sotto dimensioni, prompt dell'insight e download card. Chi apre un confronto senza esserne partecipante non ha nessun invito a provare. Il blocco 'link + WhatsApp + copia link' e' copiato in ResultsScreen, ChallengeLandingScreen e ChallengeCompareScreen. La regola di login di ADR-063 (rivincita sempre con account, decisione dell'utente) resta invariata.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Per i partecipanti, il blocco 'sfida qualcun altro' compare subito sotto la percentuale di compatibilita', con testo chiaro; la chiamata resta POST /challenges/{token}/rematch con le regole di login di ADR-063
- [x] #2 Chi guarda il confronto senza esserne partecipante vede un invito a fare il test, tracciato con un evento dedicato
- [x] #3 Un componente condiviso rende link, condivisione nativa, WhatsApp e copia link, usato da risultati, landing della propria sfida e confronto
- [x] #4 pnpm lint e pnpm build:prod passano
<!-- AC:END -->

## Final Summary

<!-- SECTION:FINAL_SUMMARY:BEGIN -->
Blocco 'WHO'S NEXT?' subito sotto i due archetipi per i partecipanti (POST /challenges/{token}/rematch invariato, login ADR-063 invariato, pulsante 'Challenge someone else'); per chi non e' partecipante blocco 'YOUR TURN' con 'Get judged' verso il test (compare_spectator_cta_clicked) e is_participant su challenge_compare_viewed. Nuovo componente ChallengeLinkShare (+ css) usato da Results, Landing e Compare, al posto di tre copie divergenti; condivisione nativa per prima dove esiste. navigateToMode (utils/startMode.js) unifica la logica tutorial-o-modalita' di Home, landing SEO e CTA spettatori. Misura prima/dopo in TASK-389.
<!-- SECTION:FINAL_SUMMARY:END -->
