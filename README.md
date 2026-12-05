# NVDA Market Intelligence

## Overview
An auditable, self-operating NVDA next-session direction service. This is a simulated research system, not investment advice or an order-execution service. The assignment contract is [docs/SPEC.md](docs/SPEC.md).

## Quick start
Install project dependencies manually with `python -m pip install -r requirements.txt` when network access permits. For the data step, run `make data` to extract and validate the supplied local CSV. The raw input must be present at `data/raw/all_stocks_5yr.csv`.

## Test
Run `make test` for the pytest suite. Run `make all` to extract, validate, and test the data pipeline.

## Train
Run `make train` to build past/current-only OHLCV features, evaluate the 60-label baseline, a strongly regularized standardized logistic regression (C=0.001), and a shallow decision tree with five expanding time-series folds, then fit and track v1/v2 artifacts in the local MLflow file store. The baseline remains a comparison only; the lowest-Brier genuine supervised candidate becomes serving. The command writes versioned joblib models, serving/fallback pointers, and `evidence/model_manifest.json`. v1/v2 supervised Brier scores are 0.2484/0.2482, versus baseline scores 0.2518/0.2514.

## Local Mock
Run `make data` first, then `make mock-api`. This starts the development-only mock at `http://127.0.0.1:8100` with bearer token `local-mock-token`; use `MOCK_CUTOFF_DATE` to choose the last warm-up date. It is explicitly disabled unless `ENABLE_INSTRUCTOR_MOCK=1` and refuses to start when `DATA_MODE=replay`. It reads only `data/nvda.csv` and never contacts the instructor service.

Development scenario environment switches: `MOCK_MALFORMED_ROWS=null_close,duplicate_date,negative_volume,invalid_ohlc`, `MOCK_REPAIR_BAR=1`, `MOCK_PRICE_SHIFT=1.2`, `MOCK_VOLATILITY_SHIFT=2`, `MOCK_VOLUME_SHIFT=3`, optional `MOCK_SHIFT_AFTER_DATE=YYYY-MM-DD`, `MOCK_TRANSIENT_STATUS=429` or `503`, and `MOCK_TRANSIENT_COUNT=1`. Shift values multiply only existing local CSV values after the cutoff; these are mock-only perturbations, not replay data. `MOCK_MARKET_API_TOKEN`, `MOCK_SESSION_ID`, `MOCK_WAIT_SECONDS`, `MOCK_OPEN_SECONDS`, `MOCK_CLOSED_SECONDS`, `MOCK_POLL_SECONDS`, `MOCK_HOST`, and `MOCK_PORT` configure the local mock.

## Docker Compose
Run `docker compose up --build -d` for app:8000, Prometheus:9090, Alertmanager:9093, and Grafana:3000. Start the local instructor mock with `docker compose --profile dev up -d mock` on port 8100. Runtime configuration is read only from `.env`; copy `.env.example` to `.env` and leave `DATA_MODE=offline` locally. The app, models, MLflow store, evidence, and Grafana use named volumes.

Container commands:
- `docker compose exec app make test`
- `docker compose exec app make train`
- `docker compose ps`

## Architecture
Planned. See [PLAN.md](PLAN.md) for the initial architecture and build sequence.

## Agent states
To be defined with the replay listener implementation; contract states include WAITING, OPEN, CLOSED, and FINISHED.

## Limitations
Predictions are uncertain estimates based only on available historical data. Market conditions and input quality can change; the service cannot guarantee returns and does not execute trades. Replay mode must use only the instructor-visible snapshot and must not use future data.

## Drift and Adaptation
Data drift compares return, 20-session volatility, and volume distributions with fixed PSI 0.25 / KS 0.10 thresholds and 60-sample windows. Performance drift uses rolling matured-outcome Brier with 30-sample minimum and fixed 0.30 threshold. An actionable alert starts TRAIN, gated QUALITY_CHECK, then PROMOTE or REJECT evidence; insufficient data logs RETRAIN_REQUESTED as BLOCKED.

