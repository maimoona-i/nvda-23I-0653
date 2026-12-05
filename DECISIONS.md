# Decisions

## Choices

- Treat `docs/SPEC.md` as the sole interface-contract source; examples are illustrative, not replay data.
- Keep the planned runtime CPU-friendly and dependency-light; use one application image with supporting services in Compose.
- Keep offline testing isolated from the instructor API and use local fixtures/mock responses for contract tests.
- Defer model features, thresholds, and promotion criteria until the supplied data and past-only validation can be measured; freeze justified criteria in code before replay.
- Use Python's standard-library `csv` module for extraction and validation to avoid extra runtime dependencies for this data step.
- Use `mlflow-skinny` with a local file store rather than the full MLflow server image, reducing image and service complexity while retaining the required local run/artifact tracking.
- Put DVC's local remote under `dvc_storage/` and commit its objects with the snapshot metadata. The remote URL is repository-relative, allowing a fresh clone to run `dvc pull` without a separate external storage service; this remains a planned behavior until the user runs the DVC script.
- Keep `data/nvda.csv` ignored and reproducibly generate it with `make data`; the raw 29 MB source remains excluded, while DVC snapshots will be recorded separately after manual DVC installation.
- Build each feature from bars through the prediction session only: 1/5/10-session close returns, 10/20-session return volatility, log-volume change, high-low range, intraday return, and overnight gap. Label each row from the next observed session close, ties as 0, and omit the final unlabeled bar.
- Use five expanding `TimeSeriesSplit` folds without shuffling. Compare the SPEC trailing-60-label clipped historical UP fraction, standardized logistic regression, and a depth-3 decision tree with at least 20 samples per leaf. Select the lowest out-of-fold Brier score because probability quality is the primary scoring objective.
- Deployment uses only python:3.12-slim, prom/prometheus, prom/alertmanager, and grafana/grafana. The app carries mlflow-skinny locally and installs runtime packages strictly from the wheel cache. DVC is excluded from the container runtime requirements. Named volumes persist evidence, models, MLflow, and Grafana state.
- Alertmanager receives `SLACK_WEBHOOK_URL` only at runtime and generates a local config with an empty/non-public loopback fallback; no webhook credential is stored in Git or monitoring source. Grafana dashboard panels cover validation, drift, submissions, latency, and model retrains.

## Risks

- The CSV may contain multiple tickers and requires NVDA-only filtering.
- Slack infrastructure availability is not yet verified; delivery/access cannot be claimed until exercised.
- Replay timing, malformed snapshots, and retries make persistence and strict idempotency correctness-critical.
- The three-hour build window is tight relative to the required service/tool breadth; prioritize functioning evidence over file-presence claims.
- Earlier in the workflow DVC was absent and the user requested manual installation, so initialization was deferred to `scripts/dvc_setup.sh`. The user subsequently ran that script; this was verified on 2026-12-05.
- The DVC local-remote retrieval flow was initially unverified. It was later verified with `dvc status` and a temporary fresh clone whose removed snapshot outputs were restored by `dvc pull`; manifest hashes matched the restored files.
- MLflow 3.18 rejects its file store by default; the trainer explicitly sets `MLFLOW_ALLOW_FILE_STORE=true` to honor the requested local file-store workflow.
- A first artifact reload check found the baseline model class had been serialized under `__main__`; moving it to `src/model_types.py` made both versioned joblib artifacts importable and reloadable.
- Keep the instructor API mock in `src/mock_instructor_api.py` and require both `ENABLE_INSTRUCTOR_MOCK=1` and `DATA_MODE=offline`; this keeps local contract tests separate and prevents accidental mock use in replay. The mock reads only `data/nvda.csv` and does not issue outbound requests.
- Mock-only market shifts multiply or widen existing local bars; they are explicit development perturbations and are never enabled in replay.

## Bugs and Debugging

