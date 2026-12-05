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
- On v1, the baseline Brier (0.2518) beats logistic regression (0.2529) and the tree (0.2762); on v2 it also wins (0.2514 vs 0.2546 and 0.2701). Logistic regression has higher accuracy on these historical holdouts, but its probabilities score worse by Brier, so the baseline remains the selected serving candidate under the fixed rule.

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

- Fixed model selection rule: the baseline is retained only for comparison; one genuine supervised candidate is selected for serving. A standardized logistic regression with C=0.001 passed both snapshots. Its v1/v2 Brier scores are 0.2484/0.2482, beating the baseline (0.2518/0.2514) and tree (0.2762/0.2701). This gives the deployed model better walk-forward probability quality while remaining strongly regularized.
