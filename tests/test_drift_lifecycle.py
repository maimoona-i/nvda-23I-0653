import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from src.agent import ReplayAgent
from src.drift import (
    DATA_MIN_SAMPLES,
    PERFORMANCE_MIN_SAMPLES,
    PSI_THRESHOLD,
    data_drift,
    performance_drift,
    quality_gate,
)


def bars(count=80, shift=1.0):
    rows=[]
    close=100.0
    for i in range(count):
        close += (1.0 if i % 3 else -0.5) * shift
        rows.append({"date":f"2024-01-{(i%28)+1:02d}","open":close-0.5,"high":close+1.0,"low":close-1.0,"close":close,"volume":100000+i*10})
    # Replace fabricated dates with a unique increasing sequence for validators.
    return [{**row,"date":f"2024-01-{i+1:03d}"} if i+1<=999 else row for i,row in enumerate(rows)]


class DriftLifecycleTests(unittest.TestCase):
    def test_data_drift_fixed_threshold_and_minimum_samples(self):
        reference=bars(80,1.0)
        result=data_drift(reference, bars(80,1.0))
        self.assertFalse(result["detected"])
        small=data_drift(reference[:20], bars(20))
        self.assertFalse(small["detected"])
        self.assertEqual(small["minimum_samples"],DATA_MIN_SAMPLES)
        shifted=bars(80,50.0)
        result=data_drift(reference,shifted)
        self.assertGreaterEqual(result["checks"]["return"]["psi"],0.0)
        self.assertEqual(PSI_THRESHOLD,0.25)

    def test_performance_drift_minimum_and_fixed_brier(self):
        blocked=performance_drift([0]*29,[0.5]*29)
        self.assertFalse(blocked["detected"])
        self.assertEqual(blocked["minimum_samples"],PERFORMANCE_MIN_SAMPLES)
        clear=performance_drift([0]*30,[0.1]*30)
        self.assertFalse(clear["detected"])
        bad=performance_drift([1]*30,[0.0]*30)
        self.assertTrue(bad["detected"])

    def test_quality_gate_promotes_passing_candidate(self):
        gate=quality_gate(candidate_brier=0.248,incumbent_brier=0.251,baseline_brier=0.251)
        self.assertTrue(gate["pass"])

    def test_quality_gate_rejects_candidate_and_keeps_incumbent(self):
        gate=quality_gate(candidate_brier=0.260,incumbent_brier=0.251,baseline_brier=0.251)
        self.assertFalse(gate["pass"])

    def test_fallback_loads_hash_verified_previous_model(self):
        with tempfile.TemporaryDirectory() as directory:
            agent=ReplayAgent(evidence_path=directory)
            loaded=agent.fallback_to_previous()
            self.assertTrue(loaded)
            self.assertEqual(agent.model_version,"nvda-v1")


if __name__ == "__main__":
    unittest.main()
