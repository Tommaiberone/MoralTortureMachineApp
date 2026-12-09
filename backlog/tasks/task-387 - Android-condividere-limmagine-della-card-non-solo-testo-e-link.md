---
id: TASK-387
title: 'Android: condividere l''immagine della card, non solo testo e link'
status: To Do
assignee: []
created_date: '2026-12-09 21:44'
labels:
  - android
  - virality
  - native
dependencies: []
priority: medium
ordinal: 288000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
Da TASK-384 (2026-12-09): nell'app Android le card (risultato, Duel, Daily, recap Party) ora si condividono come testo con link tramite @capacitor/share, perche' la WebView non supporta navigator.share({files}) ne' <a download>. Per allegare anche l'immagine serve scriverla su file: @capacitor/filesystem (plugin ufficiale, gratuito) in Directory.Cache, poi Share.share({ files: [uri], text }). E' una modifica nativa (nuovo plugin, cap sync): richiede un APK nuovo e quindi la conferma del versionCode.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Su Android la condivisione di una card allega il PNG e il testo con il link
- [ ] #2 Il file temporaneo viene scritto nella cache dell'app, non in una cartella pubblica
- [ ] #3 Nessun nuovo permesso Android richiesto
- [ ] #4 pnpm lint, pnpm build:prod e la build APK in CI passano
<!-- AC:END -->
