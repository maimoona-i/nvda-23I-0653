# Decisions

## Choices

- Treat `docs/SPEC.md` as the sole interface-contract source; examples are illustrative, not replay data.
- Keep the planned runtime CPU-friendly and dependency-light; use one application image with supporting services in Compose.
- Keep offline testing isolated from the instructor API and use local fixtures/mock responses for contract tests.
- Defer model features, thresholds, and promotion criteria until the supplied data and past-only validation can be measured; freeze justified criteria in code before replay.
- Use Python's standard-library `csv` module for extraction and validation to avoid extra runtime dependencies for this data step.

## Risks

- The CSV may contain multiple tickers and requires NVDA-only filtering.
- Slack and DVC infrastructure availability is not yet verified; delivery/access cannot be claimed until exercised.
- Replay timing, malformed snapshots, and retries make persistence and strict idempotency correctness-critical.
- The three-hour build window is tight relative to the required service/tool breadth; prioritize functioning evidence over file-presence claims.
- DVC is not installed in the selected system Python environment; the data step will use a minimal pip installation and verify local-remote behavior before claiming reproducibility.

## Bugs and Debugging

- None observed during repository setup. Record each discovered issue, reproduction, and verified resolution here as work proceeds.

## Policy Rationale

- Future rows, future labels, external market data during replay, and invented verification results are prohibited.
- Credentials stay outside Git, including `.env` and Slack webhook material; logs and metrics must not include tokens.
- Predictions must remain explicitly uncertain research outputs and must not be presented as trading advice or guaranteed returns.