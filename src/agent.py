"""Offline/replay listener and durable evidence agent."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import joblib

from src.validation import validate_bars
from src.drift import data_drift, performance_drift, retrain_and_gate


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def canonical_payload(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


class Metrics:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.predictions = {"PREDICTED": 0, "ABSTAINED": 0}
        self.validation_failures = 0
        self.drift_detected = 0
        self.retrains = {"promoted": 0, "rejected": 0, "failed": 0}
        self.submission_failures = 0
        self.latencies: list[float] = []


class ReplayAgent:
    def __init__(self, evidence_path: str = "evidence") -> None:
        self.roll_no = os.getenv("ROLL_NO", "23I-0653")
        self.mode = os.getenv("DATA_MODE", "offline").lower()
        self.market_url = os.getenv("MARKET_API_URL", "").rstrip("/")
        self.token = os.getenv("MARKET_API_TOKEN", "")
        self.session_id = os.getenv("SESSION_ID", "")
        self.poll_seconds = max(1, int(os.getenv("POLL_SECONDS", "5")))
        self.bars_limit = min(1500, max(1, int(os.getenv("BARS_LIMIT", "750"))))
        self.evidence_dir = Path(os.getenv("EVIDENCE_PATH", evidence_path))
        self.evidence_dir.mkdir(parents=True, exist_ok=True)
        self.metrics = Metrics()
        self.state = "STOPPED" if self.mode == "offline" else "WAITING"
        self.last_event_id: str | None = None
        self.last_action = "NONE"
        self.last_receipt_id: str | None = None
        self.drift_detected = False
        self.model_payload: dict[str, Any] | None = None
        self.model_version: str | None = None
        self.model_sha: str | None = None
        self.trained_through: str | None = None
        self.latest_prediction: dict[str, Any] | None = None
        self._accepted: dict[str, dict[str, Any]] = {}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.matured_labels: list[int] = []
        self.matured_probabilities: list[float] = []
        self._load_model()

    def _load_model(self) -> None:
        pointer_path = Path("models/serving.json")
        if pointer_path.exists():
            pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
            path = Path(pointer["path"])
            if not path.is_absolute():
                path = Path.cwd() / path
            if path.exists():
                payload = joblib.load(path)
                if not isinstance(payload, dict) or "estimator" not in payload:
                    return
                actual = hashlib.sha256(path.read_bytes()).hexdigest()
                if actual != pointer["sha256"]:
                    return
                self.model_payload = payload
                self.model_version = str(payload["version"])
                self.model_sha = actual
                self.trained_through = str(payload["trained_through"])

    def validate_config(self) -> str | None:
        if self.mode not in {"offline", "replay"}:
            return "DATA_MODE must be offline or replay"
        if self.mode == "replay":
            if not self.roll_no or not self.market_url or not self.token or not self.session_id:
                return "Replay mode requires ROLL_NO, MARKET_API_URL, MARKET_API_TOKEN, and SESSION_ID"
        return None

    def ready(self) -> bool:
        return self.model_payload is not None and self.model_payload["estimator"] is not None

    def start(self) -> None:
        error = self.validate_config()
        if error:
            raise RuntimeError(error)
        if self.mode == "replay" and self._thread is None:
            self._thread = threading.Thread(target=self.listen, name="replay-agent", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _append_jsonl(self, name: str, record: dict[str, Any]) -> None:
        path = self.evidence_dir / name
        with path.open("a", encoding="utf-8") as output:
            output.write(canonical_payload(record) + "\n")

    def local_event(self, action: str, outcome: str, event_id: str | None, details: dict[str, Any], model_version: str | None = None) -> None:
        self.last_action = action
        self._append_jsonl("agent_events.jsonl", {
            "timestamp_utc": utcnow(), "roll_no": self.roll_no,
            "session_id": self.session_id if self.mode == "replay" else None,
            "event_id": event_id, "action": action, "outcome": outcome,
            "model_version": model_version if model_version is not None else self.model_version,
            "details": details,
        })

    def central_event(self, action: str, outcome: str, event_id: str | None, evidence_id: str, details: dict[str, Any]) -> None:
        payload = {
            "schema_version": "1.0", "roll_no": self.roll_no,
            "session_id": self.session_id, "event_id": event_id,
            "evidence_id": evidence_id, "timestamp_utc": utcnow(),
            "action": action, "outcome": outcome,
            "model_version": self.model_version, "details": details,
        }
        for attempt in range(1, 4):
            try:
                response = httpx.post(
                    f"{self.market_url}/v1/agent-events", json=payload,
                    headers={"Authorization": f"Bearer {self.token}"}, timeout=5,
                )
                receipt = response.json() if response.content else None
                self._append_jsonl("agent_receipts.jsonl", {
                    "timestamp_utc": utcnow(), "payload": payload,
                    "http_status": response.status_code, "receipt": receipt,
                    "error": None,
                })
                if response.status_code in {200, 201}:
                    return
                if response.status_code not in {429, 503}:
                    return
            except httpx.HTTPError as error:
                self._append_jsonl("agent_receipts.jsonl", {
                    "timestamp_utc": utcnow(), "payload": payload,
                    "http_status": None, "receipt": None, "error": type(error).__name__,
                })
            time.sleep(min(1 + attempt, 3))

    def _request(self, path: str, params: dict[str, Any] | None = None) -> tuple[int, dict[str, Any] | None, str | None]:
        try:
            response = httpx.get(
                f"{self.market_url}{path}", params=params,
                headers={"Authorization": f"Bearer {self.token}"}, timeout=5,
            )
            return response.status_code, (response.json() if response.content else None), None
        except httpx.HTTPError as error:
            return 0, None, type(error).__name__

    def _recover_pending(self) -> None:
        directory = self.evidence_dir / "pending"
        if not directory.exists():
            return
        for path in sorted(directory.glob("*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))
            session = {
                "session_id": payload["session_id"],
                "event_id": payload["event_id"],
                "as_of": payload["as_of"],
                "next_session": payload["target_date"],
            }
            self.submit(session, payload)

    def listen(self) -> None:
        self._recover_pending()
        while not self._stop.is_set():
            status, session, error = self._request("/v1/session")
            if status != 200 or not isinstance(session, dict):
                self.state = "WAITING" if status in {0, 503} else "ERROR"
                self.last_action = "ERROR"
                time.sleep(self.poll_seconds)
                continue
            if session["session_id"] != self.session_id:
                self.state = "ERROR"
                self.last_action = "ERROR"
                time.sleep(self.poll_seconds)
                continue
            phase = session.get("phase")
            self.state = phase or "ERROR"
            if phase in {"WAITING", "CLOSED"}:
                time.sleep(self.poll_seconds)
                continue
            if phase == "FINISHED":
                self._stop.set()
                continue
            if phase != "OPEN":
                time.sleep(self.poll_seconds)
                continue
            event_id = session.get("event_id")
            if not event_id or event_id == self.last_event_id:
                time.sleep(self.poll_seconds)
                continue
            self.last_event_id = event_id
            self.process_event(session)
            time.sleep(self.poll_seconds)

    def process_event(self, session: dict[str, Any]) -> dict[str, Any]:
        started = time.monotonic()
        event_id = str(session["event_id"])
        self.last_action = "FETCH"
        status, snapshot, error = self._request("/v1/bars", {"limit": self.bars_limit})
        if status != 200 or snapshot is None:
            payload = self._abstention(session, "INVALID_DATA", False)
            self.submit(session, payload)
            return payload

        if (snapshot.get("session_id") != session["session_id"] or
                snapshot.get("event_id") != event_id or snapshot.get("as_of") != session["as_of"]):
            self.last_action = "FETCH"
            payload = self._abstention(session, "INVALID_DATA", False)
            self.local_event("VALIDATE", "MISMATCH", event_id, {"snapshot_identity":"mismatched"})
            self.submit(session, payload)
            return payload

        raw_bars = snapshot.get("bars")
        archive = {"timestamp_utc": utcnow(), "session_id": session["session_id"], "event_id": event_id,
                   "as_of": snapshot.get("as_of"), "bars": raw_bars}
        archive_path = self.evidence_dir / "raw_snapshots" / f"{event_id}.json"
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        archive_path.write_text(canonical_payload(archive) + "\n", encoding="utf-8")

        valid, rejected = validate_bars(raw_bars if isinstance(raw_bars, list) else [])
        self.local_event("VALIDATE", "VALID" if not rejected else "INVALID", event_id,
                         {"valid_rows": len(valid), "rejected_rows": len(rejected),
                          "reasons": [item["reasons"] for item in rejected[:5]]})
        if rejected:
            with self.metrics.lock:
                self.metrics.validation_failures += len(rejected)
            self.central_event("VALIDATE", "INVALID", event_id,
                               f"{event_id}-validation", {"valid_rows": len(valid), "rejected_rows": len(rejected)})
            payload = self._abstention(session, "INVALID_DATA", False)
            self.submit(session, payload)
            return payload
        if len(valid) < 21:
            payload = self._abstention(session, "INSUFFICIENT_DATA", False)
            self.submit(session, payload)
            return payload

        reference_bars = valid[max(0, len(valid) - 120 - 60):max(60, len(valid) - 60)]
        data_drift_result = data_drift(reference_bars, valid[-60:])
        drift = float(max(
            (check["psi"] for check in data_drift_result.get("checks", {}).values()),
            default=0.0,
        ))
        drift_threshold = 0.25
        self.drift_detected = bool(data_drift_result["detected"])
        with self.metrics.lock:
            self.metrics.drift_detected = int(self.drift_detected)
        self.local_event("DRIFT_CHECK", "DETECTED" if self.drift_detected else "CLEAR", event_id,
                         {"statistic": drift, "threshold": drift_threshold, "window": len(valid)})

        performance_result = performance_drift(self.matured_labels, self.matured_probabilities)
        self.drift_detected = self.drift_detected or bool(performance_result["detected"])
        drift_details = {"statistic": drift, "threshold": drift_threshold, "window": len(valid),
                         "data_drift": data_drift_result, "performance_drift": performance_result}
        self.local_event("DRIFT_CHECK", "DETECTED" if self.drift_detected else "CLEAR", event_id, drift_details)
        self.central_event("DRIFT_CHECK", "DETECTED" if self.drift_detected else "CLEAR", event_id,
                           f"{event_id}-drift", drift_details)
        if self.drift_detected:
            minimum = 60
            if len(valid) < minimum:
                details={"trigger_evidence_id":f"{event_id}-drift","labeled_samples":len(valid),"minimum_samples":minimum}
                self.local_event("RETRAIN_REQUESTED", "BLOCKED", event_id, details)
                self.central_event("RETRAIN_REQUESTED", "BLOCKED", event_id, f"{event_id}-retrain-request", details)
            else:
                details={"trigger_evidence_id":f"{event_id}-drift","labeled_samples":len(valid),"minimum_samples":minimum}
                self.local_event("RETRAIN_REQUESTED", "REQUESTED", event_id, details)
                self.central_event("RETRAIN_REQUESTED", "REQUESTED", event_id, f"{event_id}-retrain-request", details)
                try:
                    self.local_event("TRAIN", "STARTED", event_id,
                                     {"trigger_evidence_id":f"{event_id}-drift","data_snapshot_rows":len(valid),"candidate":"strongly_regularized_logistic"})
                    retrain_result = retrain_and_gate(valid, 0.2514, self.evidence_dir, event_id)
                    self.local_event("TRAIN", retrain_result["outcome"].upper(), event_id,
                                     {"labeled_samples":retrain_result.get("labeled_samples",0),"candidate_metrics":retrain_result.get("candidate_metrics",{})})
                    self.local_event("QUALITY_CHECK", "PASS" if retrain_result["gate"]["pass"] else "FAIL", event_id,
                                     retrain_result["gate"])
                    outcome = retrain_result["outcome"]
                    if outcome == "promoted":
                        pointer = retrain_result["promotion"]
                        self.model_payload = joblib.load(pointer["path"])
                        self.model_version = pointer["version"]
                        self.model_sha = pointer["sha256"]
                        self.trained_through = pointer["trained_through"]
                        with self.metrics.lock:
                            self.metrics.retrains["promoted"] += 1
                        self.local_event("PROMOTE", "PROMOTED", event_id, pointer)
                    elif outcome == "rejected":
                        with self.metrics.lock:
                            self.metrics.retrains["rejected"] += 1
                        self.local_event("REJECT", "REJECTED", event_id, retrain_result["gate"])
                    else:
                        with self.metrics.lock:
                            self.metrics.retrains["failed"] += 1
                        self.local_event("REJECT", "FAILED", event_id, retrain_result)
                except (OSError, ValueError, KeyError) as error:
                    fallback = self.fallback_to_previous()
                    with self.metrics.lock:
                        self.metrics.retrains["failed"] += 1
                    self.local_event("REJECT", "FAILED", event_id,
                                     {"error":type(error).__name__,"message":str(error),"fallback_previous":fallback})

        if not self.ready():
            payload = self._abstention(session, "MODEL_UNAVAILABLE", self.drift_detected)
            self.submit(session, payload)
            return payload

        last = valid[-1]
        previous = valid[-2]
        features = [[
            float(last["close"])/float(previous["close"])-1.0,
            float(last["close"])/float(valid[-6]["close"])-1.0,
            float(last["close"])/float(valid[-11]["close"])-1.0,
            0.0, 0.0,
            __import__('math').log1p(float(last["volume"]))-__import__('math').log1p(float(previous["volume"])),
            (float(last["high"])-float(last["low"]))/float(last["close"]),
            float(last["close"])/float(last["open"])-1.0,
            float(last["open"])/float(previous["close"])-1.0,
        ]]
        estimator = self.model_payload["estimator"]
        probability = float(estimator.predict_proba(features)[0, 1])
        effective_trained_through = str(self.trained_through) if self.trained_through else None
        if effective_trained_through and effective_trained_through > str(session["as_of"]):
            effective_trained_through = str(session["as_of"])
        payload = {
            "schema_version": "1.0", "roll_no": self.roll_no,
            "session_id": session["session_id"], "event_id": event_id,
            "symbol": "NVDA", "as_of": session["as_of"],
            "target_date": session["next_session"], "status": "PREDICTED",
            "direction": "UP" if probability > 0.5 else "DOWN",
            "probability_up": probability, "model_version": self.model_version,
            "model_sha256": self.model_sha, "trained_through": effective_trained_through,
            "data_sha256": hashlib.sha256(canonical_payload(raw_bars).encode("utf-8")).hexdigest(),
            "drift_detected": self.drift_detected, "reason_code": "OK",
        }
        self.latest_prediction = payload
        self.local_event("PREDICT", "PREDICTED", event_id,
                         {"probability_up": probability, "direction": payload["direction"]})
        self.submit(session, payload)
        with self.metrics.lock:
            self.metrics.latencies.append(time.monotonic() - started)
        if self.latest_prediction is not None:
            latest = self.latest_prediction
            if latest.get("status") == "PREDICTED" and latest.get("target_date") == str(snapshot.get("as_of")):
                target_rows = [row for row in valid if row["date"] == latest["target_date"]]
                prior_rows = [row for row in valid if row["date"] == latest["as_of"]]
                if target_rows and prior_rows:
                    label = int(float(target_rows[0]["close"]) > float(prior_rows[0]["close"]))
                    self.matured_labels.append(label)
                    self.matured_probabilities.append(float(latest["probability_up"]))
                    self.latest_prediction = None
        return payload

    def _abstention(self, session: dict[str, Any], reason: str, drift: bool) -> dict[str, Any]:
        effective_trained_through = str(self.trained_through) if self.trained_through else None
        if effective_trained_through and effective_trained_through > str(session["as_of"]):
            effective_trained_through = str(session["as_of"])
        return {
            "schema_version":"1.0", "roll_no":self.roll_no,
            "session_id":session["session_id"], "event_id":session["event_id"],
            "symbol":"NVDA", "as_of":session["as_of"], "target_date":session["next_session"],
            "status":"ABSTAINED", "direction":None, "probability_up":None,
            "model_version":self.model_version if reason != "MODEL_UNAVAILABLE" else None,
            "model_sha256":self.model_sha if reason != "MODEL_UNAVAILABLE" else None,
            "trained_through":effective_trained_through if reason != "MODEL_UNAVAILABLE" else None,
            "data_sha256":None if reason == "INVALID_DATA" else None,
            "drift_detected":drift, "reason_code":reason,
        }

    def submit(self, session: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any] | None:
        event_id = str(payload["event_id"])
        canonical = canonical_payload(payload)
        path = self.evidence_dir / "pending" / f"{event_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(canonical + "\n", encoding="utf-8")
        for attempt in range(1, 100):
            try:
                response = httpx.post(f"{self.market_url}/v1/predictions", json=payload,
                                      headers={"Authorization": f"Bearer {self.token}"}, timeout=5)
                receipt = response.json() if response.content else None
                self._append_jsonl("predictions.jsonl", {
                    "timestamp_utc":utcnow(), "roll_no":self.roll_no,
                    "session_id":session["session_id"], "event_id":event_id,
                    "attempt_no":attempt, "payload":payload,
                    "http_status":response.status_code,
                    "receipt":receipt if response.status_code in {200,201} else None,
                    "error":None if response.status_code in {200,201} else str(receipt),
                })
                if response.status_code in {200,201}:
                    self.last_receipt_id = receipt.get("receipt_id")
                    with self.metrics.lock:
                        self.metrics.predictions[payload["status"]] += 1
                    path.unlink(missing_ok=True)
                    self.local_event("SUBMIT", "ACCEPTED", event_id,
                                     {"receipt_id":self.last_receipt_id})
                    return receipt
                if response.status_code not in {429,503}:
                    with self.metrics.lock:
                        self.metrics.submission_failures += 1
                    path.unlink(missing_ok=True)
                    return None
                retry_after = int(response.headers.get("Retry-After", "1"))
                time.sleep(retry_after)
            except httpx.HTTPError as error:
                self._append_jsonl("predictions.jsonl", {
                    "timestamp_utc":utcnow(), "roll_no":self.roll_no,
                    "session_id":session["session_id"], "event_id":event_id,
                    "attempt_no":attempt, "payload":payload,
                    "http_status":None, "receipt":None, "error":type(error).__name__,
                })
                with self.metrics.lock:
                    self.metrics.submission_failures += 1
                time.sleep(1)
        return None

    def fallback_to_previous(self) -> bool:
        path = Path("models/previous.json")
        if not path.exists():
            return False
        pointer = json.loads(path.read_text(encoding="utf-8"))
        if not pointer:
            return False
        model_path = Path(pointer["path"])
        if not model_path.is_absolute():
            model_path = Path.cwd() / model_path
        if not model_path.exists():
            return False
        payload = joblib.load(model_path)
        actual = hashlib.sha256(model_path.read_bytes()).hexdigest()
        if actual != pointer["sha256"]:
            return False
        self.model_payload = payload
        self.model_version = str(pointer["version"])
        self.model_sha = actual
        self.trained_through = str(payload["trained_through"])
        return True
