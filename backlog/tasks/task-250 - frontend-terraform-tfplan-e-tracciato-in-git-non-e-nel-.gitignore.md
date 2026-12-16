---
id: TASK-250
title: 'frontend/terraform/tfplan e'' tracciato in git, non e'' nel .gitignore'
status: To Do
assignee: []
created_date: '2026-09-04 15:01'
labels:
  - infra
  - cleanup
dependencies: []
priority: low
ordinal: 146000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente infra): confermato via git ls-files - tfplan (15KB, artefatto binario zip di Terraform, ultima modifica 4 agosto) e' tracciato in git. frontend/terraform/.gitignore esclude .terraform/, *.tfstate*, *.tfvars*, ma non tfplan/*.tfplan, quindi puo' ricomparire a ogni plan locale.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 tfplan rimosso dal tracking git (git rm --cached) e aggiunto a frontend/terraform/.gitignore
<!-- AC:END -->
