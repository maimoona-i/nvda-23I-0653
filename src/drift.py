"""Fixed data/performance drift policy and promotion gates."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any

import joblib
import mlflow
import numpy as np
from scipy.stats import ks_2samp
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src.ml_pipeline import (
    FEATURE_NAMES,
    build_supervised_dataset,
    evaluate_candidates,
    historical_baseline_probability,
)

DATA_MIN_SAMPLES = 60
PERFORMANCE_MIN_SAMPLES = 30
PERFORMANCE_WINDOW = 60
PSI_THRESHOLD = 0.25
KS_THRESHOLD = 0.10
QUALITY_BRIER_MAX_REGRESSION = 0.02
QUALITY_BRIER_VS_BASELINE_MAX = 0.005
PERFORMANCE_BRIER_THRESHOLD = 0.30


def psi(reference: np.ndarray, current: np.ndarray, bins: int = 10) -> float:
    """Population stability index using decile quantiles, epsilon 1e-6."""
    if len(reference) < DATA_MIN_SAMPLES or len(current) < DATA_MIN_SAMPLES:
        return 0.0
    quantiles = np.quantile(reference, np.linspace(0.0, 1.0, bins + 1))
    quantiles[0], quantiles[-1] = -np.inf, np.inf
    expected = np.histogram(reference, bins=quantiles)[0] / len(reference)
    actual = np.histogram(current, bins=quantiles)[0] / len(current)
    expected = np.clip(expected, 1e-6, None)
    actual = np.clip(actual, 1e-6, None)
    return float(np.sum((actual - expected) * np.log(actual / expected)))


def data_drift(reference_bars: list[dict[str, Any]], current_bars: list[dict[str, Any]]) -> dict[str, Any]:
    if len(reference_bars) < DATA_MIN_SAMPLES or len(current_bars) < DATA_MIN_SAMPLES:
        return {"detected": False, "reason":"insufficient_samples", "minimum_samples":DATA_MIN_SAMPLES,
                "return_psi":0.0,"volatility_psi":0.0,"volume_psi":0.0,
                "reference_samples":len(reference_bars),"current_samples":len(current_bars)}
    def returns(rows: list[dict[str, Any]]) -> np.ndarray:
        closes = np.asarray([float(r["close"]) for r in rows], dtype=float)
        return closes[1:] / closes[:-1] - 1.0
    def volatility(rows: list[dict[str, Any]]) -> np.ndarray:
        r=returns(rows)
        if len(r)<20:
            return np.asarray([],dtype=float)
        return np.asarray([np.std(r[i-19:i+1],ddof=0) for i in range(19,len(r))],dtype=float)
    def volumes(rows: list[dict[str, Any]]) -> np.ndarray:
        return np.asarray([float(r["volume"] ) for r in rows],dtype=float)
    checks={}
    detected=False
    for name, fn in (("return",returns),("volatility",volatility),("volume",volumes)):
        ref, cur = fn(reference_bars), fn(current_bars)
        if len(ref)<DATA_MIN_SAMPLES or len(cur)<DATA_MIN_SAMPLES:
            checks[name]={"psi":0.0,"ks":0.0,"detected":False}
            continue
        p=psi(ref,cur); ks=float(ks_2samp(ref,cur).statistic)
        bad=p>=PSI_THRESHOLD or ks>=KS_THRESHOLD
        checks[name]={"psi":p,"ks":ks,"detected":bad}; detected |= bad
    return {"detected":detected,"reason":"detected" if detected else "clear",
            "minimum_samples":DATA_MIN_SAMPLES,"psi_threshold":PSI_THRESHOLD,
            "ks_threshold":KS_THRESHOLD,"checks":checks,
            "reference_samples":len(reference_bars),"current_samples":len(current_bars)}


def performance_drift(labels: list[int], probabilities: list[float]) -> dict[str, Any]:
    if len(labels)<PERFORMANCE_MIN_SAMPLES:
        return {"detected":False,"reason":"insufficient_samples","sample_count":len(labels),
                "minimum_samples":PERFORMANCE_MIN_SAMPLES,"rolling_brier":None,
                "threshold":PERFORMANCE_BRIER_THRESHOLD}
    y=np.asarray(labels[-PERFORMANCE_WINDOW:],dtype=int)
    p=np.asarray(probabilities[-PERFORMANCE_WINDOW:],dtype=float)
    rolling=float(np.mean((p-y)**2))
    detected = rolling >= PERFORMANCE_BRIER_THRESHOLD
    return {"detected":detected,"reason":"detected" if detected else "clear",
            "sample_count":len(y),"minimum_samples":PERFORMANCE_MIN_SAMPLES,
            "rolling_brier":rolling,"threshold":PERFORMANCE_BRIER_THRESHOLD}


def quality_gate(candidate_brier: float, incumbent_brier: float, baseline_brier: float) -> dict[str, Any]:
    pass_gate = candidate_brier <= incumbent_brier + QUALITY_BRIER_MAX_REGRESSION and candidate_brier <= baseline_brier + QUALITY_BRIER_VS_BASELINE_MAX
    return {"pass":pass_gate,"candidate_brier":candidate_brier,"incumbent_brier":incumbent_brier,
            "baseline_brier":baseline_brier,"max_regression":QUALITY_BRIER_MAX_REGRESSION,
            "baseline_tolerance":QUALITY_BRIER_VS_BASELINE_MAX}


def retrain_and_gate(bars: list[dict[str, Any]], incumbent_brier: float, evidence_dir: Path, trigger_event_id: str) -> dict[str, Any]:
    X,y,dates,_=build_supervised_dataset(bars)
    if len(y)<DATA_MIN_SAMPLES:
        return {"outcome":"blocked","reason":"insufficient_samples","labeled_samples":len(y),"minimum_samples":DATA_MIN_SAMPLES}
    metrics, _=evaluate_candidates(X,y)
    candidate_name="strongly_regularized_logistic"
    candidate=make_pipeline(StandardScaler(),LogisticRegression(max_iter=3000,C=0.001,random_state=23))
    candidate.fit(X,y)
    candidate_brier=float(metrics[candidate_name]["brier"])
    baseline_brier=float(metrics["historical_60_label_baseline"]["brier"])
    gate=quality_gate(candidate_brier,incumbent_brier,baseline_brier)

    evidence_dir.mkdir(parents=True,exist_ok=True)
    model_dir=Path("models"); model_dir.mkdir(parents=True,exist_ok=True)
    manifest_path=evidence_dir.parent if False else Path("evidence/model_manifest.json")
    manifest=json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"models":{},"schema_version":"1.0","roll_no":"23I-0653"}
    version=f"nvda-r-{trigger_event_id}"
    model_path=model_dir/f"{version}.joblib"
    payload={"version":version,"estimator_name":candidate_name,"feature_names":list(FEATURE_NAMES),"trained_through":str(bars[-1]["date"]),"estimator":candidate}
    joblib.dump(payload,model_path)
    sha=hashlib.sha256(model_path.read_bytes()).hexdigest()

    os.environ.setdefault("MLFLOW_ALLOW_FILE_STORE","true")
    mlflow.set_tracking_uri((Path("mlruns").resolve().as_uri())); mlflow.set_experiment("nvda-direction")
    with mlflow.start_run(run_name=f"{version}-{candidate_name}-drift-retrain") as run:
        mlflow.log_params({"candidate":"strongly_regularized_logistic","data_source":"visible_replay_snapshot","training_rows":len(y),"trained_through":str(bars[-1]["date"]),"trigger_event_id":trigger_event_id})
        mlflow.log_metric("candidate_brier",candidate_brier); mlflow.log_metric("incumbent_brier",incumbent_brier); mlflow.log_metric("baseline_brier",baseline_brier)
        mlflow.log_metric("quality_gate_pass",1.0 if gate["pass"] else 0.0)
        mlflow.log_artifact(str(model_path),artifact_path="candidate_model")
        run_id=run.info.run_id

    promotion={"version":version,"path":str(model_path.as_posix()),"sha256":sha,"mlflow_run_id":run_id,"trained_through":str(bars[-1]["date"]),"candidate_brier":candidate_brier,"incumbent_brier":incumbent_brier,"baseline_brier":baseline_brier,"gate":gate}
    if gate["pass"]:
        serving_path=model_dir/"serving.json"; previous_path=model_dir/"previous.json"
        current=json.loads(serving_path.read_text()) if serving_path.exists() else None
        if current:
            previous_path.write_text(json.dumps(current,indent=2)+"\n",encoding="utf-8")
        new_pointer={"version":version,"path":str(model_path.relative_to(Path.cwd())) if model_path.is_absolute() else str(model_path),"sha256":sha}
        serving_path.write_text(json.dumps(new_pointer,indent=2)+"\n",encoding="utf-8")
        manifest["promotions"]=manifest.get("promotions",[])+[promotion]
        manifest["serving_model"]=new_pointer
        manifest_path.write_text(json.dumps(manifest,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        outcome="promoted"
    else:
        manifest["promotion_rejections"]=manifest.get("promotion_rejections",[])+[promotion]
        manifest_path.write_text(json.dumps(manifest,indent=2,sort_keys=True)+"\n",encoding="utf-8")
        outcome="rejected"
    return {"outcome":outcome,"promotion":promotion,"gate":gate,"candidate_metrics":metrics,"labeled_samples":len(y)}
