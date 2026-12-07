"""Unit tests for the numpy-only raster toolkit."""
import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from lavaentity import raster as R  # noqa: E402


class TestGrid(unittest.TestCase):
    def setUp(self):
        self.g = R.Grid(0.0, 0.0, 0.5, 10, 12)

    def test_roundtrip(self):
        xyz = np.array([[0.1, 0.1, 0.0], [5.9, 4.9, 1.0]], dtype=float)
        r, c = self.g.rc(xyz)
        np.testing.assert_array_equal(r, [0, 9])
        np.testing.assert_array_equal(c, [0, 11])

    def test_centre_is_inside_cell(self):
        x, y = self.g.xy(3, 4)
        self.assertAlmostEqual(x, 0 + 4.5 * 0.5)
        self.assertAlmostEqual(y, 3.5 * 0.5)

    def test_make_grid_bounds(self):
        rng = np.random.default_rng(0)
        xyz = rng.uniform(0, 4, (500, 3))
        g = R.make_grid(xyz, 0.2)
        r, c = g.rc(xyz)
        self.assertTrue((r >= 0).all() and (r < g.H).all())
        self.assertTrue((c >= 0).all() and (c < g.W).all())


class TestRasterize(unittest.TestCase):
    def test_mean_and_count(self):
        g = R.Grid(0, 0, 1.0, 4, 4)
        xyz = np.array([[0.5, 0.5, 2.0], [0.5, 0.5, 4.0], [2.5, 2.5, 9.0]])
        mean = R.rasterize(g, xyz, xyz[:, 2], how="mean")
        cnt = R.rasterize(g, xyz, how="count", fill=0.0)
        self.assertAlmostEqual(mean[0, 0], 3.0)
        self.assertAlmostEqual(mean[2, 2], 9.0)
        self.assertEqual(cnt[0, 0], 2)
        self.assertTrue(np.isnan(mean[1, 1]))

    def test_sampling_matches_cells(self):
        g = R.Grid(0, 0, 1.0, 3, 3)
        img = np.arange(9, dtype=float).reshape(3, 3)
        xyz = np.array([[0.5, 0.5, 0], [2.5, 2.5, 0]])
        np.testing.assert_allclose(R.sample_grid(g, xyz, img), [0.0, 8.0])


class TestMorphology(unittest.TestCase):
    def test_closing_removes_narrow_pit(self):
        z = np.zeros((21, 21))
        z[10, 10] = -0.5
        closed = R.closing(z, 2)
        depth = closed - z
        self.assertGreater(depth[10, 10], 0.4)
        self.assertLess(depth[0, 0], 1e-9)

    def test_dilate_erode_are_dual(self):
        m = np.zeros((9, 9), bool)
        m[4, 4] = True
        d = R.dilate_mask(m, 2)
        # 4-connected structuring element: Manhattan ball of radius 2 -> 13 cells
        self.assertEqual(int(d.sum()), 13)
        self.assertEqual(int(R.erode_mask(d, 2).sum()), 1)

    def test_box_blur_preserves_constant(self):
        img = np.full((8, 8), 3.5)
        out = R.box_blur(img, 2)
        np.testing.assert_allclose(out, 3.5)


class TestComponents(unittest.TestCase):
    def test_two_blobs(self):
        m = np.zeros((10, 10), bool)
        m[1:3, 1:3] = True
        m[6:9, 6:9] = True
        lab, n = R.label_runs(m)
        self.assertEqual(n, 2)
        self.assertEqual(int(m.sum()), int((lab > 0).sum()))

    def test_diagonal_connectivity(self):
        m = np.zeros((5, 5), bool)
        m[1, 1] = m[2, 2] = True
        _, n = R.label_runs(m)
        self.assertEqual(n, 1)

    def test_priority_flood_fills_bowl(self):
        z = np.ones((11, 11)) * 5.0
        z[5, 5] = 0.0
        filled = R.priority_flood(z)
        self.assertAlmostEqual(filled[5, 5], 5.0)
        self.assertAlmostEqual(filled[0, 0], 5.0)


class TestSlope(unittest.TestCase):
    def test_flat_is_zero(self):
        z = np.zeros((20, 20))
        slope, _, _, _ = R.slope_aspect(z, 0.1)
        self.assertLess(np.abs(slope).max(), 1e-9)

    def test_tilted_plane(self):
        # z increases 0.1 m per cell -> 45 degrees
        z = np.tile(np.arange(20) * 0.1, (20, 1))
        slope, _, _, _ = R.slope_aspect(z, 0.1)
        self.assertAlmostEqual(float(slope[10, 10]), 45.0, places=4)


if __name__ == "__main__":
    unittest.main()
