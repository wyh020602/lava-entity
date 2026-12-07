"""Unit tests for polygonising, entity assembly, catalogue and deliverables."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from lavaentity import export as X  # noqa: E402
from lavaentity import raster as R  # noqa: E402
from lavaentity.catalogue import BY_CODE, CLASSES  # noqa: E402
from lavaentity.components import comp_table, polygonize  # noqa: E402
from lavaentity.entities import build as build_entities  # noqa: E402
from lavaentity.surface import Surface  # noqa: E402


def tiny_surface(H=24, W=24, cs=0.1):
    """A flat 2.4 x 2.4 m surface with every field zero, for entity assembly."""
    g = R.Grid(0.0, 0.0, cs, H, W)
    zeros = np.zeros((H, W))
    dom = np.ones((H, W), bool)
    valid = np.ones((H, W), bool)
    scales = (1, 2, 4, 8, 15, 25)
    return Surface(grid=g, cs=cs, cnt=np.ones((H, W)), valid=valid, dom=dom,
                   z1=zeros, z2=zeros, z4=zeros, z8=zeros, slope=zeros, aspect=zeros,
                   slope_f=zeros, convexity=zeros, rough=zeros, relief=zeros,
                   pit_depth=zeros, bump_height=zeros, open_p=zeros, open_n=zeros,
                   dep={k: zeros for k in scales}, bmp={k: zeros for k in scales})


class FakePoints:
    def __init__(self, xyz, rgb=None):
        self.xyz = xyz
        self.rgb = np.zeros_like(xyz) + 0.5 if rgb is None else rgb


class TestPolygonize(unittest.TestCase):
    def test_single_pixel_square(self):
        g = R.Grid(0.0, 0.0, 1.0, 5, 5)
        mask = np.zeros((5, 5), bool)
        mask[1:3, 1:3] = True
        polys = polygonize(mask, g, eps=0.0)
        self.assertEqual(len(polys), 1)
        ring = polys[0][0]
        self.assertEqual(len(ring[0]), 2)
        # closed ring, 2 x 2 cells at 1 m = 4 m2
        self.assertTrue(np.allclose(ring[0], ring[-1]))
        x, y = ring[:, 0], ring[:, 1]
        self.assertAlmostEqual(0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))),
                               4.0, places=6)

    def test_two_components(self):
        g = R.Grid(0.0, 0.0, 0.5, 20, 20)
        mask = np.zeros((20, 20), bool)
        mask[2:4, 2:4] = True
        mask[12:15, 12:15] = True
        self.assertEqual(len(polygonize(mask, g)), 2)

    def test_empty(self):
        g = R.Grid(0.0, 0.0, 1.0, 4, 4)
        self.assertEqual(polygonize(np.zeros((4, 4), bool), g), [])


class TestCompTable(unittest.TestCase):
    def test_area_and_axes(self):
        g = R.Grid(0.0, 0.0, 0.1, 40, 40)
        lab = np.zeros((40, 40), np.int32)
        lab[5:9, 10:30] = 1          # 0.4 m x 2.0 m bar
        table = comp_table(g, lab, 1)
        d = table[1]
        self.assertAlmostEqual(d["area"], 0.8, places=6)
        self.assertGreater(d["L"], d["W"])
        self.assertAlmostEqual(d["L"], 2.31, delta=0.05)
        self.assertLess(d["orient"] % 180, 1.0)


class TestCatalogue(unittest.TestCase):
    def test_codes_and_colours(self):
        self.assertEqual(len({c.code for c in CLASSES}), len(CLASSES))
        for c in CLASSES:
            self.assertRegex(c.color, r"^#[0-9a-f]{6}$")
            self.assertGreaterEqual(c.min_area, 0.0)

    def test_class_lookup(self):
        self.assertEqual(BY_CODE["E06"].name_cn, "塌陷坑")


class TestEntities(unittest.TestCase):
    def setUp(self):
        self.surf = tiny_surface()
        self.cls = np.zeros((24, 24), np.int16)
        self.cls[3:15, 3:15] = 6            # E06 1.2 x 1.2 m -> 1.44 m2
        self.cls[17:20, 17:21] = 2          # E02 0.3 x 0.4 m -> 0.12 m2 (min 0.35 -> dropped)
        g = self.surf.grid
        rr, cc = np.mgrid[0:24, 0:24]
        xyz = np.column_stack([g.xmin + (cc.ravel() + 0.5) * g.cs,
                               g.ymin + (rr.ravel() + 0.5) * g.cs,
                               np.zeros(24 * 24)])
        self.pts = FakePoints(xyz)

    def test_codes_are_stable_and_ordered(self):
        res = build_entities(self.cls, self.surf, self.pts, log=None)
        self.assertEqual([e["cls"] for e in res.entities], ["E06"])
        self.assertEqual(res.entities[0]["code"], "LT-E06-001")
        self.assertAlmostEqual(res.entities[0]["area_m2"], 1.44, places=6)
        self.assertEqual(res.entities[0]["n_points"], 144)

    def test_min_area_filter(self):
        res = build_entities(self.cls, self.surf, self.pts)
        self.assertTrue(all(e["cls"] != "E02" for e in res.entities))

    def test_stats_sum_to_entities(self):
        res = build_entities(self.cls, self.surf, self.pts)
        total = sum(s["area_m2"] for s in res.stats)
        self.assertAlmostEqual(total, sum(e["area_m2"] for e in res.entities), places=2)


class TestDeliverables(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.surf = tiny_surface()
        cls = np.zeros((24, 24), np.int16)
        cls[3:15, 3:15] = 6
        g = self.surf.grid
        rr, cc = np.mgrid[0:24, 0:24]
        xyz = np.column_stack([g.xmin + (cc.ravel() + 0.5) * g.cs,
                               g.ymin + (rr.ravel() + 0.5) * g.cs, np.zeros(576)])
        self.result = build_entities(cls, self.surf, FakePoints(xyz))

    def test_geojson_is_valid(self):
        path = os.path.join(self.tmp, "e.geojson")
        X.write_geojson(path, self.result, self.surf, {"site": "t"})
        with open(path, encoding="utf-8") as fh:
            fc = json.load(fh)
        self.assertEqual(fc["type"], "FeatureCollection")
        self.assertEqual(len(fc["features"]), 1)
        geom = fc["features"][0]["geometry"]
        self.assertIn(geom["type"], {"Polygon", "MultiPolygon"})
        self.assertIn("properties", fc["features"][0])

    def test_sqlite_roundtrip(self):
        path = os.path.join(self.tmp, "e.sqlite")
        X.write_sqlite(path, self.result, self.surf, None, {"site": "t"})
        con = sqlite3.connect(path)
        n = con.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
        code = con.execute("SELECT code FROM entities").fetchone()[0]
        view = con.execute("SELECT n_entities FROM class_summary WHERE cls='E06'").fetchone()[0]
        con.close()
        self.assertEqual(n, 1)
        self.assertEqual(code, "LT-E06-001")
        self.assertEqual(view, 1)

    def test_ascii_grid_header(self):
        path = os.path.join(self.tmp, "dsm.asc")
        X.write_ascii_grid(path, self.surf.z2, self.surf.grid)
        with open(path, encoding="ascii") as fh:
            head = [next(fh) for _ in range(6)]
        self.assertTrue(head[0].startswith("ncols 24"))
        self.assertTrue(head[1].startswith("nrows 24"))
        self.assertIn("cellsize 0.1000", head[4])

    def test_wkt(self):
        polys = [[np.array([[0, 0], [1, 0], [1, 1], [0, 0]], float)]]
        self.assertTrue(X.wkt_of(polys).startswith("POLYGON (("))
        self.assertIsNone(X.wkt_of([]))


class TestPointScaling(unittest.TestCase):
    def test_quantisation_range(self):
        from lavaentity.scene import QUANT
        self.assertGreater(QUANT, 0)
        self.assertLess(QUANT, 0.01)


if __name__ == "__main__":
    unittest.main()
