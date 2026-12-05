import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient

from src.mock_instructor_api import MockOptions, create_app
from src.validation import BAR_FIELDS


class FakeClock:
    def __init__(self) -> None:
        self.elapsed = 100.0
        self.utc = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)

    def monotonic(self) -> float:
        return self.elapsed

    def now(self) -> datetime:
        return self.utc

    def advance(self, seconds: float) -> None:
        self.elapsed += seconds
        self.utc += timedelta(seconds=seconds)


class MockApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.csv_path = Path(self.temporary_directory.name) / "nvda.csv"
        self._write_fixture(self.csv_path)
        self.clock = FakeClock()
        self.options = MockOptions(
            enabled=True,
            data_mode="offline",
            csv_path=self.csv_path,
            cutoff_date="2024-01-03",
            session_id="mock-session-1",
            roll_no="23I-0653",
            token="test-token",
            wait_seconds=2,
            open_seconds=5,
            closed_seconds=1,
            poll_seconds=1,
            evidence_window_seconds=600,
        )
        self.client = TestClient(
            create_app(self.options, monotonic=self.clock.monotonic, utcnow=self.clock.now)
        )
        self.headers = {"Authorization": "Bearer test-token"}

    def tearDown(self) -> None:
        self.client.close()
        self.temporary_directory.cleanup()

    @staticmethod
    def _write_fixture(path: Path) -> None:
        rows = [
            ("2024-01-01", 10.0, 11.0, 9.0, 10.5, 100),
            ("2024-01-02", 10.5, 12.0, 10.0, 11.5, 110),
            ("2024-01-03", 11.5, 12.5, 11.0, 12.0, 120),
            ("2024-01-04", 12.0, 13.0, 11.5, 12.5, 130),
            ("2024-01-05", 12.5, 14.0, 12.0, 13.5, 140),
            ("2024-01-08", 13.5, 14.0, 12.5, 13.0, 150),
            ("2024-01-09", 13.0, 15.0, 12.75, 14.5, 160),
            ("2024-01-10", 14.5, 15.5, 14.0, 15.0, 170),
        ]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="", encoding="utf-8") as output:
            writer = csv.writer(output, lineterminator="\n")
            writer.writerow(BAR_FIELDS)
            writer.writerows(rows)

    def _open_event(self) -> dict[str, object]:
        waiting = self.client.get("/v1/session", headers=self.headers).json()
        self.assertEqual(waiting["phase"], "WAITING")
        self.assertIsNone(waiting["event_id"])
        self.clock.advance(2)
        opened = self.client.get("/v1/session", headers=self.headers).json()
        self.assertEqual(opened["phase"], "OPEN")
        return opened

    def _prediction_payload(self, session: dict[str, object]) -> dict[str, object]:
        return {
            "schema_version": "1.0",
            "roll_no": "23I-0653",
            "session_id": "mock-session-1",
            "event_id": session["event_id"],
            "symbol": "NVDA",
            "as_of": session["as_of"],
            "target_date": session["next_session"],
            "status": "PREDICTED",
            "direction": "UP",
            "probability_up": 0.7,
            "model_version": "nvda-v1",
            "model_sha256": "a" * 64,
            "trained_through": session["as_of"],
            "data_sha256": "b" * 64,
            "drift_detected": False,
            "reason_code": "OK",
        }

    def _agent_event_payload(
        self,
        session: dict[str, object],
        *,
        evidence_id: str = "evidence-1",
    ) -> dict[str, object]:
        return {
            "schema_version": "1.0",
            "roll_no": "23I-0653",
            "session_id": "mock-session-1",
            "event_id": session["event_id"],
            "evidence_id": evidence_id,
            "timestamp_utc": "2026-12-05T10:00:02Z",
            "action": "DRIFT_CHECK",
            "outcome": "CLEAR",
            "model_version": "nvda-v1",
            "details": {"statistic": 0.1, "threshold": 0.2},
        }

    def test_waiting_open_closed_next_event_and_finished(self) -> None:
        warmup = self.client.get("/v1/bars?limit=2", headers=self.headers).json()
        self.assertIsNone(warmup["event_id"])
        self.assertIsNone(warmup["as_of"])
        self.assertEqual(len(warmup["bars"]), 2)

        first = self._open_event()
        self.assertEqual(first["as_of"], "2024-01-04")
        self.assertEqual(first["next_session"], "2024-01-05")
        self.assertTrue(first["deadline_utc"].endswith("Z"))
        bars = self.client.get("/v1/bars?limit=1", headers=self.headers).json()
        self.assertEqual(bars["event_id"], first["event_id"])
        self.assertEqual(bars["as_of"], first["as_of"])
        self.assertEqual(len(bars["bars"]), 1)

        self.clock.advance(5)
        closed = self.client.get("/v1/session", headers=self.headers).json()
        self.assertEqual(closed["phase"], "CLOSED")
        self.clock.advance(1)
        second = self.client.get("/v1/session", headers=self.headers).json()
        self.assertEqual(second["phase"], "OPEN")
        self.assertEqual(second["as_of"], "2024-01-05")
        self.assertEqual(second["next_session"], "2024-01-08")

        for _ in range(self.client.app.state.replay_state.event_count - 1):
            self.clock.advance(5)
            self.assertEqual(self.client.get("/v1/session", headers=self.headers).json()["phase"], "CLOSED")
            self.clock.advance(1)
            phase = self.client.get("/v1/session", headers=self.headers).json()["phase"]
            if phase == "OPEN":
                continue
            self.assertEqual(phase, "FINISHED")
            break
        self.clock.advance(5)
        finished = self.client.get("/v1/session", headers=self.headers).json()
        self.assertEqual(finished["phase"], "FINISHED")
        self.assertEqual(finished["as_of"], "2024-01-10")
        self.assertIsNone(finished["event_id"])
        self.assertIsNone(finished["next_session"])
        self.assertIsNotNone(finished["evidence_deadline_utc"])

    def test_auth_and_limit_contract(self) -> None:
        self.assertEqual(self.client.get("/v1/session").status_code, 401)
        self.assertEqual(self.client.get("/v1/bars?limit=1501", headers=self.headers).status_code, 422)
        self.assertEqual(self.client.get("/v1/bars?limit=0", headers=self.headers).status_code, 422)

    def test_prediction_receipt_idempotency_conflict_and_closed_retry(self) -> None:
        session = self._open_event()
        payload = self._prediction_payload(session)
        first = self.client.post("/v1/predictions", headers=self.headers, json=payload)
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.json()["status"], "ACCEPTED")

        identical = self.client.post("/v1/predictions", headers=self.headers, json=payload)
        self.assertEqual(identical.status_code, 200)
        self.assertEqual(identical.json(), first.json())

        conflict_payload = dict(payload, probability_up=0.8)
        conflict = self.client.post("/v1/predictions", headers=self.headers, json=conflict_payload)
        self.assertEqual(conflict.status_code, 409)

        self.clock.advance(5)
        self.assertEqual(self.client.get("/v1/session", headers=self.headers).json()["phase"], "CLOSED")
        closed_retry = self.client.post("/v1/predictions", headers=self.headers, json=payload)
        self.assertEqual(closed_retry.status_code, 200)

    def test_prediction_payload_validation_and_identity_errors(self) -> None:
        session = self._open_event()
        payload = self._prediction_payload(session)
        bad_token = self.client.post("/v1/predictions", json=payload)
        self.assertEqual(bad_token.status_code, 401)

        wrong_identity = dict(payload, roll_no="00I-0000")
        self.assertEqual(self.client.post("/v1/predictions", headers=self.headers, json=wrong_identity).status_code, 403)

        invalid_probability = dict(payload, probability_up=1.5)
        response = self.client.post("/v1/predictions", headers=self.headers, json=invalid_probability)
        self.assertEqual(response.status_code, 422)
        self.assertIn("error_code", response.json())

        future_training = dict(payload, trained_through="2024-01-05")
        self.assertEqual(self.client.post("/v1/predictions", headers=self.headers, json=future_training).status_code, 422)

        plain_text = self.client.post(
            "/v1/predictions",
            headers={**self.headers, "Content-Type": "text/plain"},
            content=json.dumps(payload),
        )
        self.assertEqual(plain_text.status_code, 422)

    def test_invalid_data_abstention_allows_unavailable_model_fields(self) -> None:
        session = self._open_event()
        payload = self._prediction_payload(session)
        payload.update(
            {
                "status": "ABSTAINED",
                "direction": None,
                "probability_up": None,
                "model_version": None,
                "model_sha256": None,
                "trained_through": None,
                "data_sha256": None,
                "reason_code": "INVALID_DATA",
            }
        )
        response = self.client.post("/v1/predictions", headers=self.headers, json=payload)
        self.assertEqual(response.status_code, 201)

    def test_new_prediction_after_close_is_rejected(self) -> None:
        session = self._open_event()
        self.clock.advance(5)
        self.assertEqual(self.client.get("/v1/session", headers=self.headers).json()["phase"], "CLOSED")
        response = self.client.post(
            "/v1/predictions",
            headers=self.headers,
            json=self._prediction_payload(session),
        )
        self.assertEqual(response.status_code, 409)

    def test_agent_event_receipts_idempotency_and_conflict(self) -> None:
        session = self._open_event()
        payload = self._agent_event_payload(session)
        first = self.client.post("/v1/agent-events", headers=self.headers, json=payload)
        self.assertEqual(first.status_code, 201)
        retry = self.client.post("/v1/agent-events", headers=self.headers, json=payload)
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json(), first.json())

        conflict = self.client.post(
            "/v1/agent-events",
            headers=self.headers,
            json=dict(payload, outcome="DETECTED"),
        )
        self.assertEqual(conflict.status_code, 409)

        self.clock.advance(5)
        self.client.get("/v1/session", headers=self.headers)
        late_event = dict(payload, evidence_id="late-evidence")
        accepted_after_close = self.client.post("/v1/agent-events", headers=self.headers, json=late_event)
        self.assertEqual(accepted_after_close.status_code, 201)

    def test_agent_event_rejects_oversize_and_invalid_fields(self) -> None:
        session = self._open_event()
        payload = self._agent_event_payload(session)
        oversized = dict(payload, details={"blob": "x" * (MAX_BODY := 65_537)})
        response = self.client.post("/v1/agent-events", headers=self.headers, json=oversized)
        self.assertEqual(response.status_code, 413)
        self.assertEqual(len(response.content) > MAX_BODY, False)

        invalid = dict(payload, evidence_id="x" * 129)
        self.assertEqual(self.client.post("/v1/agent-events", headers=self.headers, json=invalid).status_code, 422)

        plain_text = self.client.post(
            "/v1/agent-events",
            headers={**self.headers, "Content-Type": "text/plain"},
            content=json.dumps(payload),
        )
        self.assertEqual(plain_text.status_code, 422)

    def test_agent_events_expire_after_finished_evidence_deadline(self) -> None:
        options = MockOptions(
            **{
                **self.options.__dict__,
                "evidence_window_seconds": 5,
                "wait_seconds": 0,
                "open_seconds": 1,
                "closed_seconds": 0,
            }
        )
        clock = FakeClock()
        client = TestClient(create_app(options, monotonic=clock.monotonic, utcnow=clock.now))
        session = client.get("/v1/session", headers=self.headers).json()
        self.assertEqual(session["phase"], "OPEN")
        event_ids = []
        while session["phase"] != "FINISHED":
            if session["event_id"] is not None:
                event_ids.append(session["event_id"])
            clock.advance(1)
            session = client.get("/v1/session", headers=self.headers).json()
        self.assertTrue(event_ids)
        payload = {
            "schema_version": "1.0",
            "roll_no": "23I-0653",
            "session_id": "mock-session-1",
            "event_id": None,
            "evidence_id": "after-cutoff",
            "timestamp_utc": "2026-12-05T10:00:20Z",
            "action": "TRAIN",
            "outcome": "COMPLETED",
            "model_version": "nvda-v2",
            "details": {},
        }
        clock.advance(6)
        response = client.post("/v1/agent-events", headers=self.headers, json=payload)
        self.assertEqual(response.status_code, 409)
        client.close()

    def test_transient_429_and_503_include_retry_after(self) -> None:
        session = self._open_event()
        for status in (429, 503):
            options = MockOptions(
                **{
                    **self.options.__dict__,
                    "transient_status": status,
                    "transient_count": 1,
                }
            )
            clock = FakeClock()
            client = TestClient(create_app(options, monotonic=clock.monotonic, utcnow=clock.now))
            local_session = client.get("/v1/session", headers=self.headers).json()
            clock.advance(2)
            local_session = client.get("/v1/session", headers=self.headers).json()
            payload = self._agent_event_payload(local_session, evidence_id=f"transient-{status}")
            first = client.post("/v1/agent-events", headers=self.headers, json=payload)
            self.assertEqual(first.status_code, status)
            self.assertEqual(first.headers["retry-after"], "1")
            second = client.post("/v1/agent-events", headers=self.headers, json=payload)
            self.assertEqual(second.status_code, 201)
            client.close()
        self.assertEqual(session["phase"], "OPEN")

    def test_malformed_bar_switches_and_later_repair(self) -> None:
        options = MockOptions(
            **{
                **self.options.__dict__,
                "malformed_rows": frozenset({"null_close", "duplicate_date", "negative_volume", "invalid_ohlc"}),
                "repair_bar": True,
            }
        )
        client = TestClient(create_app(options, monotonic=self.clock.monotonic, utcnow=self.clock.now))
        self.clock.advance(2)
        first = client.get("/v1/session", headers=self.headers).json()
        broken_snapshot = client.get("/v1/bars?limit=750", headers=self.headers).json()
        broken_row = next(row for row in broken_snapshot["bars"] if row["date"] == first["as_of"])
        self.assertIsNone(broken_row["close"])
        self.assertEqual(broken_row["volume"], -1)
        self.assertLess(broken_row["high"], broken_row["open"])
        self.assertEqual(sum(row["date"] == first["as_of"] for row in broken_snapshot["bars"]), 2)

        self.clock.advance(5)
        client.get("/v1/session", headers=self.headers)
        self.clock.advance(1)
        second = client.get("/v1/session", headers=self.headers).json()
        repaired_snapshot = client.get("/v1/bars?limit=750", headers=self.headers).json()
        repaired_row = next(row for row in repaired_snapshot["bars"] if row["date"] == first["as_of"])
        self.assertEqual(repaired_row["close"], 12.5)
        self.assertEqual(repaired_row["volume"], 130)
        self.assertEqual(second["phase"], "OPEN")
        client.close()

    def test_price_volatility_and_volume_shift_switches(self) -> None:
        options = MockOptions(
            **{
                **self.options.__dict__,
                "price_shift": 2.0,
                "volatility_shift": 3.0,
                "volume_shift": 4.0,
            }
        )
        client = TestClient(create_app(options, monotonic=self.clock.monotonic, utcnow=self.clock.now))
        self.clock.advance(2)
        session = client.get("/v1/session", headers=self.headers).json()
        payload = client.get("/v1/bars?limit=750", headers=self.headers).json()
        shifted = next(row for row in payload["bars"] if row["date"] == session["as_of"])
        self.assertEqual(shifted["close"], 25.0)
        self.assertEqual(shifted["volume"], 520)
        self.assertGreater(shifted["high"] - shifted["low"], 1.5 * (13.0 - 11.5))
        client.close()

    def test_mock_is_disabled_by_default_and_forbidden_in_replay(self) -> None:
        disabled = TestClient(create_app(MockOptions(enabled=False)))
        self.assertEqual(disabled.get("/v1/session").status_code, 404)
        disabled.close()
        with self.assertRaisesRegex(ValueError, "development-only"):
            create_app(MockOptions(enabled=True, data_mode="replay"))


if __name__ == "__main__":
    unittest.main()