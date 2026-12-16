---
id: TASK-252
title: >-
  retention_sweep Lambda non ha alcuna CloudWatch alarm, e le sue env var
  ops-alert sono codice morto
status: To Do
assignee: []
created_date: '2026-09-04 15:02'
labels:
  - infra
  - observability
dependencies: []
priority: medium
ordinal: 148000
---

## Description

<!-- SECTION:DESCRIPTION:BEGIN -->
App walkthrough TASK-190 (2026-09-04, agente infra): backend/terraform/main.tf:991-993 imposta OPS_ALERTS_TOPIC_ARN, OPS_ERROR_NOTIFICATIONS_ENABLED, OPS_ERROR_NOTIFICATION_COOLDOWN_SECONDS su aws_lambda_function.retention_sweep, ma _notify_ops_of_error (backend_fastapi.py riga 1577, chiamata solo righe 1619/1622 dal middleware di gestione eccezioni HTTP di FastAPI) non e' mai raggiungibile da retention_sweep_handler (riga 2296), che e' una semplice funzione triggerata da EventBridge senza Request/middleware FastAPI - quelle tre env var non hanno alcun effetto. Coerentemente, retention_sweep_permissions (main.tf:827-880) non concede alcun sns:Publish, a differenza di lambda_permissions dell'API principale (main.tf:779-786) - quindi anche sistemando il wiring, IAM bloccherebbe comunque. Separatamente, gli alarm lambda_errors/lambda_latency (observability.tf:63-105) sono dimensionati solo su aws_lambda_function.api.function_name, mai su retention_sweep; TASK-9 (gia' Done) ha scelto esplicitamente di limitare gli alarm a API Lambda + API Gateway, quindi questo gap sul job giornaliero di cancellazione account non era nel suo perimetro. Impatto: un job giornaliero che cancella account utente e identita' Cognito puo' fallire in silenzio - nessun alarm, nessuna email, solo una riga di log CloudWatch che nessuno guarda.
<!-- SECTION:DESCRIPTION:END -->

## Acceptance Criteria
<!-- AC:BEGIN -->
- [ ] #1 Aggiunto un CloudWatch alarm dedicato su errori/durata di retention_sweep (stesso pattern di lambda_errors/lambda_latency, dimensionato su retention_sweep invece di api)
- [ ] #2 Deciso se vale la pena collegare retention_sweep a _notify_ops_of_error (richiede refactoring: niente Request/middleware li') oppure se l'alarm CloudWatch da solo basta - se si sceglie di collegarlo, aggiunto anche sns:Publish al ruolo IAM di retention_sweep
<!-- AC:END -->
