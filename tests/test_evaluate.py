"""Unit tests for the reproducibility checks (no real data needed)."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from lavaentity.detect import Rules  # noqa: E402
from lavaentity.evaluate import class_iou, scale_rules  # noqa: E402


class TestClassIou(unittest.TestCase):
    def test_identical(self):
        a = np.array([[0, 1, 1], [0, 1, 0]])
        self.assertEqual(class_iou(a, a, 1), 1.0)

    def test_disjoint(self):
        a = np.array([[1, 0], [0, 0]])
        b = np.array([[0, 0], [0, 1]])
        self.assertEqual(class_iou(a, b, 1), 0.0)

    def test_partial(self):
        a = np.array([[1, 1, 0, 0]])
        b = np.array([[1, 0, 1, 0]])
        # intersection 1, union 3
        self.assertAlmostEqual(class_iou(a, b, 1), 1 / 3, places=6)

    def test_absent_class_is_nan(self):
        a = np.zeros((2, 2), int)
        self.assertTrue(np.isnan(class_iou(a, a, 4)))


class TestRuleScaling(unittest.TestCase):
    def setUp(self):
        self.rules = Rules()

    def test_global_scaling_moves_floats(self):
        scaled = scale_rules(self.rules, 1.15)
        self.assertAlmostEqual(scaled.depression.e06_depth_min,
                               self.rules.depression.e06_depth_min * 1.15, places=9)
        self.assertAlmostEqual(scaled.ring.ring_ratio_max,
                               self.rules.ring.ring_ratio_max * 1.15, places=9)

    def test_global_scaling_leaves_integer_counts(self):
        scaled = scale_rules(self.rules, 0.85)
        self.assertEqual(scaled.debris.context_cells, self.rules.debris.context_cells)
        self.assertEqual(scaled.terrace.min_bands, self.rules.terrace.min_bands)

    def test_single_gate(self):
        scaled = scale_rules(self.rules, 0.85, only=("depression", "e06_depth_min"))
        self.assertAlmostEqual(scaled.depression.e06_depth_min,
                               self.rules.depression.e06_depth_min * 0.85, places=9)
        self.assertEqual(scaled.depression.e02_elong_min,
                         self.rules.depression.e02_elong_min)
        self.assertEqual(scaled.scarp.e03_slope_min, self.rules.scarp.e03_slope_min)

    def test_original_rules_untouched(self):
        _ = scale_rules(self.rules, 1.15)
        self.assertEqual(self.rules.depression.e06_depth_min, Rules().depression.e06_depth_min)


if __name__ == "__main__":
    unittest.main()
