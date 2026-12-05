import csv
from pathlib import Path
import tempfile
import unittest

from src.data_pipeline import extract_nvda
from src.validation import BAR_FIELDS, validate_bars


def bar(day: str, **updates: object) -> dict[str, object]:
    row: dict[str, object] = {
        "date": day,
        "open": 10.0,
        "high": 12.0,
        "low": 9.0,
        "close": 11.0,
        "volume": 100,
    }
    row.update(updates)
    return row


class ValidateBarsTests(unittest.TestCase):
    def test_normalizes_valid_bar_and_keeps_exact_fields(self) -> None:
        valid, rejected = validate_bars([bar("2020-01-02", volume="0")])
        self.assertEqual(rejected, [])
        self.assertEqual(tuple(valid[0]), BAR_FIELDS)
        self.assertEqual(valid[0]["volume"], 0)
        self.assertEqual(valid[0]["open"], 10.0)

    def test_rejects_bad_dates_duplicates_and_out_of_order_rows(self) -> None:
        valid, rejected = validate_bars(
            [bar("2020-01-02"), bar("2020-01-02"), bar("2020-01-01"), bar("2020-02-30")]
        )
        self.assertEqual(len(valid), 1)
        self.assertIn("date must be unique", rejected[0]["reasons"])
        self.assertIn("dates must be in strictly increasing order", rejected[1]["reasons"])
        self.assertIn("valid ISO date", rejected[2]["reasons"][0])

    def test_rejects_nonfinite_nonpositive_and_inconsistent_prices(self) -> None:
        cases = [
            {"open": float("nan")},
            {"close": float("inf")},
            {"low": 0},
            {"high": 10},
            {"low": 11},
        ]
        for updates in cases:
            with self.subTest(updates=updates):
                valid, rejected = validate_bars([bar("2020-01-02", **updates)])
                self.assertEqual(valid, [])
                self.assertTrue(rejected[0]["reasons"])

    def test_rejects_invalid_volume(self) -> None:
        for volume in (-1, 1.5, float("nan"), float("inf"), True):
            with self.subTest(volume=volume):
                valid, rejected = validate_bars([bar("2020-01-02", volume=volume)])
                self.assertEqual(valid, [])
                self.assertIn("volume must be a nonnegative integer", rejected[0]["reasons"])

    def test_rejects_non_object_rows_with_reason(self) -> None:
        valid, rejected = validate_bars([None])
        self.assertEqual(valid, [])
        self.assertEqual(rejected[0]["reasons"], ["row must be an object"])


class ExtractNvdaTests(unittest.TestCase):
    def test_filters_sorts_and_writes_only_required_columns(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "input.csv"
            output = root / "nested" / "nvda.csv"
            with source.open("w", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(
                    file,
                    fieldnames=[*BAR_FIELDS, "Name"],
                    lineterminator="\n",
                )
                writer.writeheader()
                writer.writerow(bar("2020-01-02", Name="NVDA"))
                writer.writerow(bar("2019-12-31", Name="OTHER"))
                writer.writerow(bar("2020-01-01", Name="NVDA"))

            self.assertEqual(extract_nvda(source, output), 2)
            with output.open(newline="", encoding="utf-8") as file:
                reader = csv.DictReader(file)
                rows = list(reader)
                self.assertEqual(reader.fieldnames, list(BAR_FIELDS))
            self.assertEqual([row["date"] for row in rows], ["2020-01-01", "2020-01-02"])


if __name__ == "__main__":
    unittest.main()