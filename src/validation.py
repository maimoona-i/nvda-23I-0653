"""Validation for historical and replay OHLCV bars."""

from collections.abc import Iterable, Mapping
from datetime import date
import math
from typing import Any

BAR_FIELDS = ("date", "open", "high", "low", "close", "volume")
PRICE_FIELDS = ("open", "high", "low", "close")


def _parse_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_finite_number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def validate_bars(
    rows: Iterable[object],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return normalized valid bars and rejected input rows with reasons."""
    valid_rows: list[dict[str, Any]] = []
    rejected_rows: list[dict[str, Any]] = []
    seen_dates: set[date] = set()
    previous_valid_date: date | None = None

    for row_number, source in enumerate(rows, start=1):
        if not isinstance(source, Mapping):
            rejected_rows.append(
                {"row_number": row_number, "row": source, "reasons": ["row must be an object"]}
            )
            continue

        raw = dict(source)
        reasons: list[str] = []
        parsed_date = _parse_date(raw.get("date"))
        if parsed_date is None:
            reasons.append("date must be a valid ISO date (YYYY-MM-DD)")
        else:
            if parsed_date in seen_dates:
                reasons.append("date must be unique")
            else:
                seen_dates.add(parsed_date)
            if previous_valid_date is not None and parsed_date <= previous_valid_date:
                reasons.append("dates must be in strictly increasing order")

        normalized: dict[str, Any] = {"date": raw.get("date")}
        parsed_prices: dict[str, float | None] = {}
        for field in PRICE_FIELDS:
            value = _parse_finite_number(raw.get(field))
            parsed_prices[field] = value
            if value is None or value <= 0:
                reasons.append(f"{field} must be a finite positive number")
            else:
                normalized[field] = value

        volume = _parse_finite_number(raw.get("volume"))
        if volume is None or volume < 0 or not volume.is_integer():
            reasons.append("volume must be a nonnegative integer")
        else:
            normalized["volume"] = int(volume)

        if all(value is not None for value in parsed_prices.values()):
            open_price = parsed_prices["open"]
            high_price = parsed_prices["high"]
            low_price = parsed_prices["low"]
            close_price = parsed_prices["close"]
            if high_price < open_price or high_price < close_price:
                reasons.append("high must be at least open and close")
            if low_price > open_price or low_price > close_price:
                reasons.append("low must be at most open and close")
            if high_price < low_price:
                reasons.append("high must be at least low")

        if reasons:
            rejected_rows.append(
                {"row_number": row_number, "row": raw, "reasons": reasons}
            )
            continue

        valid_rows.append({field: normalized[field] for field in BAR_FIELDS})
        previous_valid_date = parsed_date

    return valid_rows, rejected_rows