- Replay model cutoff bug: v2 trained through 2018-02-07 was initially submitted with as_of 2018-02-06, causing mock HTTP 422. The agent now clips the submitted cutoff to as_of for both PREDICTED and ABSTAINED payloads and removes terminal-failure pending payloads. A corrected mock run then returned HTTP 201 and a receipt.

## Policy Rationale

- Future rows, future labels, external market data during replay, and invented verification results are prohibited.
- Credentials stay outside Git, including `.env` and Slack webhook material; logs and metrics must not include tokens.
- Predictions must remain explicitly uncertain research outputs and must not be presented as trading advice or guaranteed returns.
- Use an in-repository DVC remote (`dvc_storage`) and include its small NVDA snapshot objects in Git. This is chosen so a fresh clone contains the local remote content and can retrieve tracked snapshots without relying on an unavailable external DVC service.
- Data drift uses return, 20-session rolling volatility, and volume distributions. The minimum window is 60 bars per reference/current sample; PSI threshold is 0.25 and KS statistic threshold is 0.10. A return, volatility, or volume threshold breach triggers retraining.
- Performance drift uses rolling Brier over up to 60 matured outcomes and requires at least 30 outcomes. The fixed threshold is 0.30; malformed bars remain validation failures, not drift proof.
- Retraining requires at least 60 visible valid observations. Promotion requires candidate Brier not above incumbent Brier +0.02 and baseline Brier +0.005. Promotion records version/hash/MLflow run; rejection keeps incumbent; failed retraining falls back to previous hash-verified model.

- Slack delivery was verified with a real Alertmanager API test alert after restarting the private runtime configuration. Alertmanager accepted and routed the alert to the slack receiver, Slack notification total increased to 1, and no Slack failure reason was reported. Evidence under evidence/alerts/ is redacted and contains no webhook URL or credential material.

- AI reflection: The assistant initially missed the explicit serving-model requirement and allowed baseline selection to remain as an old decision; this was caught through a direct v1/v2 manifest review and corrected to supervised logistic serving. Slow package installs were initially handled with manual-install/deferred-DVC choices, then later completed with cached wheels. Alertmanager delivery was initially only API-tested; a live Prometheus-rule-driven Slack delivery was not attempted after the remaining-time guard because the offline mode has no replay validation/drift event. The manual real Alertmanager test and Slack screenshot remain the executed evidence.

- Modal deployment (2026-12-05): one ASGI function with `min_containers=1` and `max_containers=1` serves the API and hosts the replay poller. Modal keeps the container alive (`timeout` limits each request, not the container) and replaces a container that fails. `max_containers=1` prevents two pollers. A 30-minute `watchdog` cron also pings `/health`. CPU 0.125 and 256 MiB keep the cost to about $1.35 per week (estimate). `evidence/`, `models/` and `mlruns/` are on a Modal Volume, committed every 30 s.
- Risk: `ReplayAgent.last_event_id` is in-memory, so a restart during an OPEN event could resubmit that event. Mitigation without changing `src/`: the wrapper restores `last_event_id` and `last_receipt_id` from the last 200/201 record for the current `SESSION_ID` in the persisted `predictions.jsonl`. The existing pending-payload recovery resends the identical canonical payload. Risk that remains: a redeploy can briefly overlap the old and new containers, and a write made less than 30 s before a crash may not have been committed to the Volume. Both cases depend on the instructor API treating identical payloads idempotently.
- `DATA_MODE` is chosen at deploy time (`MODAL_DATA_MODE`, default offline) through a non-secret override that is listed after the `.env` secret. `EVIDENCE_PATH` is overridden to the Volume-backed `/app/evidence`. The secret holds only the 6 requested keys and was created from a temporary JSON file with owner-only permissions, deleted afterwards. No values were printed.
- Blocker: the first `modal deploy` was rejected with `Workspace ... has exceeded its spend limit`. The deployment was not executed, so no endpoint URL or `/health` check is claimed. The workspace spend limit must be raised in Modal billing before running `make modal-deploy`.
