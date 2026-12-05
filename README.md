# NVDA Market Intelligence

## Overview
An auditable, self-operating NVDA next-session direction service. This is a simulated research system, not investment advice or an order-execution service. The assignment contract is [docs/SPEC.md](docs/SPEC.md).

## Quick start
Not implemented yet. Runtime configuration and startup instructions will be added after the service is built.

## Test
Not implemented yet. A single reproducible test command will be documented after tests are added.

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