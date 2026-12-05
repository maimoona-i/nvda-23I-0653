"""Leakage-safe walk-forward training and local MLflow tracking."""

import argparse
import csv
from datetime import date
import hashlib
import json
import math
import os
from pathlib import Path
import re
from typing import Any

import joblib
import mlflow
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    brier_score_loss,
    log_loss,
    roc_auc_score,
)
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

from src.model_types import HistoricalBaselineModel
from src.validation import BAR_FIELDS, validate_bars

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT_DIR = PROJECT_ROOT / "data" / "snapshots"
MODEL_DIR = PROJECT_ROOT / "models"
EVIDENCE_DIR = PROJECT_ROOT / "evidence"
TRACKING_DIR = PROJECT_ROOT / "mlruns"
FEATURE_NAMES = (
    "return_1d",
    "return_5d",
    "return_10d",
    "volatility_10d",
    "volatility_20d",
    "volume_change",
    "high_low_range",
    "intraday_return",
    "overnight_gap",
)
LOOKBACK = 20
FOLD_COUNT = 5
BASELINE_WINDOW = 60
METRIC_NAMES = ("brier", "log_loss", "accuracy", "balanced_accuracy", "auc")


def load_bars(path: Path) -> list[dict[str, Any]]:
    with path.open(newline="", encoding="utf-8") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames is None or not set(BAR_FIELDS).issubset(reader.fieldnames):
            raise ValueError(f"{path} must contain {','.join(BAR_FIELDS)}")
        valid, rejected = validate_bars(reader)
    if rejected:
        details = "; ".join(
            f"row {item['row_number']}: {', '.join(item['reasons'])}"
            for item in rejected[:5]
        )
        raise ValueError(f"{path} has {len(rejected)} invalid rows: {details}")
    if len(valid) <= LOOKBACK + 1:
        raise ValueError(f"{path} needs more than {LOOKBACK + 1} valid bars")
    return valid


def build_supervised_dataset(
    bars: list[dict[str, Any]],
) -> tuple[np.ndarray, np.ndarray, list[str], list[int]]:
    """Build features through t and labels from the next observed session only."""
    if len(bars) <= LOOKBACK + 1:
        raise ValueError(f"at least {LOOKBACK + 2} bars are required")

    closes = np.asarray([float(row["close"]) for row in bars], dtype=float)
    opens = np.asarray([float(row["open"]) for row in bars], dtype=float)
    highs = np.asarray([float(row["high"]) for row in bars], dtype=float)
    lows = np.asarray([float(row["low"]) for row in bars], dtype=float)
    volumes = np.asarray([float(row["volume"]) for row in bars], dtype=float)
    daily_returns = np.zeros(len(bars), dtype=float)
    daily_returns[1:] = closes[1:] / closes[:-1] - 1.0

    features: list[list[float]] = []
    labels: list[int] = []
    feature_dates: list[str] = []
    source_indices: list[int] = []
    for index in range(LOOKBACK, len(bars) - 1):
        values = [
            daily_returns[index],
            closes[index] / closes[index - 5] - 1.0,
            closes[index] / closes[index - 10] - 1.0,
            float(np.std(daily_returns[index - 9 : index + 1], ddof=0)),
            float(np.std(daily_returns[index - 19 : index + 1], ddof=0)),
            math.log1p(volumes[index]) - math.log1p(volumes[index - 1]),
            (highs[index] - lows[index]) / closes[index],
            closes[index] / opens[index] - 1.0,
            opens[index] / closes[index - 1] - 1.0,
        ]
        if not all(math.isfinite(value) for value in values):
            raise ValueError(f"nonfinite feature generated for {bars[index]['date']}")
        features.append(values)
        labels.append(int(closes[index + 1] > closes[index]))
        feature_dates.append(str(bars[index]["date"]))
        source_indices.append(index)

    return (
        np.asarray(features, dtype=float),
        np.asarray(labels, dtype=int),
        feature_dates,
        source_indices,
    )


def historical_baseline_probability(past_labels: np.ndarray) -> float:
    """Return the SPEC baseline: last-60 historical UP rate clipped to [0.05, 0.95]."""
    if len(past_labels) == 0:
        raise ValueError("baseline requires at least one matured historical label")
    probability = float(np.mean(past_labels[-BASELINE_WINDOW:]))
    return float(np.clip(probability, 0.05, 0.95))


