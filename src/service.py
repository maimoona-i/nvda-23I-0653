"""FastAPI student service with optional automatic replay agent."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse

from src.agent import ReplayAgent


def create_app() -> FastAPI:
    app = FastAPI(title="NVDA Market Intelligence", docs_url=None, redoc_url=None)
    agent = ReplayAgent()
    app.state.agent = agent

    @app.on_event("startup")
    async def startup() -> None:
        if agent.mode == "replay":
            try:
                agent.start()
            except RuntimeError:
                agent.state = "ERROR"

    @app.on_event("shutdown")
    async def shutdown() -> None:
        agent.stop()

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "roll_no": agent.roll_no}

    @app.get("/ready")
    async def ready() -> Response:
        payload = {"ready": agent.ready(), "model_version": agent.model_version}
        return JSONResponse(payload, status_code=200 if payload["ready"] else 503)

    @app.get("/prediction/latest")
    async def latest() -> Response:
        if agent.latest_prediction is None:
            pending = sorted((agent.evidence_dir / "pending").glob("*.json")) if (agent.evidence_dir / "pending").exists() else []
            if pending:
                payload = json.loads(pending[-1].read_text(encoding="utf-8"))
                return JSONResponse(payload)
            return JSONResponse({"detail":"no prediction attempted"}, status_code=404)
        return JSONResponse(agent.latest_prediction)

    @app.get("/metrics")
    async def metrics() -> Response:
        text = []
        for status, count in agent.metrics.predictions.items():
            text.append(f'nvda_predictions_total{{status="{status}"}} {count}')
        text.append(f"nvda_data_validation_failures_total {agent.metrics.validation_failures}")
        text.append(f"nvda_drift_detected {agent.metrics.drift_detected}")
        for outcome, count in agent.metrics.retrains.items():
            text.append(f'nvda_model_retrains_total{{outcome="{outcome}"}} {count}')
        text.append(f"nvda_submission_failures_total {agent.metrics.submission_failures}")
        latencies = agent.metrics.latencies
        for upper in (0.1, 0.5, 1.0, 5.0):
            count = sum(value <= upper for value in latencies)
            text.append(f'nvda_prediction_latency_seconds_bucket{{le="{upper}"}} {count}')
        text.append(f'nvda_prediction_latency_seconds_bucket{{le="+Inf"}} {len(latencies)}')
        if latencies:
            text.append(f"nvda_prediction_latency_seconds_sum {sum(latencies):.6f}")
        else:
            text.append("nvda_prediction_latency_seconds_sum 0")
        text.append(f"nvda_prediction_latency_seconds_count {len(latencies)}")
        return Response("\n".join(text) + "\n", media_type="text/plain; version=0.0.4")

    @app.get("/agent/status")
    async def status() -> dict[str, Any]:
        return {
            "roll_no": agent.roll_no,
            "last_event_id": agent.last_event_id,
            "state": agent.state,
            "last_action": agent.last_action,
            "model_version": agent.model_version,
            "drift_detected": agent.drift_detected,
            "last_receipt_id": agent.last_receipt_id,
        }

    return app


app = create_app()
