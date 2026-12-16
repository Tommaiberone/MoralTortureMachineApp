---
id: TASK-260
title: >-
  AnalyticsAdminScreen: nessun titolo di pagina/SEO, e formati numero/data
  ricadono ancora su 'it'
status: To Do
assignee: []
created_date: '2026-09-04 15:03'
labels:
  - frontend
  - polish
dependencies: []
priority: low
ordinal: 156000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente frontend growth/account), due piccoli gap sull'unico screen che il product owner usa ogni giorno:
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 AnalyticsAdminScreen.jsx non renderizza mai un componente SEO/Helmet, a differenza di ogni altro screen lazy-loaded rivisto (About, PublicProfile, Challenge*, SeoLanding, NotFound impostano tutti un titolo anche quando noindex) - la navigazione client-side su /admin/analytics lascia il tab del browser con il titolo della route precedente invece di 'Analytics Center'. Aggiungere un SEO/Helmet minimo (noindex, titolo corretto)
- [ ] #2 AnalyticsAdminScreen.jsx righe 46,101: new Intl.NumberFormat(i18n.language || 'it') e la chiamata DateTimeFormat gemella ricadono entrambe su 'it', residuo da prima della policy EN-only di TASK-101 - probabilmente morto in pratica (i18n.language dovrebbe sempre essere 'en') ma va allineato, fallback a 'en' invece di 'it'
<!-- AC:END -->