## Development Log
- 2026-12-05: Downloaded and read the complete source-of-truth specification into `docs/SPEC.md`. Files changed: `docs/SPEC.md`. Verification: `wc -l -c docs/SPEC.md` returned `273 37810 docs/SPEC.md`; the complete 273-line file was opened and read.
- 2026-12-05: Initialized Git on `main` and verified private/runtime data exclusions. Files changed: `.gitignore`, `CLAUDE.md`, `README.md`, `docs/SPEC.md`, `prompts.jsonl`. Verification: `git init -b main` succeeded; `git check-ignore -v data/raw/all_stocks_5yr.csv .env` matched `data/raw/` and `.env` rules.
- 2026-12-05: Recorded the initial architecture, services, 180-minute build order, risks, and rubric mapping; added decision-record headings and initial constraints. Files changed: `PLAN.md`, `DECISIONS.md`, `README.md`. Verification: `git diff --check` passed and heading checks for Architecture, Three-Hour Build Order, Evolution, Choices, and Policy Rationale all passed.
- 2026-12-05: Added standard-library NVDA extraction and reusable OHLCV validation; copied permanent rules to `AGENTS.md` and `.github/copilot-instructions.md`, corrected P001's tool label, and recorded this request as P002. Files changed: `src/__init__.py`, `src/data_pipeline.py`, `src/validation.py`, `tests/test_validation.py`, `AGENTS.md`, `.github/copilot-instructions.md`, `prompts.jsonl`, `README.md`, `PLAN.md`, `DECISIONS.md`. Verification: `/usr/bin/python3.12 -m unittest discover -s tests -v` passed all 6 tests.
- 2026-12-05: Added Make targets, dependency list using `mlflow-skinny`, and executable deferred DVC workflow script; documented manual setup and local-remote rationale. Files changed: `.gitignore`, `Makefile`, `requirements.txt`, `scripts/dvc_setup.sh`, `README.md`, `PLAN.md`, `DECISIONS.md`, `prompts.jsonl`. Verification: `make PYTHON=/usr/bin/python3.12 all` extracted 1,259 rows (`2013-02-08` to `2018-02-07`), validated 1,259 with 0 rejected, and passed all 6 tests; CSV contract check passed; `bash -n scripts/dvc_setup.sh` passed; `make dvc-setup` stopped before DVC initialization with the expected manual-install message because `dvc` was absent.
- 2026-12-05: Created DVC v1 training snapshot through 2017-02-07 (1007 rows, SHA-256 4f32dd795f7c8461dcae31b92011f9fd0009e8954c9dba4c927345a803221f11); local remote is Git-tracked for fresh-clone retrieval.
- 2026-12-05: Created DVC v2 full-data snapshot (1259 rows, SHA-256 7d6111d0d9ec78b6b310038e1a65dd78ac76769dde5d3c96e46cdef531e17d48); manifest records both snapshot hashes.
- 2026-12-05: Verified DVC status, both manifest hashes and snapshot row/date metadata, DVC object MD5/size, published `data-v1`/`data-v2` tags, and fresh-clone `dvc pull`. Files changed: `README.md`, `PLAN.md`, `DECISIONS.md`, `prompts.jsonl`. Verification: project-venv `dvc status` reported `Data and pipelines are up to date`; fresh-clone pull restored both snapshots and SHA-256 values matched the manifest; both tags and `main` were present on origin.
- 2026-12-05: Added walk-forward ML evaluation and two-version MLflow training; selected models by lowest Brier across baseline, logistic regression, and shallow tree. Files changed: `src/ml_pipeline.py`, `src/model_types.py`, `tests/test_ml_pipeline.py`, `Makefile`, `models/`, `evidence/model_manifest.json`, `mlruns/`, `README.md`, `PLAN.md`, `DECISIONS.md`, `prompts.jsonl`. Verification: `make PYTHON=.venv/bin/python train` completed v1/v2 with MLflow run IDs `48a782214a964fcbbe52cbe8db5877f5` and `c67cfd817f944180bcc672387acd3f5d`; all 12 tests passed; both model artifacts reloaded and matched manifest hashes, MLflow params/artifacts matched provenance, and serving/fallback pointer hashes passed.
- 2026-12-05: Added an isolated local instructor API mock with deterministic WAITING/OPEN/CLOSED/FINISHED progression, v1/v2 endpoint contracts, scenario switches, and localhost launcher. Files changed: `src/mock_instructor_api.py`, `tests/test_mock_instructor_api.py`, `Makefile`, `README.md`, `PLAN.md`, `DECISIONS.md`, `prompts.jsonl`. Verification: `make PYTHON=.venv/bin/python test` passed 25 tests, including all 13 mock contract tests; `compileall`, `git diff --check`, and Pylance diagnostics passed; live `make mock-api` smoke check returned HTTP 200 for session and bars and HTTP 401 for a wrong token, then the server was stopped.
- 2026-12-05: Updated README with supervised model selection and student replay service commands. Files changed: `README.md`. Verification: N/A
- 2026-12-05: Replaced the baseline serving choice with a genuine strongly regularized standardized logistic regression (C=0.001). Files changed: `src/ml_pipeline.py`, `src/agent.py`, `src/service.py`, `tests/test_agent_service.py`, model artifacts, manifest and MLflow runs. Verification: `make PYTHON=.venv/bin/python train` selected the logistic model for v1/v2; v1/v2 Brier 0.2484/0.2482 versus baseline 0.2518/0.2514 and tree 0.2762/0.2701. `make PYTHON=.venv/bin/python test` passed 27 tests; `git diff --check` passed. Local mock replay accepted an exact prediction payload with HTTP 201 and receipt `833e9391b6b6482a8906e20debd9bc78`; agent evidence and pending-payload checks passed; both port-8100 and port-8000 processes were stopped.
- 2026-12-05: Added fixed PSI/KS data drift and rolling-Brier performance drift, automatic retraining requests, quality-gate promotion/rejection, previous-model fallback, and pytest lifecycle coverage. Files changed: `src/drift.py`, `src/agent.py`, `tests/test_drift_lifecycle.py`, `Makefile`, `DECISIONS.md`, `README.md`, `requirements.txt`. Verification: `make PYTHON=.venv/bin/python test` passed 32 tests with 10 subtests; `git diff --check` passed. No external replay or market API was contacted.
- 2026-12-05: Added Dockerfile, Compose stack, offline wheel cache installation, Prometheus/Alertmanager/Grafana provisioning, dev mock profile, named volumes, `.env.example`, and GHCR CI workflow. Files changed: `Dockerfile`, `compose.yaml`, `.env.example`, `.dockerignore`, `monitoring/`, `.github/workflows/ci.yml`, `scripts/`. Verification: `docker compose config -q` passed; app/Prometheus/Alertmanager/Grafana and dev mock containers started; all app endpoints returned 200/404 as specified; container `make test` passed 32 tests and container `make train` completed v1/v2 logistic selection.
- 2026-12-05: Verified Compose startup and container test/train commands. Fixed CI Docker context by generating runtime wheels before Docker build and normalizing the GHCR image name to lowercase. Verification: container tests passed 32 tests; container training completed v1/v2; Docker build and GHCR login passed before the repository-name correction.
- 2026-12-05: Restarted the full Compose stack with the private runtime Slack webhook and triggered a real Alertmanager test alert. Alertmanager accepted it, routed it to receiver `slack`, reported cluster ready, and exposed Slack notification counter `1` with no Slack failures. Files changed: `scripts/alertmanager_entrypoint.sh`, `evidence/alerts/`. Verification: app/Prometheus/Alertmanager/Grafana restarted successfully; app health returned HTTP 200; active-alert API contained fingerprint `b51eeab99cac9c07`; status API redacted `api_url` as `<secret>`. The webhook is not stored in evidence or Git.
