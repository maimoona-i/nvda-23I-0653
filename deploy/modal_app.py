"""Modal deployment wrapper for the NVDA student service and replay agent.

Adds no new application logic: it serves the existing ``src.service`` FastAPI app
(``/health``, ``/ready``, ``/prediction/latest``, ``/metrics``, ``/agent/status``)
from one always-on, single-replica container. In replay mode the existing
startup hook starts the polling agent thread inside that container.

Persistence: ``evidence/``, ``models/`` and ``mlruns/`` live on a Modal Volume and
are symlinked into the working directory, so receipts, pending payloads and
promoted models survive restarts and redeploys.

Deploy (offline):  modal deploy deploy/modal_app.py
Deploy (replay):   MODAL_DATA_MODE=replay modal deploy deploy/modal_app.py
Stop:              modal app stop nvda-23i-0653
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from pathlib import Path

import modal

APP_NAME = "nvda-23i-0653"
SECRET_NAME = "nvda-23i-0653-env"
VOLUME_NAME = "nvda-23i-0653-state"
VOL = Path("/vol")
APP_DIR = Path("/app")
SEED = Path("/seed")
REPO = Path(__file__).resolve().parents[1]

# Decided at deploy time on the operator's machine; defaults to offline.
DATA_MODE = os.getenv("MODAL_DATA_MODE", "offline").lower()
if DATA_MODE not in {"offline", "replay"}:
    raise SystemExit("MODAL_DATA_MODE must be offline or replay")

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "fastapi==0.165.1", "httpx==0.29.0", "joblib==1.6.0", "mlflow-skinny==3.18.0",
        "scikit-learn==1.9.1", "scipy==1.18.1", "numpy==2.5.5", "uvicorn==0.55.0",
        "prometheus-client==0.26.0",
    )
    .add_local_dir(REPO / "src", str(APP_DIR / "src"), ignore=["**/__pycache__"])
    .add_local_dir(REPO / "models", str(SEED / "models"))
    .add_local_dir(REPO / "mlruns", str(SEED / "mlruns"))
    .add_local_dir(REPO / "evidence", str(SEED / "evidence"))
)

app = modal.App(APP_NAME)
volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)
secrets = [
    modal.Secret.from_name(SECRET_NAME),
    # Overrides: deploy-time mode and container-local paths (not secret values).
    modal.Secret.from_dict({"DATA_MODE": DATA_MODE, "EVIDENCE_PATH": str(APP_DIR / "evidence")}),
]


def _prepare_state() -> None:
    """Seed the volume once, then point the app's relative paths at it."""
    for name in ("models", "mlruns", "evidence"):
        target = VOL / name
        if not target.exists() or not any(target.iterdir()):
            shutil.copytree(SEED / name, target, dirs_exist_ok=True)
        link = APP_DIR / name
        if link.is_symlink() or link.exists():
            continue
        link.symlink_to(target, target_is_directory=True)
    os.chdir(APP_DIR)
    volume.commit()


def _restore_last_accepted(agent) -> None:
    """Rehydrate in-memory dedupe state from persisted receipts after a restart."""
    log = Path(agent.evidence_dir) / "predictions.jsonl"
    if not log.exists():
        return
    last = None
    for line in log.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if record.get("http_status") in (200, 201) and record.get("session_id") == agent.session_id:
            last = record
    if last:
        agent.last_event_id = last.get("event_id")
        agent.last_receipt_id = (last.get("receipt") or {}).get("receipt_id")


def _commit_loop(interval: int = 30) -> None:
    while True:
        time.sleep(interval)
        try:
            volume.commit()
        except Exception:  # keep the service alive; next tick retries
            pass


@app.function(
    image=image,
    secrets=secrets,
    volumes={str(VOL): volume},
    cpu=0.125,
    memory=256,
    min_containers=1,   # keep the poller resident; Modal replaces a failed container
    max_containers=1,   # never two pollers -> no concurrent double submission
    timeout=600,        # per-request limit; the container itself stays up
)
@modal.concurrent(max_inputs=20)
@modal.asgi_app()
def web():
    import sys

    _prepare_state()
    sys.path.insert(0, str(APP_DIR))
    from src.service import create_app

    fastapi_app = create_app()
    _restore_last_accepted(fastapi_app.state.agent)
    threading.Thread(target=_commit_loop, name="volume-commit", daemon=True).start()
    return fastapi_app


@app.function(image=image, cpu=0.125, memory=128, schedule=modal.Period(minutes=30))
def watchdog() -> None:
    """Ping /health so a missing container is recreated; logs the result."""
    import httpx

    url = web.get_web_url()
    try:
        response = httpx.get(f"{url}/health", timeout=60)
        print(f"health {response.status_code}")
    except httpx.HTTPError as error:
        print(f"health error {type(error).__name__}")
