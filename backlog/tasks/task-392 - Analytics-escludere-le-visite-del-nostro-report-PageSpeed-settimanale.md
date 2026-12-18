---
id: TASK-392
title: 'Analytics: escludere le visite del nostro report PageSpeed settimanale'
status: Done
assignee: []
created_date: '2026-12-18 15:33'
updated_date: '2026-12-18 16:06'
labels:
  - analytics
  - bug
dependencies: []
priority: medium
ordinal: 293000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Da ADR-169 (2026-12-18). Ogni settimana growth-intelligence.yml fa caricare home e landing SEO a PageSpeed Insights (mobile e desktop): ogni caricamento esegue il JS e crea un'identita' nuova con un solo evento, circa 14 a settimana, 178 in 13 settimane. KNOWN_AUTOMATION_SIGNATURES non le riconosce. Gonfiano nuovi utenti e denominatori D1/D7 e falsano le landing SEO: /ethical-dilemmas sembrava rotta (64 ingressi, 1 gioco) quando 51 di quei 64 ingressi erano il report. Riconoscibili nello storico: identita' nate entro pochi minuti dall'avvio del workflow, solo eventi di visualizzazione, fuso America/Los_Angeles o PST8PDT.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [x] #1 Le pagine controllate dal report non mandano piu' eventi analytics (es. parametro nell'URL controllato che il client riconosce)
- [x] #2 Una run del report dopo il fix non crea identita' nuove nelle tabelle analytics
- [x] #3 Test o verifica che un visitatore normale continua a essere tracciato
<!-- AC:END -->

## Implementation Notes

<!-- SECTION:NOTES:BEGIN -->
2026-12-18: il report aggiunge mtm_audit=1 agli URL che controlla e il client non manda eventi quando lo trova; test sugli URL in scripts/test_growth_intelligence.py. AC 2 si verifica con una run reale del report dopo il deploy.

2026-12-18, verifica reale: report lanciato a mano dopo il deploy (run 50332966047, 16:00-16:03 UTC). PageSpeed ha misurato home e landing, mobile e desktop; nelle tabelle analytics 0 identita' nuove nella finestra 16:00-16:12 (prima erano circa 14 a run). Un URL normale o con soli parametri utm resta tracciato.
<!-- SECTION:NOTES:END -->
