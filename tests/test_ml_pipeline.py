import unittest

import numpy as np

from src.ml_pipeline import (
    LOOKBACK,
    build_supervised_dataset,
    evaluate_candidates,
    historical_baseline_probability,
    walk_forward_splits,
)
from src.model_types import HistoricalBaselineModel


def make_bars(close_values: list[float]) -> list[dict[str, object]]:
    rows = []
    for index, close in enumerate(close_values):
        rows.append(
            {
                "date": f"2020-01-{index + 1:02d}",
                "open": close,
                "high": close + 1,
                "low": close - 1,
                "close": close,
                "volume": 1000 + index,
            }
        )
    return rows


class MLFeatureAndEvaluationTests(unittest.TestCase):
    def test_labels_use_next_session_and_exclude_final_visible_row(self) -> None:
        closes = [100.0 + index for index in range(LOOKBACK)]
        closes.extend([130.0, 130.0, 129.0])
        features, labels, feature_dates, source_indices = build_supervised_dataset(
            make_bars(closes)
        )

        self.assertEqual(len(features), len(closes) - LOOKBACK - 1)
        self.assertEqual(source_indices[-1], len(closes) - 2)
        self.assertEqual(feature_dates[-1], "2020-01-22")
        self.assertEqual(labels.tolist(), [0, 0])

    def test_features_for_today_do_not_change_when_future_bars_change(self) -> None:
        closes = [100.0 + index for index in range(LOOKBACK + 4)]
        original = make_bars(closes)
        changed_future = make_bars(closes)
        changed_future[-1]["close"] = 9999.0
        changed_future[-1]["high"] = 10000.0

        original_features, _, _, _ = build_supervised_dataset(original)
        changed_features, _, _, _ = build_supervised_dataset(changed_future)
        np.testing.assert_array_equal(original_features, changed_features)

    def test_baseline_uses_last_60_labels_and_clips_probability(self) -> None:
        labels = np.asarray([0] * 100 + [1] * 60, dtype=int)
        self.assertEqual(historical_baseline_probability(labels), 0.95)
        self.assertEqual(historical_baseline_probability(np.asarray([0] * 70)), 0.05)
        self.assertEqual(historical_baseline_probability(np.asarray([1] * 20)), 0.95)

    def test_walk_forward_splits_are_strictly_chronological(self) -> None:
        splits = walk_forward_splits(100)
        self.assertEqual(len(splits), 5)
        for train_indices, test_indices in splits:
            self.assertLess(train_indices[-1], test_indices[0])
            self.assertEqual(train_indices.tolist(), list(range(train_indices[-1] + 1)))

    def test_candidate_selection_uses_lowest_brier_including_baseline(self) -> None:
        rng = np.random.default_rng(42)
        features = rng.normal(size=(120, 4))
        labels = np.tile(np.asarray([0, 1], dtype=int), 60)
        metrics, selected = evaluate_candidates(features, labels)
        supervised = {"strongly_regularized_logistic", "decision_tree"}
        self.assertIn(selected, supervised)
        self.assertEqual(selected, min(supervised, key=lambda name: metrics[name]["brier"]))
        self.assertEqual(
            set(metrics),
            {"historical_60_label_baseline", "strongly_regularized_logistic", "decision_tree"},
        )

    def test_baseline_serving_model_returns_finite_probability(self) -> None:
        model = HistoricalBaselineModel(0.63)
        probabilities = model.predict_proba(np.zeros((3, 2)))
        self.assertEqual(probabilities.shape, (3, 2))
        self.assertTrue(np.all(np.isfinite(probabilities)))
        self.assertTrue(np.all((probabilities >= 0.0) & (probabilities <= 1.0)))
        np.testing.assert_allclose(probabilities.sum(axis=1), 1.0)


if __name__ == "__main__":
    unittest.main()