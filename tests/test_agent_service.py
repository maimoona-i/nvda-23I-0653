import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from fastapi.testclient import TestClient

from src.agent import ReplayAgent
from src.service import create_app


class AgentServiceTests(unittest.TestCase):
    def test_offline_status_and_health_ready_contract(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict("os.environ", {
                "DATA_MODE":"offline", "EVIDENCE_PATH":directory,
            }):
                app = create_app()
                with TestClient(app) as client:
                    self.assertEqual(client.get("/health").status_code, 200)
                    self.assertIn("roll_no", client.get("/health").json())
                    ready = client.get("/ready")
                    self.assertIn(ready.status_code, {200, 503})
                    self.assertIn("model_version", ready.json())
                    status = client.get("/agent/status").json()
                    self.assertEqual(status["roll_no"], "23I-0653")
                    self.assertIn("state", status)
                    metrics = client.get("/metrics")
                    self.assertEqual(metrics.status_code, 200)
                    self.assertIn("nvda_predictions_total", metrics.text)
                    self.assertIn("nvda_submission_failures_total", metrics.text)

    def test_replay_requires_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict("os.environ", {
                "DATA_MODE":"replay", "MARKET_API_URL":"", "MARKET_API_TOKEN":"",
                "SESSION_ID":"", "ROLL_NO":"23I-0653", "EVIDENCE_PATH":directory,
            }):
                agent = ReplayAgent()
                error = agent.validate_config()
                self.assertIn("requires", error or "")


if __name__ == "__main__":
    unittest.main()