def walk_forward_splits(sample_count: int) -> list[tuple[np.ndarray, np.ndarray]]:
    if sample_count < FOLD_COUNT + 1:
        raise ValueError(f"at least {FOLD_COUNT + 1} samples are required")
    splitter = TimeSeriesSplit(n_splits=FOLD_COUNT)
    return list(splitter.split(np.arange(sample_count)))


def _new_models() -> dict[str, Any]:
    return {
        "strongly_regularized_logistic": make_pipeline(
            StandardScaler(), LogisticRegression(max_iter=3000, C=0.001, random_state=23)
        ),
        "decision_tree": DecisionTreeClassifier(
            max_depth=3, min_samples_leaf=20, random_state=23
        ),
    }


def _metrics(labels: np.ndarray, probabilities: np.ndarray) -> dict[str, float]:
    predictions = (probabilities > 0.5).astype(int)
    return {
        "brier": float(brier_score_loss(labels, probabilities)),
        "log_loss": float(log_loss(labels, probabilities, labels=[0, 1])),
        "accuracy": float(accuracy_score(labels, predictions)),
        "balanced_accuracy": float(balanced_accuracy_score(labels, predictions)),
        "auc": float(roc_auc_score(labels, probabilities)),
    }


def evaluate_candidates(
    features: np.ndarray, labels: np.ndarray
) -> tuple[dict[str, dict[str, float]], str]:
    splits = walk_forward_splits(len(labels))
    predictions: dict[str, list[float]] = {
        "historical_60_label_baseline": [],
        **{name: [] for name in _new_models()},
    }
    observed: list[int] = []

    for train_indices, test_indices in splits:
        if train_indices[-1] >= test_indices[0]:
            raise AssertionError("walk-forward split includes future training labels")
        train_labels = labels[train_indices]
        observed.extend(labels[test_indices].tolist())
        for test_index in test_indices:
            predictions["historical_60_label_baseline"].append(
                historical_baseline_probability(labels[:test_index])
            )

        for name, estimator in _new_models().items():
            estimator.fit(features[train_indices], train_labels)
            probabilities = estimator.predict_proba(features[test_indices])[:, 1]
            predictions[name].extend(probabilities.tolist())

    observed_array = np.asarray(observed, dtype=int)
    result = {
        name: _metrics(observed_array, np.asarray(probabilities, dtype=float))
        for name, probabilities in predictions.items()
    }
    supervised_names = tuple(_new_models())
    selected = min(
        supervised_names,
        key=lambda name: result[name]["brier"],
    )
    return result, selected


def _dvc_output_hash(version: str) -> str:
    metadata = PROJECT_ROOT / "data" / "snapshots" / version / "nvda.csv.dvc"
    text = metadata.read_text(encoding="utf-8")
    match = re.search(r"^\s*- md5: ([0-9a-f]{32})$", text, flags=re.MULTILINE)
    if match is None:
        raise ValueError(f"could not read DVC output hash from {metadata}")
    return match.group(1)


