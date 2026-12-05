# NVDA Market Intelligence

## Overview
An auditable, self-operating NVDA next-session direction service. This is a simulated research system, not investment advice or an order-execution service. The assignment contract is [docs/SPEC.md](docs/SPEC.md).

## Quick start
Install project dependencies manually with `python -m pip install -r requirements.txt` when network access permits. For the data step, run `make data` to extract and validate the supplied local CSV. The raw input must be present at `data/raw/all_stocks_5yr.csv`.

## Test
Run `make test` for the standard-library unit suite. Run `make all` to extract, validate, and test the data pipeline.

## Train
Not implemented yet. A reproducible training command will be documented after the training pipeline is built.

## Architecture
Planned. See [PLAN.md](PLAN.md) for the initial architecture and build sequence.

## Agent states
To be defined with the replay listener implementation; contract states include WAITING, OPEN, CLOSED, and FINISHED.

## Limitations
Predictions are uncertain estimates based only on available historical data. Market conditions and input quality can change; the service cannot guarantee returns and does not execute trades. Replay mode must use only the instructor-visible snapshot and must not use future data.

## Development Log
- 2026-12-05: Downloaded and read the complete source-of-truth specification into `docs/SPEC.md`. Files changed: `docs/SPEC.md`. Verification: `wc -l -c docs/SPEC.md` returned `273 37810 docs/SPEC.md`; the complete 273-line file was opened and read.
- 2026-12-05: Initialized Git on `main` and verified private/runtime data exclusions. Files changed: `.gitignore`, `CLAUDE.md`, `README.md`, `docs/SPEC.md`, `prompts.jsonl`. Verification: `git init -b main` succeeded; `git check-ignore -v data/raw/all_stocks_5yr.csv .env` matched `data/raw/` and `.env` rules.
- 2026-12-05: Recorded the initial architecture, services, 180-minute build order, risks, and rubric mapping; added decision-record headings and initial constraints. Files changed: `PLAN.md`, `DECISIONS.md`, `README.md`. Verification: `git diff --check` passed and heading checks for Architecture, Three-Hour Build Order, Evolution, Choices, and Policy Rationale all passed.
- 2026-12-05: Added standard-library NVDA extraction and reusable OHLCV validation; copied permanent rules to `AGENTS.md` and `.github/copilot-instructions.md`, corrected P001's tool label, and recorded this request as P002. Files changed: `src/__init__.py`, `src/data_pipeline.py`, `src/validation.py`, `tests/test_validation.py`, `AGENTS.md`, `.github/copilot-instructions.md`, `prompts.jsonl`, `README.md`, `PLAN.md`, `DECISIONS.md`. Verification: `/usr/bin/python3.12 -m unittest discover -s tests -v` passed all 6 tests.
- 2026-12-05: Added Make targets, dependency list using `mlflow-skinny`, and executable deferred DVC workflow script; documented manual setup and local-remote rationale. Files changed: `.gitignore`, `Makefile`, `requirements.txt`, `scripts/dvc_setup.sh`, `README.md`, `PLAN.md`, `DECISIONS.md`, `prompts.jsonl`. Verification: `make PYTHON=/usr/bin/python3.12 all` extracted 1,259 rows (`2013-02-08` to `2018-02-07`), validated 1,259 with 0 rejected, and passed all 6 tests; CSV contract check passed; `bash -n scripts/dvc_setup.sh` passed; `make dvc-setup` stopped before DVC initialization with the expected manual-install message because `dvc` was absent.
- 2026-12-05: Created DVC v1 training snapshot through 2017-02-07 (1007 rows, SHA-256 4f32dd795f7c8461dcae31b92011f9fd0009e8954c9dba4c927345a803221f11); local remote is Git-tracked for fresh-clone retrieval.
- 2026-12-05: Created DVC v2 full-data snapshot (1259 rows, SHA-256 7d6111d0d9ec78b6b310038e1a65dd78ac76769dde5d3c96e46cdef531e17d48); manifest records both snapshot hashes.
- 2026-12-05: Verified DVC status, both manifest hashes and snapshot row/date metadata, DVC object MD5/size, published `data-v1`/`data-v2` tags, and fresh-clone `dvc pull`. Files changed: `README.md`, `PLAN.md`, `DECISIONS.md`, `prompts.jsonl`. Verification: project-venv `dvc status` reported `Data and pipelines are up to date`; fresh-clone pull restored both snapshots and SHA-256 values matched the manifest; both tags and `main` were present on origin.
