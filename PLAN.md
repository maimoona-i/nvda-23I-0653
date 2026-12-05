# Initial Plan

## Architecture

Build one CPU-friendly Python application image. The application will expose the student REST API and run the replay listener/operational agent automatically in replay mode. Keep model/data processing behind small internal modules so offline tests can use local fixtures without central API access. Persist idempotency state, pending submissions, receipts, and agent traces on named volumes; keep required JSONL evidence under `EVIDENCE_PATH`.

Supporting Compose services: MLflow tracking with persistent backend/artifacts; Prometheus scraping the app; Grafana with the required operational dashboard; Alertmanager routing configured alerts to Slack. A GitHub Actions workflow will test and build on push, then publish a versioned image on the required main/release events. Use DVC metadata and a reproducible local/package cache for the initial and changed data snapshots; do not assume a remote DVC store exists until verified.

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