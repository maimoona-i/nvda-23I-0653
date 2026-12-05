# Initial Plan

## Architecture

Build one CPU-friendly Python application image. The application will expose the student REST API and run the replay listener/operational agent automatically in replay mode. Keep model/data processing behind small internal modules so offline tests can use local fixtures without central API access. Persist idempotency state, pending submissions, receipts, and agent traces on named volumes; keep required JSONL evidence under `EVIDENCE_PATH`.

Supporting Compose services: use `mlflow-skinny` with a local file store for experiment tracking, not a separate MLflow server image; Prometheus scrapes the app, Grafana provides the operational dashboard, and Alertmanager routes configured alerts to Slack. A GitHub Actions workflow will test and build on push, then publish a versioned image on the required main/release events. Use DVC metadata and a Git-tracked in-repository local remote for the initial and changed data snapshots so a clone can retrieve those snapshot objects without external DVC storage.

Data flow: read only the supplied CSV in offline mode; select NVDA rows, validate the exact bar schema, derive next-trading-session labels without assigning a target to the final row, and evaluate chronologically. At replay, poll session state, fetch and validate the authoritative visible snapshot, compute drift and prediction/abstention, persist the exact payload before submitting, then persist receipts and operational evidence. Mature outcomes only when the next valid bar becomes visible. Never infer the next date from a calendar and never use future data.

## Services and Boundaries

- `app`: FastAPI endpoints, offline train/predict commands, replay listener, policy/tool execution, durable state, and JSONL traces.
- `mlflow`: experiment runs, parameters, metrics, lineage, and model artifacts.
- `prometheus`: scrape the required application metrics and evaluate alert rules.
- `grafana`: inspect data quality, drift, submissions, latency, and model lifecycle.
- `alertmanager`: route configured data-quality or drift alerts to the private Slack webhook.
- GitHub Actions: run tests and build images; publish versioned images without source-stored registry credentials.
- DVC: version the initial and changed training snapshots with hashes and a retrieval path that can be demonstrated.

## Three-Hour Build Order

1. 0-20 min: inspect the supplied CSV header and NVDA coverage; build schema/date/OHLCV validation and leakage-safe labels; record the data and model approach.
2. 20-45 min: train a CPU-friendly supervised baseline; add chronological holdout metrics and tests for labels, final-row handling, prediction shape, and probability bounds.
3. 45-75 min: implement the prediction contract, student endpoints, offline/replay configuration validation, and local mock-based contract tests.
4. 75-100 min: implement event polling, snapshot identity checks, idempotent submissions, durable pending payloads/receipts, evidence logs, and retry/error handling.
5. 100-125 min: add MLflow tracking, candidate quality gate/fallback tests, model reload, DVC snapshots, and provenance hashes.
6. 125-150 min: build Compose services/volumes and GitHub Actions tests/image build; verify offline startup does not call the instructor API.
7. 150-170 min: add Prometheus metrics, Grafana dashboard, Alertmanager/Slack route, and verify an actual test alert if credentials are available.
8. 170-180 min: run the documented test/train commands and Compose smoke checks, inspect secret/data exclusions, capture evidence, document limitations/challenge status, and push the verified final state.

## Risks and Mitigations

- The provided CSV may contain many symbols: inspect its header and filter `Name` to NVDA before deriving labels.
- A short lab may not permit every mandatory tool to be fully demonstrated: prioritize a working prediction/replay contract and tests, then record any incomplete requirement honestly.
- Replay events have deadlines and strict idempotency: persist payload before send, retry only identical payloads, and keep evidence upload from blocking predictions.
- Invalid or corrected snapshots can corrupt append-only assumptions: validate each authoritative snapshot and retain the original received bytes/data separately.
- Training or promotion may leak future information: use chronological splits, cutoff labels correctly, and test that the training cutoff does not exceed `as_of`.
- Secrets can leak through Git, logs, metrics, or dashboards: ignore `.env` and webhook material, redact tokens, and inspect staged files before every commit.
- DVC remote and Slack destination may not be provisioned locally: use a packaged/cache-backed data retrieval path where viable and record unavailable infrastructure rather than claiming delivery.

## Rubric Mapping

