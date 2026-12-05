"""Development-only local mock of the instructor market API."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import csv
import json
import math
import os
from pathlib import Path
import re
import time
from typing import Any
import uuid

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
import uvicorn

from src.validation import BAR_FIELDS, validate_bars

MAX_AGENT_EVENT_BYTES = 64 * 1024
HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")
PREDICTION_FIELDS = {
    "schema_version",
    "roll_no",
    "session_id",
    "event_id",
    "symbol",
    "as_of",
    "target_date",
    "status",
    "direction",
    "probability_up",
    "model_version",
    "model_sha256",
    "trained_through",
    "data_sha256",
    "drift_detected",
    "reason_code",
}
AGENT_EVENT_FIELDS = {
    "schema_version",
    "roll_no",
    "session_id",
    "event_id",
    "evidence_id",
    "timestamp_utc",
    "action",
    "outcome",
    "model_version",
    "details",
}
AGENT_ACTIONS = {
    "FETCH",
    "VALIDATE",
    "DRIFT_CHECK",
    "RETRAIN_REQUESTED",
    "TRAIN",
    "QUALITY_CHECK",
    "PROMOTE",
    "REJECT",
    "PREDICT",
    "SUBMIT",
    "ABSTAIN",
    "ERROR",
}
SESSION_LEVEL_ACTIONS = {"RETRAIN_REQUESTED", "TRAIN", "QUALITY_CHECK", "PROMOTE", "REJECT"}
ABSTENTION_REASONS = {
    "INVALID_DATA",
    "INSUFFICIENT_DATA",
    "MODEL_UNAVAILABLE",
    "DRIFT_UNSAFE",
}
MALFORMED_OPTIONS = {"null_close", "duplicate_date", "negative_volume", "invalid_ohlc"}


@dataclass(frozen=True)
class MockOptions:
    enabled: bool = False
    data_mode: str = "offline"
    csv_path: Path = Path("data/nvda.csv")
    cutoff_date: str = "2017-02-07"
    session_id: str = "local-mock-session"
    roll_no: str = "23I-0653"
    token: str = "local-mock-token"
    wait_seconds: float = 5.0
    open_seconds: float = 90.0
    closed_seconds: float = 2.0
    poll_seconds: int = 1
    evidence_window_seconds: int = 600
    malformed_rows: frozenset[str] = field(default_factory=frozenset)
    repair_bar: bool = False
    price_shift: float = 1.0
    volatility_shift: float = 1.0
    volume_shift: float = 1.0
    shift_after_date: str | None = None
    transient_status: int | None = None
    transient_count: int = 0
    retry_after_seconds: int = 1


def _read_options_from_environment() -> MockOptions:
    malformed = frozenset(
        value.strip()
        for value in os.getenv("MOCK_MALFORMED_ROWS", "").split(",")
        if value.strip()
    )
    transient_status = os.getenv("MOCK_TRANSIENT_STATUS")
    return MockOptions(
        enabled=os.getenv("ENABLE_INSTRUCTOR_MOCK", "0") == "1",
        data_mode=os.getenv("DATA_MODE", "offline").lower(),
        csv_path=Path(os.getenv("MOCK_CSV_PATH", "data/nvda.csv")),
        cutoff_date=os.getenv("MOCK_CUTOFF_DATE", "2017-02-07"),
        session_id=os.getenv("MOCK_SESSION_ID", "local-mock-session"),
        roll_no=os.getenv("ROLL_NO", "23I-0653"),
        token=os.getenv("MOCK_MARKET_API_TOKEN", "local-mock-token"),
        wait_seconds=float(os.getenv("MOCK_WAIT_SECONDS", "5")),
        open_seconds=float(os.getenv("MOCK_OPEN_SECONDS", "90")),
        closed_seconds=float(os.getenv("MOCK_CLOSED_SECONDS", "2")),
        poll_seconds=int(os.getenv("MOCK_POLL_SECONDS", "1")),
        malformed_rows=malformed,
        repair_bar=os.getenv("MOCK_REPAIR_BAR", "0") == "1",
        price_shift=float(os.getenv("MOCK_PRICE_SHIFT", "1")),
        volatility_shift=float(os.getenv("MOCK_VOLATILITY_SHIFT", "1")),
        volume_shift=float(os.getenv("MOCK_VOLUME_SHIFT", "1")),
        shift_after_date=os.getenv("MOCK_SHIFT_AFTER_DATE") or None,
        transient_status=int(transient_status) if transient_status else None,
        transient_count=int(os.getenv("MOCK_TRANSIENT_COUNT", "0")),
        retry_after_seconds=int(os.getenv("MOCK_RETRY_AFTER_SECONDS", "1")),
    )


def _iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_iso_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _error(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"error_code": code, "message": message},
        headers=headers,
    )


class ReplayState:
    def __init__(
        self,
        options: MockOptions,
        monotonic: Callable[[], float],
        utcnow: Callable[[], datetime],
    ) -> None:
        self.options = options
        self.monotonic = monotonic
        self.utcnow = utcnow
        self.bars = self._load_bars(options.csv_path)
        cutoff = _parse_iso_date(options.cutoff_date)
        if cutoff is None:
            raise ValueError("MOCK_CUTOFF_DATE must be an ISO date (YYYY-MM-DD)")
        self.cutoff_index = max(
            (index for index, bar in enumerate(self.bars) if bar["date"] <= cutoff.isoformat()),
            default=-1,
        )
        self.event_indices = [
            index
            for index in range(len(self.bars) - 1)
            if self.bars[index]["date"] > cutoff.isoformat()
        ]
        self.phase = "WAITING"
        self.event_sequence = 0
        self.phase_started = monotonic()
        self.deadline_utc: datetime | None = None
        self.evidence_deadline_utc: datetime | None = None
        self.transient_remaining = options.transient_count
        self.predictions: dict[tuple[str, str, str], tuple[str, dict[str, Any]]] = {}
        self.agent_events: dict[tuple[str, str, str], tuple[str, dict[str, Any]]] = {}
        self.released_event_ids: set[str] = set()

    @staticmethod
    def _load_bars(path: Path) -> list[dict[str, Any]]:
        if not path.is_file():
            raise ValueError(f"mock CSV not found: {path}; run `make data` first")
        with path.open(newline="", encoding="utf-8") as source:
            reader = csv.DictReader(source)
            if reader.fieldnames is None or not set(BAR_FIELDS).issubset(reader.fieldnames):
                raise ValueError(f"mock CSV must contain {','.join(BAR_FIELDS)}")
            valid, rejected = validate_bars(reader)
        if rejected:
            raise ValueError(f"mock CSV contains {len(rejected)} invalid bars")
        if len(valid) < 2:
            raise ValueError("mock CSV must contain at least two valid bars")
        return valid

    @property
    def event_count(self) -> int:
        return len(self.event_indices)

    @property
    def current_event_index(self) -> int | None:
        if self.phase not in {"OPEN", "CLOSED"} or self.event_sequence >= self.event_count:
            return None
        return self.event_indices[self.event_sequence]

    @property
    def current_event_id(self) -> str | None:
        if self.current_event_index is None:
            return None
        event_id = f"evt-{self.event_sequence + 1:06d}"
        self.released_event_ids.add(event_id)
        return event_id

    def refresh(self) -> None:
        now = self.monotonic()
        while True:
            elapsed = now - self.phase_started
            if self.phase == "WAITING" and elapsed >= self.options.wait_seconds:
                if self.event_count == 0:
                    self.phase = "FINISHED"
                    self.evidence_deadline_utc = self.utcnow() + timedelta(
                        seconds=self.options.evidence_window_seconds
                    )
                else:
                    self._enter_open(now)
                continue
            if self.phase == "OPEN" and elapsed >= self.options.open_seconds:
                self.phase = "CLOSED"
                self.phase_started = now
                continue
            if self.phase == "CLOSED" and elapsed >= self.options.closed_seconds:
                self.event_sequence += 1
                if self.event_sequence >= self.event_count:
                    self.phase = "FINISHED"
                    self.phase_started = now
                    self.deadline_utc = None
                    self.evidence_deadline_utc = self.utcnow() + timedelta(
                        seconds=self.options.evidence_window_seconds
                    )
                else:
                    self._enter_open(now)
                continue
            return

    def _enter_open(self, now: float) -> None:
        self.phase = "OPEN"
        self.phase_started = now
        self.deadline_utc = self.utcnow() + timedelta(seconds=self.options.open_seconds)

    def event_dates(self) -> tuple[str | None, str | None, str | None]:
        index = self.current_event_index
        if index is None:
            return None, None, None
        return (
            str(self.bars[index]["date"]),
            str(self.bars[index + 1]["date"]),
            self.current_event_id,
        )

    def session_payload(self) -> dict[str, Any]:
        self.refresh()
        as_of: str | None = None
        next_session: str | None = None
        event_id: str | None = None
        if self.phase in {"OPEN", "CLOSED"}:
            as_of, next_session, event_id = self.event_dates()
        elif self.phase == "FINISHED":
            as_of = str(self.bars[-1]["date"])
        deadline = _iso_utc(self.deadline_utc) if self.deadline_utc is not None else None
        evidence_deadline = (
            _iso_utc(self.evidence_deadline_utc)
            if self.evidence_deadline_utc is not None
            else None
        )
        return {
            "session_id": self.options.session_id,
            "symbol": "NVDA",
            "mode": "REPLAY",
            "phase": self.phase,
            "as_of": as_of,
            "next_session": next_session,
            "event_id": event_id,
            "deadline_utc": deadline,
            "poll_seconds": self.options.poll_seconds,
            "evidence_deadline_utc": evidence_deadline,
        }

    def _shift_bar(self, source: Mapping[str, Any]) -> dict[str, Any]:
        bar = dict(source)
        threshold = self.options.shift_after_date or self.options.cutoff_date
        if str(bar["date"]) <= threshold:
            return bar
        price_factor = self.options.price_shift
        for field_name in ("open", "high", "low", "close"):
            bar[field_name] = float(bar[field_name]) * price_factor
        if self.options.volatility_shift != 1.0:
            top = max(float(bar["open"]), float(bar["close"]))
            bottom = min(float(bar["open"]), float(bar["close"]))
            upper_wick = float(bar["high"]) - top
            lower_wick = bottom - float(bar["low"])
            bar["high"] = top + upper_wick * self.options.volatility_shift
            bar["low"] = bottom - lower_wick * self.options.volatility_shift
        if self.options.volume_shift != 1.0:
            bar["volume"] = int(round(int(bar["volume"]) * self.options.volume_shift))
        return bar

    def bars_payload(self, limit: int) -> dict[str, Any]:
        self.refresh()
        event_index = self.current_event_index
        if self.phase == "WAITING":
            end_index = self.cutoff_index
            as_of = None
            event_id = None
        elif self.phase in {"OPEN", "CLOSED"}:
            end_index = event_index if event_index is not None else self.cutoff_index
            as_of, _, event_id = self.event_dates()
        else:
            end_index = len(self.bars) - 1
            as_of = str(self.bars[-1]["date"])
            event_id = None

        visible = [self._shift_bar(row) for row in self.bars[: end_index + 1]]
        target_index = self.event_indices[0] if self.event_indices else None
        inject_malformed = (
            target_index is not None
            and target_index <= end_index
            and bool(self.options.malformed_rows)
            and (self.event_sequence == 0 or not self.options.repair_bar)
        )
        if inject_malformed:
            local_target = target_index
            target_bar = visible[local_target]
            if "null_close" in self.options.malformed_rows:
                target_bar["close"] = None
            if "negative_volume" in self.options.malformed_rows:
                target_bar["volume"] = -1
            if "invalid_ohlc" in self.options.malformed_rows:
                target_bar["high"] = min(float(target_bar["open"]), float(target_bar["close"] or target_bar["open"])) - 0.01
            if "duplicate_date" in self.options.malformed_rows:
                visible.insert(local_target + 1, dict(target_bar))

        visible = visible[-limit:]
        return {
            "session_id": self.options.session_id,
            "event_id": event_id,
            "as_of": as_of,
            "bars": visible,
        }

    def take_transient_error(self) -> int | None:
        if self.transient_remaining <= 0 or self.options.transient_status is None:
            return None
        self.transient_remaining -= 1
        return self.options.transient_status


def _validate_options(options: MockOptions) -> None:
    if options.enabled and options.data_mode == "replay":
        raise ValueError("instructor API mock is development-only and cannot run in DATA_MODE=replay")
    if options.data_mode not in {"offline", "replay"}:
        raise ValueError("DATA_MODE must be offline or replay")
    if not options.session_id or not options.roll_no or not options.token:
        raise ValueError("mock session ID, roll number, and token must be nonempty")
    if options.wait_seconds < 0 or options.open_seconds <= 0 or options.closed_seconds < 0:
        raise ValueError("mock phase durations must be nonnegative and OPEN must be positive")
    if options.poll_seconds < 1 or options.transient_count < 0 or options.retry_after_seconds < 0:
        raise ValueError("poll and transient retry settings are invalid")
    if options.transient_status not in {None, 429, 503}:
        raise ValueError("MOCK_TRANSIENT_STATUS must be 429 or 503")
    if options.price_shift <= 0 or options.volatility_shift <= 0 or options.volume_shift <= 0:
        raise ValueError("mock shift multipliers must be positive")
    if not options.malformed_rows.issubset(MALFORMED_OPTIONS):
        raise ValueError(f"unsupported malformed row switches: {sorted(options.malformed_rows - MALFORMED_OPTIONS)}")
    if _parse_iso_date(options.cutoff_date) is None:
        raise ValueError("MOCK_CUTOFF_DATE must be an ISO date (YYYY-MM-DD)")
    if options.shift_after_date is not None and _parse_iso_date(options.shift_after_date) is None:
        raise ValueError("MOCK_SHIFT_AFTER_DATE must be an ISO date (YYYY-MM-DD)")


def create_app(
    options: MockOptions | None = None,
    *,
    monotonic: Callable[[], float] = time.monotonic,
    utcnow: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> FastAPI:
    options = options or _read_options_from_environment()
    _validate_options(options)
    app = FastAPI(title="Local Instructor API Mock", docs_url=None, redoc_url=None)
    app.state.mock_enabled = options.enabled
    app.state.replay_state = ReplayState(options, monotonic, utcnow) if options.enabled else None

    @app.middleware("http")
    async def require_development_mode(request: Request, call_next: Callable[..., Any]) -> Any:
        if not options.enabled or options.data_mode != "offline":
            return _error(404, "MOCK_DISABLED", "local instructor mock is disabled")
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_: Request, __: RequestValidationError) -> JSONResponse:
        return _error(422, "INVALID_PAYLOAD", "request parameters do not match the contract")

    def authorize(request: Request) -> JSONResponse | None:
        if request.headers.get("authorization") != f"Bearer {options.token}":
            return _error(401, "UNAUTHORIZED", "invalid bearer token")
        return None

    def maybe_transient(state: ReplayState) -> JSONResponse | None:
        status = state.take_transient_error()
        if status is None:
            return None
        code = "RATE_LIMITED" if status == 429 else "TEMPORARILY_UNAVAILABLE"
        return _error(
            status,
            code,
            "development mock transient failure",
            headers={"Retry-After": str(options.retry_after_seconds)},
        )

    @app.get("/v1/session")
    async def get_session(request: Request) -> Any:
        auth_error = authorize(request)
        if auth_error is not None:
            return auth_error
        return app.state.replay_state.session_payload()

    @app.get("/v1/bars")
    async def get_bars(
        request: Request,
        limit: int = Query(default=750, ge=1, le=1500),
    ) -> Any:
        auth_error = authorize(request)
        if auth_error is not None:
            return auth_error
        return app.state.replay_state.bars_payload(limit)

    @app.post("/v1/predictions")
    async def post_prediction(request: Request) -> Any:
        auth_error = authorize(request)
        if auth_error is not None:
            return auth_error
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return _error(422, "INVALID_PAYLOAD", "Content-Type must be application/json")
        state: ReplayState = app.state.replay_state
        transient = maybe_transient(state)
        if transient is not None:
            return transient
        try:
            payload = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            return _error(422, "INVALID_PAYLOAD", "request body must be valid JSON")
        if not isinstance(payload, dict) or set(payload) != PREDICTION_FIELDS:
            return _error(422, "INVALID_PAYLOAD", "prediction payload fields do not match schema 1.0")
        if payload["roll_no"] != options.roll_no or payload["session_id"] != options.session_id:
            return _error(403, "IDENTITY_MISMATCH", "prediction identity does not match this mock session")
        if not isinstance(payload["event_id"], str) or not payload["event_id"]:
            return _error(422, "INVALID_PAYLOAD", "event_id must be a nonempty string")

        idempotency_key = (str(payload["session_id"]), str(payload["roll_no"]), payload["event_id"])
        prior = state.predictions.get(idempotency_key)
        try:
            encoded_payload = _canonical_json(payload)
        except (TypeError, ValueError):
            return _error(422, "INVALID_PAYLOAD", "prediction contains a non-JSON or non-finite value")
        if prior is not None:
            if prior[0] == encoded_payload:
                return JSONResponse(status_code=200, content=prior[1])
            return _error(409, "CONFLICTING_DUPLICATE", "event already has a different accepted payload")

        session = state.session_payload()
        if session["phase"] != "OPEN" or payload["event_id"] != session["event_id"]:
            return _error(409, "STALE_OR_CLOSED_EVENT", "new predictions are accepted only for the current OPEN event")
        invalid = _validate_prediction(payload, session)
        if invalid is not None:
            return invalid

        receipt = {
            "receipt_id": uuid.uuid4().hex,
            "accepted_at": _iso_utc(utcnow()),
            "status": "ACCEPTED",
        }
        state.predictions[idempotency_key] = (encoded_payload, receipt)
        return JSONResponse(status_code=201, content=receipt)

    @app.post("/v1/agent-events")
    async def post_agent_event(request: Request) -> Any:
        auth_error = authorize(request)
        if auth_error is not None:
            return auth_error
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            return _error(422, "INVALID_PAYLOAD", "Content-Type must be application/json")
        state: ReplayState = app.state.replay_state
        state.refresh()
        if (
            state.phase == "FINISHED"
            and state.evidence_deadline_utc is not None
            and utcnow() > state.evidence_deadline_utc
        ):
            return _error(409, "EVIDENCE_CUTOFF_PASSED", "the mock evidence deadline has passed")
        transient = maybe_transient(state)
        if transient is not None:
            return transient

        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_AGENT_EVENT_BYTES:
                return _error(413, "PAYLOAD_TOO_LARGE", "agent event exceeds 64 KiB")
        try:
            payload = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError):
            return _error(422, "INVALID_PAYLOAD", "request body must be valid JSON")
        if not isinstance(payload, dict) or set(payload) != AGENT_EVENT_FIELDS:
            return _error(422, "INVALID_PAYLOAD", "agent event fields do not match schema 1.0")
        if payload["roll_no"] != options.roll_no or payload["session_id"] != options.session_id:
            return _error(403, "IDENTITY_MISMATCH", "agent event identity does not match this mock session")
        invalid = _validate_agent_event(payload, state)
        if invalid is not None:
            return invalid

        idempotency_key = (
            str(payload["session_id"]),
            str(payload["roll_no"]),
            str(payload["evidence_id"]),
        )
        try:
            encoded_payload = _canonical_json(payload)
        except (TypeError, ValueError):
            return _error(422, "INVALID_PAYLOAD", "agent event contains a non-JSON or non-finite value")
        prior = state.agent_events.get(idempotency_key)
        if prior is not None:
            if prior[0] == encoded_payload:
                return JSONResponse(status_code=200, content=prior[1])
            return _error(409, "CONFLICTING_DUPLICATE", "evidence_id already has a different payload")

        receipt = {
            "receipt_id": uuid.uuid4().hex,
            "accepted_at": _iso_utc(utcnow()),
            "status": "ACCEPTED",
        }
        state.agent_events[idempotency_key] = (encoded_payload, receipt)
        return JSONResponse(status_code=201, content=receipt)

    return app


def _validate_prediction(payload: dict[str, Any], session: dict[str, Any]) -> JSONResponse | None:
    if payload["schema_version"] != "1.0" or payload["symbol"] != "NVDA":
        return _error(422, "INVALID_PAYLOAD", "schema_version or symbol is invalid")
    if payload["as_of"] != session["as_of"] or payload["target_date"] != session["next_session"]:
        return _error(409, "STALE_OR_CLOSED_EVENT", "prediction dates do not match the released event")
    as_of = _parse_iso_date(payload["as_of"])
    trained_through = _parse_iso_date(payload["trained_through"])
    if as_of is None:
        return _error(422, "INVALID_PAYLOAD", "as_of must be a valid ISO date")
    if not isinstance(payload["drift_detected"], bool):
        return _error(422, "INVALID_PAYLOAD", "drift_detected must be boolean")

    status = payload["status"]
    probability = payload["probability_up"]
    direction = payload["direction"]
    if status == "PREDICTED":
        if trained_through is None or trained_through > as_of:
            return _error(422, "INVALID_PAYLOAD", "trained_through is invalid or in the future")
        if (
            isinstance(probability, bool)
            or not isinstance(probability, (int, float))
            or not math.isfinite(float(probability))
            or not 0 <= float(probability) <= 1
            or direction != ("UP" if float(probability) > 0.5 else "DOWN")
            or payload["reason_code"] != "OK"
        ):
            return _error(422, "INVALID_PAYLOAD", "predicted direction, probability, or reason_code is invalid")
        if not isinstance(payload["model_version"], str) or not _is_hash(payload["model_sha256"]):
            return _error(422, "INVALID_PAYLOAD", "predicted model version/hash is invalid")
    elif status == "ABSTAINED":
        if direction is not None or probability is not None or payload["reason_code"] not in ABSTENTION_REASONS:
            return _error(422, "INVALID_PAYLOAD", "abstained prediction fields are invalid")
        if payload["trained_through"] is not None and trained_through is None:
            return _error(422, "INVALID_PAYLOAD", "trained_through must be an ISO date or null")
        if trained_through is not None and trained_through > as_of:
            return _error(422, "INVALID_PAYLOAD", "trained_through cannot be after as_of")
        if payload["model_version"] is not None and not isinstance(payload["model_version"], str):
            return _error(422, "INVALID_PAYLOAD", "model_version must be string or null")
        if payload["model_sha256"] is not None and not _is_hash(payload["model_sha256"]):
            return _error(422, "INVALID_PAYLOAD", "model_sha256 must be lowercase SHA-256 or null")
    else:
        return _error(422, "INVALID_PAYLOAD", "status must be PREDICTED or ABSTAINED")

    if payload["data_sha256"] is None:
        if status != "ABSTAINED" or payload["reason_code"] != "INVALID_DATA":
            return _error(422, "INVALID_PAYLOAD", "data_sha256 may be null only for INVALID_DATA abstentions")
    elif not _is_hash(payload["data_sha256"]):
        return _error(422, "INVALID_PAYLOAD", "data_sha256 must be lowercase SHA-256 hex")
    return None


def _validate_agent_event(payload: dict[str, Any], state: ReplayState) -> JSONResponse | None:
    if payload["schema_version"] != "1.0":
        return _error(422, "INVALID_PAYLOAD", "schema_version must be 1.0")
    evidence_id = payload["evidence_id"]
    if not isinstance(evidence_id, str) or not evidence_id or len(evidence_id) > 128:
        return _error(422, "INVALID_PAYLOAD", "evidence_id must be 1-128 characters")
    action = payload["action"]
    if action not in AGENT_ACTIONS:
        return _error(422, "INVALID_PAYLOAD", "action is not in the agent action enum")
    if not isinstance(payload["outcome"], str) or not payload["outcome"]:
        return _error(422, "INVALID_PAYLOAD", "outcome must be nonempty")
    if payload["model_version"] is not None and not isinstance(payload["model_version"], str):
        return _error(422, "INVALID_PAYLOAD", "model_version must be a string or null")
    if not isinstance(payload["details"], dict):
        return _error(422, "INVALID_PAYLOAD", "details must be a JSON object")
    timestamp = payload["timestamp_utc"]
    if not isinstance(timestamp, str):
        return _error(422, "INVALID_PAYLOAD", "timestamp_utc must be RFC3339 UTC")
    try:
        parsed_timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    except ValueError:
        return _error(422, "INVALID_PAYLOAD", "timestamp_utc must be RFC3339 UTC")
    if parsed_timestamp.tzinfo is None or parsed_timestamp.utcoffset() != timedelta(0):
        return _error(422, "INVALID_PAYLOAD", "timestamp_utc must be UTC")

    event_id = payload["event_id"]
    if event_id is None:
        if action not in SESSION_LEVEL_ACTIONS:
            return _error(409, "INVALID_EVENT", "event_id may be null only for session-level actions")
    elif not isinstance(event_id, str) or event_id not in state.released_event_ids:
        return _error(409, "INVALID_EVENT", "event_id has not been released by this session")
    return None


def _is_hash(value: object) -> bool:
    return isinstance(value, str) and HASH_PATTERN.fullmatch(value) is not None


def _create_module_app() -> FastAPI:
    return create_app(_read_options_from_environment())


app = _create_module_app()


def main() -> None:
    if not app.state.mock_enabled:
        raise SystemExit("Set ENABLE_INSTRUCTOR_MOCK=1 to run the local development mock")
    if os.getenv("DATA_MODE", "offline").lower() == "replay":
        raise SystemExit("Refusing to start local mock with DATA_MODE=replay")
    host = os.getenv("MOCK_HOST", "127.0.0.1")
    port = int(os.getenv("MOCK_PORT", "8100"))
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()