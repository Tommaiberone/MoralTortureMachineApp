---
id: TASK-382
title: >-
  Gate result-to-share: separare chi entra dalle landing SEO dal resto del
  traffico
status: Backlog
assignee: []
created_date: '2026-12-09 21:06'
updated_date: '2026-12-18 15:34'
labels:
  - growth
  - analytics
dependencies: []
documentation:
  - backlog/docs/doc-2
priority: low
ordinal: 283000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Trovato nell'analisi analytics del 2026-12-09 (ADR-167). Il result-to-share e' sceso a 29/470 = 6,2% nei 30gg (11,0% il 2026-11-13). Non e' perdita di eventi dal fix di backoff TASK-379: challenge_created, scritto dal server, cala in parallelo a share_clicked (web: 21, 16, 7, 8 identita' a settimana dal 2026-11-09). Buona parte del calo e' mix di traffico: le nuove identita' web il cui primo evento e' seo_landing_viewed sono passate da 19-34 a settimana (ottobre) a 52 e 91 (settimane del 23/11 e 30/11), e condividono l'1,3% dei risultati (1/78) contro il 6,7% del resto (17/252). Anche il resto scende (11,1% -> 6,7%), ma z = 1,8, non significativo. Il gate doc-2 letto in aggregato (pannello Growth gates di TASK-305, run analytics-optimize) mescola quindi due popolazioni diverse e piu' cresce la SEO piu' il numero si abbassa senza che il prodotto sia cambiato. Stesso problema che TASK-306 AC#4 descrive per la piattaforma.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Il pannello Growth gates (o la sua sezione funnel) mostra il result-to-share anche per canale d'ingresso: landing SEO, invito Duel/Party, resto
- [ ] #2 Il segmento si calcola dal primo evento dell'identita' gia' raccolto (seo_landing_viewed, challenge_opened, party_room_joined), senza nuovi eventi client ne' dati personali
- [ ] #3 Una run di analytics-optimize puo' leggere il gate sul solo traffico non-SEO e confrontarlo con le run precedenti
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-18 (ADR-169): correzione. I 19-34 ingressi SEO a settimana sono di fine ottobre-meta' novembre, non di ottobre, e comprendono circa 12 visite a settimana del nostro report PageSpeed (TASK-392). Valori veri: 40, 79, 62 nelle settimane del 23/11, 30/11, 07/12. Negli ultimi 30 giorni iniziano come gli altri (74% contro 76%) ma finiscono meno (45% contro 61%).

2026-12-30: il riepilogo settimanale separa gia' chi arriva da Google (`entryPoints`), anche per pagina. Resta da fare solo la dashboard.
<!-- SECTION:NOTES:END -->
