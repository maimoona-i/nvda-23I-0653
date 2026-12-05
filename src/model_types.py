"""Import-stable model classes used by serialized serving artifacts."""

import numpy as np


class HistoricalBaselineModel:
    """Constant-probability serving form of the specified trailing-label baseline."""

    def __init__(self, probability_up: float) -> None:
        self.probability_up = probability_up
        self.classes_ = np.asarray([0, 1], dtype=int)

    def predict_proba(self, features: np.ndarray) -> np.ndarray:
        probabilities = np.full(len(features), self.probability_up, dtype=float)
        return np.column_stack((1.0 - probabilities, probabilities))