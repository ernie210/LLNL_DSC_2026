import importlib.util
from pathlib import Path
import unittest

import numpy as np


MODULE_PATH = Path(__file__).resolve().parents[1] / "evals" / "evaluate_structural_defects.py"
SPEC = importlib.util.spec_from_file_location("evaluate_structural_defects", MODULE_PATH)
DETECTOR = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(DETECTOR)


def padded(pattern: str) -> np.ndarray:
    return np.asarray([True, True, *[character == "1" for character in pattern], True, True])


class StructuralClassificationTests(unittest.TestCase):
    def enhanced(self, pattern: str, density: float = 100.0, thickness: float = 2.0):
        support = padded(pattern)
        evidence = np.full(len(support), density)
        radii = np.full(len(support), thickness)
        valid = np.ones(len(support))
        legacy = DETECTOR.classify_legacy(support)[0]
        return legacy, DETECTOR.enhanced_features(
            support, evidence, radii, 100.0, 2.0, valid, legacy, 0.75, 0.70
        )

    def test_missing(self):
        legacy, result = self.enhanced("0000000000000000000000")
        self.assertEqual(legacy, "missing")
        self.assertEqual(result["enhanced_classification"], "missing")

    def test_cut_short(self):
        legacy, result = self.enhanced("0000000111111111111111")
        self.assertEqual(legacy, "cut_short")
        self.assertEqual(result["enhanced_classification"], "cut_short")

    def test_disconnected(self):
        legacy, result = self.enhanced("1111110000000111111111")
        self.assertEqual(legacy, "disconnected")
        self.assertEqual(result["enhanced_classification"], "disconnected")

    def test_repeated_short_gaps_are_supported(self):
        legacy, result = self.enhanced("1111000111001111011111")
        self.assertEqual(legacy, "supported")
        self.assertEqual(result["enhanced_classification"], "supported")
        self.assertEqual(result["gap_count"], 3)
        self.assertEqual(result["secondary_flags"], [])

    def test_repeated_short_gaps_can_be_low_density(self):
        legacy, result = self.enhanced("1111000111001111011111", density=60.0)
        self.assertEqual(legacy, "supported")
        self.assertEqual(result["enhanced_classification"], "low_density")
        self.assertEqual(result["gap_count"], 3)

    def test_repeated_short_gaps_can_be_thin(self):
        legacy, result = self.enhanced("1111000111001111011111", thickness=1.0)
        self.assertEqual(legacy, "supported")
        self.assertEqual(result["enhanced_classification"], "thin")
        self.assertEqual(result["gap_count"], 3)

    def test_low_density_flag(self):
        legacy, result = self.enhanced("1" * 22, density=60.0)
        self.assertEqual(legacy, "supported")
        self.assertEqual(result["enhanced_classification"], "low_density")
        self.assertIn("low_density", result["secondary_flags"])

    def test_thin_flag(self):
        legacy, result = self.enhanced("1" * 22, thickness=1.0)
        self.assertEqual(legacy, "supported")
        self.assertEqual(result["enhanced_classification"], "thin")
        self.assertIn("thin", result["secondary_flags"])

    def test_vectorized_neighborhood_sampling(self):
        volume = np.arange(9 * 9 * 9, dtype=np.float32).reshape(9, 9, 9)
        offsets = DETECTOR.neighborhood_offsets(2)
        xyz, evidence, counts, valid = DETECTOR.sample_neighborhoods(
            volume, np.array([0.2, 0.2, 0.2]), np.array([7.8, 7.8, 7.8]), offsets, 7, 300
        )
        reference_evidence = []
        reference_counts = []
        reference_valid = []
        for center in xyz[:, [2, 1, 0]]:
            points = np.rint(center + offsets).astype(int)
            keep = np.all((points >= 0) & (points < np.asarray(volume.shape)), axis=1)
            values = volume[tuple(points[keep].T)]
            reference_evidence.append(np.percentile(values, 90))
            reference_counts.append(np.count_nonzero(values >= 300))
            reference_valid.append(keep.mean())
        np.testing.assert_allclose(evidence, reference_evidence, atol=1e-4)
        np.testing.assert_array_equal(counts, reference_counts)
        np.testing.assert_allclose(valid, reference_valid)


if __name__ == "__main__":
    unittest.main()
