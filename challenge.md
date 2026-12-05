# Individualized Engineering Exercise — 23I-0653

## Exercise
Verified the completed NVDA MLOps repository against the shared specification, including supervised model provenance, replay protocol, promotion policy, deployment, monitoring, and Slack alert evidence.

## Findings and corrections
1. The initial serving selection chose the historical baseline. Verification against walk-forward Brier showed a strongly regularized logistic candidate could beat the baseline, so serving was changed to standardized logistic regression with C=0.001. v1/v2 Brier values are 0.2484/0.2482 versus baseline 0.2518/0.2514.
2. An initial replay submission used a model cutoff later than event `as_of`, causing HTTP 422. The agent now clips `trained_through` to `as_of` and removes terminal-failure pending payloads.
3. Container make support, Alertmanager environment configuration, Docker wheel context, and lowercase GHCR image naming required correction. These issues were reproduced from logs and fixed before final verification.

## Evidence
- Tests: 32 pytest tests and 10 subtests passed.
- Container: app, Prometheus, Alertmanager, Grafana, and dev mock started; app endpoint checks passed.
- Alert delivery: Alertmanager reported ready and routed a real Alertmanager API test alert to the Slack receiver. Notification total was 1; failed Slack notification totals were 0. Redacted evidence is under `evidence/alerts/`.
- Screenshot: `evidence/alerts/Screenshot from 2026-12-05 13-46-44.png` is included and logged.

## Limitation
A Prometheus rule-driven Slack delivery could not be triggered reliably within the remaining time because the offline configuration has no replay market credentials and no live validation/drift event. The manual real Alertmanager API notification is the stronger currently available executed evidence for Slack delivery. No future replay data or external truth was used.
