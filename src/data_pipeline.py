"""Extract and snapshot NVDA bars using only the Python standard library."""

import argparse
import csv
from datetime import date
from pathlib import Path
import sys

from src.validation import BAR_FIELDS, validate_bars

RAW_PATH = Path("data/raw/all_stocks_5yr.csv")
NVDA_PATH = Path("data/nvda.csv")


def _write_rows(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as output_file:
        writer = csv.DictWriter(output_file, fieldnames=BAR_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def extract_nvda(source_path: Path = RAW_PATH, output_path: Path = NVDA_PATH) -> int:
    """Filter Name == NVDA, sort by date, and write exactly the six bar fields."""
    selected_rows: list[dict[str, str]] = []
    with source_path.open(newline="", encoding="utf-8") as source_file:
        reader = csv.DictReader(source_file)
        if reader.fieldnames is None or not set((*BAR_FIELDS, "Name")).issubset(reader.fieldnames):
            raise ValueError("source CSV must contain date,open,high,low,close,volume,Name")
        for row in reader:
            if row.get("Name") == "NVDA":
                selected_rows.append({field: row[field] for field in BAR_FIELDS})

    selected_rows.sort(key=lambda row: row["date"])
    _write_rows(output_path, selected_rows)
    dates = [row["date"] for row in selected_rows]
    first_date = dates[0] if dates else "none"
    last_date = dates[-1] if dates else "none"
    print(f"Rows: {len(selected_rows)}")
    print(f"Date range: {first_date} to {last_date}")
    return len(selected_rows)


def validate_csv(input_path: Path) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    with input_path.open(newline="", encoding="utf-8") as input_file:
        reader = csv.DictReader(input_file)
        if reader.fieldnames is None or not set(BAR_FIELDS).issubset(reader.fieldnames):
            raise ValueError("input CSV must contain date,open,high,low,close,volume")
        return validate_bars(reader)


def create_snapshot(
    input_path: Path,
    output_path: Path,
    through: str | None = None,
) -> int:
    """Write a validated full or cutoff-limited snapshot without changing values."""
    valid_rows, rejected_rows = validate_csv(input_path)
    if rejected_rows:
        raise ValueError(f"refusing snapshot: {len(rejected_rows)} input rows failed validation")
    if through is not None:
        try:
            cutoff = date.fromisoformat(through)
        except ValueError as error:
            raise ValueError("cutoff must be an ISO date (YYYY-MM-DD)") from error
        if cutoff.isoformat() != through:
            raise ValueError("cutoff must be an ISO date (YYYY-MM-DD)")
        valid_rows = [row for row in valid_rows if row["date"] <= through]
        if not valid_rows:
            raise ValueError("cutoff produced an empty snapshot")
    _write_rows(output_path, valid_rows)
    print(f"Snapshot rows: {len(valid_rows)}")
    print(f"Snapshot date range: {valid_rows[0]['date']} to {valid_rows[-1]['date']}")
    return len(valid_rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    extract_parser = commands.add_parser("extract")
    extract_parser.add_argument("--source", type=Path, default=RAW_PATH)
    extract_parser.add_argument("--output", type=Path, default=NVDA_PATH)
    validate_parser = commands.add_parser("validate")
    validate_parser.add_argument("--input", type=Path, default=NVDA_PATH)
    snapshot_parser = commands.add_parser("snapshot")
    snapshot_parser.add_argument("--input", type=Path, default=NVDA_PATH)
    snapshot_parser.add_argument("--output", type=Path, required=True)
    snapshot_parser.add_argument("--through")
    arguments = parser.parse_args()

    try:
        if arguments.command == "extract":
            extract_nvda(arguments.source, arguments.output)
            return 0
        if arguments.command == "validate":
            valid_rows, rejected_rows = validate_csv(arguments.input)
            print(f"Valid rows: {len(valid_rows)}")
            print(f"Rejected rows: {len(rejected_rows)}")
            for rejected in rejected_rows:
                print(
                    f"Row {rejected['row_number']}: "
                    + "; ".join(rejected["reasons"]),
                    file=sys.stderr,
                )
            return 1 if rejected_rows else 0
        create_snapshot(arguments.input, arguments.output, arguments.through)
        return 0
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())