- Planning/process (10): this retained initial plan, dated evolution, justified decisions, incremental commits, and the later `challenge.md` exercise evidence.
- Data/DVC (10): validation tests, reproducible hashes, and two retrievable snapshots.
- ML design/evaluation (15): past-only labels, chronological holdout, meaningful probability metrics, and live contract behavior.
- Experiment/model lifecycle (10): MLflow lineage, reloadable artifacts, explicit quality gate, promotion and fallback evidence.
- DevOps/deployment (15): Compose networking/volumes, CI tests/build, versioned image publication, and configuration/secret hygiene.
- Agent/orchestration (15): autonomous polling/tools, idempotent authenticated submission, durable traces, and central evidence delivery.
- Monitoring/adaptation (15): real metrics/dashboard/Slack alert, measured drift trigger, retraining and gated deployment/fallback.
- Testing (5): executable focused tests and a clean fresh-build run.
- AI prompt quality/verification (5): exact prompts, factual responses, iterative requests, real command results, and reflection.

## Evolution

- 2026-12-05: Initial plan recorded before application code; at that point the repository contained only the specification and setup documentation.
- 2026-12-05: Implemented a dependency-free CSV extractor and reusable OHLCV validator; six tests pass. Permanent rules are also copied into `AGENTS.md` and `.github/copilot-instructions.md`. DVC/versioned snapshots remain the next data milestone.
- 2026-12-05: Added Make targets and a deferred, guarded DVC setup script; extraction/validation/tests run without installation. DVC initialization and both snapshots remain unexecuted until the user installs DVC manually.
- 2026-12-05: Verified `make all` on the supplied data (1,259 valid rows, zero rejected, six tests passing). The DVC target's missing-package guard was exercised; at that point no DVC state or manifest had been created yet.
- 2026-12-05: DVC v1 snapshot created and pushed to the in-repository local remote; v1 cutoff is the 80% chronological row boundary derived from the supplied data.
- 2026-12-05: DVC v2 full snapshot is recorded and tagged; both snapshot hashes are in `evidence/data_manifest.json`.
- 2026-12-05: Verified DVC reports a clean workspace, manifest SHA-256 values match both snapshots, tags are published, and a clean temporary clone restores both snapshots via `dvc pull` from the repository-local remote.
- 2026-12-05: Implemented and ran `make train` on both DVC snapshots. Five-fold expanding evaluation compared the SPEC rolling-60 baseline, logistic regression, and a shallow decision tree; baseline had the lowest Brier on both, so it is the selected serving model. Both MLflow runs, model hashes/reload, manifest provenance, and v1 fallback pointer were verified; 12 tests pass.
- 2026-12-05: Added a development-only local instructor API mock with the shared v1 and v2 evidence routes, timed event lifecycle, idempotent submissions/receipts, error injection and bar scenario switches. It refuses to enable in replay mode and uses only the local extracted CSV. All 13 mock tests pass; live localhost session/bars returned 200 and invalid bearer auth returned 401.
- 2026-12-05: Replaced baseline-as-serving with a C=0.001 strongly regularized supervised logistic model; it won both snapshots on walk-forward Brier. Added the replay listener, pending-payload recovery, raw snapshots, local/central evidence traces, and the port-8000 FastAPI health/ready/latest/metrics/status service. Verified 27 tests and a successful mock prediction (HTTP 201) plus central evidence receipt, then stopped both test servers.
- 2026-12-05: Implemented fixed PSI/KS data drift, rolling-Brier performance drift, minimum-sample retry policy, automatic retraining, quality-gate promotion/rejection, previous-model fallback, and pytest lifecycle coverage. Verification passed 32 tests and 10 subtests.
- 2026-12-05: Added a four-service Compose deployment plus dev mock, local wheels, persistent evidence/model/MLflow/Grafana volumes, monitoring configuration, container test/train commands, and GHCR CI. Verified app/Prometheus/Alertmanager/Grafana and mock startup; container tests passed and container training completed both snapshots.
- 2026-12-05: Corrected CI wheel-cache Docker context and GHCR lowercase image naming; deployment and container commands remain verified.
- 2026-12-05: Restarted the full Compose stack with the private webhook and executed a real Alertmanager-to-Slack test. Alertmanager reported ready, routed an active alert to slack, and Slack notification total was 1 with no failures. Redacted evidence is preserved under evidence/alerts/.
- 2026-12-05: Added the Modal deployment path (`deploy/modal_app.py`, Make targets, Volume persistence, secret created). The deploy attempt was blocked by the Modal workspace spend limit. The app is not running on Modal yet; tests still pass.
