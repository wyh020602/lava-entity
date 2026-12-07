# -*- coding: utf-8 -*-
"""Smoke test: build a synthetic lava-plateau site and run the whole pipeline.

The synthetic surface has one of every morphological situation the rules care
about (pit, fissure, scarp, debris fan, bump, ring ridge), so it exercises the
detection code paths without needing the survey data.
"""
import os
import sys

import numpy as np

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "src"))

from lavaentity.plyio import write_ply  # noqa: E402

OUT = os.path.join(REPO, "build", "smoke")
os.makedirs(OUT, exist_ok=True)


def gauss(x, y, cx, cy, sx, sy):
    return np.exp(-(((x - cx) / sx) ** 2 + ((y - cy) / sy) ** 2) / 2)


def make_site(n=180_000, seed=0):
    rng = np.random.default_rng(seed)
    x = rng.uniform(0, 40, n)
    y = rng.uniform(0, 40, n)
    z = 100 + 0.35 * np.sin(x / 7.0) + 0.25 * np.cos(y / 9.0)
    z += 0.10 * rng.standard_normal(n)

    # collapse pit: 2.4 m wide, 0.75 m deep
    pit = np.exp(-(((x - 12) / 1.2) ** 2 + ((y - 20) / 1.25) ** 2))
    z -= 0.75 * pit
    # fissure: narrow, long, 0.35 m deep
    fis = np.exp(-((y - 30) / 0.28) ** 2) * ((x > 8) & (x < 20))
    z -= 0.35 * fis
    # flow front scarp at x = 28
    z += 0.30 / (1 + np.exp(-(x - 28) / 0.35))
    # tumulus
    z += 0.22 * gauss(x, y, 33, 12, 1.1, 1.0)
    # ring ridge
    r = np.hypot(x - 20, y - 8)
    z += 0.28 * gauss(r, np.zeros_like(r), 5.0, 0.0, 0.55, 1.0)
    # debris field next to the pit
    deb = ((x - 15) ** 2 + (y - 20) ** 2) < 9
    z[deb] += 0.12 * rng.standard_normal(deb.sum())

    rgb = np.clip(0.45 + 0.08 * rng.standard_normal((n, 3)), 0, 1)
    return x, y, z, rgb


def main():
    x, y, z, rgb = make_site()
    ply = os.path.join(OUT, "synthetic.ply")
    write_ply(ply, np.column_stack([x, y, z]).astype(np.float32),
              [rgb[:, 0], rgb[:, 1], rgb[:, 2], np.ones(len(x), np.float32)],
              ["red", "green", "blue", "alpha"],
              ["synthetic lava-plateau test surface"])
    print("wrote", ply, f"{os.path.getsize(ply) / 1e6:.1f} MB")

    from lavaentity.config import Config
    from lavaentity.pipeline import run

    cfg = Config()
    cfg.root = REPO
    cfg.site.name = "smoke"
    cfg.site.title = "synthetic test surface"
    cfg.input.path = ply
    cfg.output.dir = os.path.join("build", "smoke", "results")
    cfg.output.write_cloud = True
    metrics = run(cfg)
    assert os.path.isfile(os.path.join(cfg.out_dir, "scene", "scene.json"))
    assert os.path.isfile(os.path.join(cfg.out_dir, "entities.geojson"))
    assert os.path.isfile(os.path.join(cfg.out_dir, "lava_entities.sqlite"))
    print("entities:", metrics["entities"]["n"], metrics["entities"]["by_class"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