def _dataset_manifest_entry(version: str) -> dict[str, Any]:
    path = SNAPSHOT_DIR / version / "nvda.csv"
    manifest_path = EVIDENCE_DIR / "data_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = manifest["snapshots"][version]
    actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    if actual_hash != entry["sha256"]:
        raise ValueError(f"{version} snapshot SHA-256 does not match data_manifest.json")
    return {
        **entry,
        "actual_sha256": actual_hash,
        "dvc_revision": entry["git_tag"],
        "dvc_object_md5": _dvc_output_hash(version),
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def train_snapshot(version: str) -> tuple[dict[str, Any], dict[str, dict[str, float]]]:
    if version not in ("v1", "v2"):
        raise ValueError(f"unsupported snapshot version: {version}")
    snapshot_path = SNAPSHOT_DIR / version / "nvda.csv"
    dataset_info = _dataset_manifest_entry(version)
    bars = load_bars(snapshot_path)
    features, labels, feature_dates, _ = build_supervised_dataset(bars)
    evaluation_metrics, selected_name = evaluate_candidates(features, labels)

    if selected_name == "historical_60_label_baseline":
        selected_estimator = HistoricalBaselineModel(
            historical_baseline_probability(labels)
        )
    else:
        selected_estimator = _new_models()[selected_name]
        selected_estimator.fit(features, labels)
    trained_through = str(bars[-1]["date"])
    model_version = f"nvda-{version}"
    model_path = MODEL_DIR / f"{model_version}.joblib"
    model_payload = {
        "version": model_version,
        "estimator_name": selected_name,
        "feature_names": list(FEATURE_NAMES),
        "trained_through": trained_through,
        "estimator": selected_estimator,
    }
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(model_payload, model_path)
    model_sha256 = hashlib.sha256(model_path.read_bytes()).hexdigest()

    tracking_uri = TRACKING_DIR.resolve().as_uri()
    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE", "true")
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment("nvda-direction")
    with mlflow.start_run(run_name=f"{model_version}-{selected_name}") as run:
        mlflow.log_params(
            {
                "snapshot_version": version,
                "selected_model": selected_name,
                "evaluation": f"{FOLD_COUNT}-fold expanding TimeSeriesSplit",
                "baseline_window": BASELINE_WINDOW,
                "feature_count": len(FEATURE_NAMES),
                "training_rows": len(labels),
                "dataset_sha256": dataset_info["actual_sha256"],
                "dvc_revision": dataset_info["dvc_revision"],
                "dvc_object_md5": dataset_info["dvc_object_md5"],
            }
        )
        for candidate_name, metrics in evaluation_metrics.items():
            for metric_name, value in metrics.items():
                mlflow.log_metric(f"{candidate_name}_{metric_name}", value)
        mlflow.log_metric("validation_samples", sum(len(test) for _, test in walk_forward_splits(len(labels))))
        mlflow.log_artifact(str(model_path), artifact_path="selected_model")
        run_id = run.info.run_id

    previous_path = MODEL_DIR / "serving.json"
    previous_pointer = json.loads(previous_path.read_text(encoding="utf-8")) if previous_path.exists() else None
    current_pointer = {
        "version": model_version,
        "path": str(model_path.relative_to(PROJECT_ROOT)),
        "sha256": model_sha256,
    }
    if previous_pointer is not None:
        _write_json(MODEL_DIR / "previous.json", previous_pointer)
    else:
        _write_json(MODEL_DIR / "previous.json", {})
    _write_json(previous_path, current_pointer)

    snapshot_record = {
        "path": str(model_path.relative_to(PROJECT_ROOT)),
        "version": model_version,
        "sha256": model_sha256,
        "trained_through": trained_through,
        "dataset_sha256": dataset_info["actual_sha256"],
        "dvc_revision": dataset_info["dvc_revision"],
        "dvc_object_md5": dataset_info["dvc_object_md5"],
        "mlflow_run_id": run_id,
        "selected_model": selected_name,
        "validation_metrics": evaluation_metrics,
        "validation_samples": sum(len(test) for _, test in walk_forward_splits(len(labels))),
    }
    manifest_path = EVIDENCE_DIR / "model_manifest.json"
    if manifest_path.exists():
        model_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        model_manifest = {"schema_version": "1.0", "roll_no": "23I-0653", "models": {}}
    model_manifest["models"][version] = snapshot_record
    model_manifest["serving_model"] = current_pointer
    model_manifest["previous_model"] = previous_pointer
    _write_json(manifest_path, model_manifest)

    printed_record = {
        "snapshot": version,
        "rows": len(bars),
        "labeled_rows": len(labels),
        "training_samples": len(labels),
        "evaluation_samples": snapshot_record["validation_samples"],
        "selected_model": selected_name,
        "trained_through": trained_through,
        "model_path": str(model_path.relative_to(PROJECT_ROOT)),
        "mlflow_run_id": run_id,
        "metrics": evaluation_metrics,
    }
    return printed_record, evaluation_metrics


def run_training() -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for version in ("v1", "v2"):
        record, metrics = train_snapshot(version)
        records.append(record)
        print(f"\nSnapshot {version}: {record['rows']} bars; trained through {record['trained_through']}")
        print(f"Selected model: {record['selected_model']} | MLflow run: {record['mlflow_run_id']}")
        print("model                       brier   log_loss  accuracy  balanced_acc  auc")
        for model_name, values in metrics.items():
            print(
                f"{model_name:27} "
                f"{values['brier']:.4f}  {values['log_loss']:.4f}    "
                f"{values['accuracy']:.4f}    {values['balanced_accuracy']:.4f}        "
                f"{values['auc']:.4f}"
            )
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", choices=("v1", "v2", "all"), default="all")
    arguments = parser.parse_args()
    try:
        if arguments.snapshot == "all":
            run_training()
        else:
            record, metrics = train_snapshot(arguments.snapshot)
            print(json.dumps({"record": record, "metrics": metrics}, indent=2))
        return 0
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())