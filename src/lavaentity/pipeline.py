"""End-to-end pipeline: point cloud -> semantic entities -> GIS deliverables."""
from __future__ import annotations

import json
import os
import time

import numpy as np

from . import entities as E
from . import export as X
from . import features as F
from . import params as PM
from . import surface as S
from .config import Config
from .plyio import load_cloud


class Timer:
    def __init__(self):
        self.t0 = time.time()
        self.marks: list[tuple[str, float]] = []

    def __call__(self, msg: str) -> None:
        elapsed = time.time() - self.t0
        self.marks.append((msg, elapsed))
        print(f"[{elapsed:7.1f}s] {msg}", flush=True)

    def stage(self, name: str, since: float | None = None):
        return _Stage(self, name, since)


class _Stage:
    def __init__(self, timer: Timer, name: str, since: float | None):
        self.timer, self.name, self.since = timer, name, since or time.time()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if exc[0] is None:
            self.timer(f"{self.name} done in {time.time() - self.since:.1f}s")
        return False


def run(cfg: Config, verbose: bool = True) -> dict:
    """Execute every stage and write the deliverables. Returns the run metrics."""
    t = Timer()
    out = cfg.out_dir
    os.makedirs(out, exist_ok=True)
    work = os.path.join(out, "work")
    os.makedirs(work, exist_ok=True)
    t(f"site {cfg.site.name}: {cfg.site.title}")

    # -------------------------------------------------------------- 1. input
    t0 = time.time()
    cloud = load_cloud(cfg.input_path)
    t(f"loaded {len(cloud)} {cloud.kind} points from {os.path.basename(cfg.input_path)}")
    if cfg.input.kind != "auto":
        cloud.kind = cfg.input.kind

    # ---------------------------------------------------- 2. clean + scalars
    pts, stats_points = F.build(cloud, radius=cfg.features.radius,
                                min_neighbours=cfg.features.min_neighbours, log=t)
    pts.save(os.path.join(work, "points.npz"))
    t(f"point stage {time.time() - t0:.1f}s")

    # ----------------------------------------------------------- 3. surface
    surf = S.build(pts.xyz, cs=cfg.surface.cell_size, grow=cfg.surface.grow_cells, log=t)
    surf.to_npz(os.path.join(work, "surface.npz"))

    # ------------------------------------------------------------ 4. detect
    from .detect import detect as run_detect

    detection = run_detect(surf, pts, cfg.detect, log=t)

    # ---------------------------------------------------------- 5. entities
    result = E.build(detection.cls, surf, pts, log=t)
    PM.enrich(result.entities, result.raster, surf)
    np.save(os.path.join(work, "entities.npy"), result.raster)
    np.save(os.path.join(work, "classes.npy"), detection.cls)
    with open(os.path.join(work, "entities.json"), "w", encoding="utf-8") as fh:
        json.dump({"entities": result.entities, "topology": result.topology,
                   "stats": result.stats}, fh, ensure_ascii=False, indent=1)

    # ----------------------------------------------------------- 6. export
    formats = set(cfg.output.formats)
    os.makedirs(os.path.join(out, "scene"), exist_ok=True)
    meta = {
        "site": cfg.site.name, "title": cfg.site.title,
        "source": os.path.basename(cfg.input_path),
        "surface": {"cell_size": cfg.surface.cell_size,
                    "domain_m2": round(surf.area_domain, 2),
                    "valid_m2": round(surf.area_valid, 2)},
    }
    written: list[str] = []
    if "geojson" in formats:
        X.write_geojson(os.path.join(out, "entities.geojson"), result, surf, meta)
        written.append("entities.geojson")
    if "sqlite" in formats:
        X.write_sqlite(os.path.join(out, "lava_entities.sqlite"), result, surf,
                       cfg.detect.to_dict(), meta)
        written.append("lava_entities.sqlite")
    if "csv" in formats:
        X.write_csv(os.path.join(out, "entities.csv"), result)
        written.append("entities.csv")
    if "xlsx" in formats:
        X.write_xlsx(os.path.join(out, "attribute_table.xlsx"), result,
                     cfg.detect.to_dict(), meta)
        written.append("attribute_table.xlsx")
    if "asc" in formats:
        X.write_ascii_grid(os.path.join(out, "dsm.asc"), surf.z2, surf.grid)
        X.write_ascii_grid(os.path.join(out, "slope.asc"), surf.slope, surf.grid)
        written += ["dsm.asc", "slope.asc"]
    if "hillshade" in formats:
        X.write_hillshade(os.path.join(out, "hillshade.png"), surf)
        X.write_world_file(os.path.join(out, "hillshade.pgw"), surf.grid)
        X.write_class_map(os.path.join(out, "classes.png"), detection.cls, surf)
        written += ["hillshade.png", "hillshade.pgw", "classes.png"]
    if cfg.output.write_cloud:
        X.write_semantic_ply(os.path.join(out, "points_classified.ply"), pts.xyz,
                             result, detection.cls, surf,
                             {"slope_deg": pts.slope, "roughness": pts.rough})
        written.append("points_classified.ply")
    if "scene" in formats:
        from . import scene as SC

        SC.export(os.path.join(out, "scene"), pts, surf, result, meta,
                  cls=detection.cls, max_points=cfg.output.max_view_points or None)
        written += ["scene/points.bin", "scene/scene.json"]

    # ------------------------------------------------------------ 7. metrics
    # configuration snapshot for reproducible runs; the input path is reduced to
    # its file name so the output never leaks a machine-local directory layout
    config_snapshot = cfg.dump()
    config_snapshot["input"]["path"] = os.path.basename(cfg.input_path)
    metrics = {
        "site": cfg.site.name,
        "input": {"path": os.path.basename(cfg.input_path), "kind": cloud.kind,
                  "n_points_raw": len(cloud)},
        "points": stats_points,
        "surface": {"cell_size": cfg.surface.cell_size,
                    "domain_m2": round(surf.area_domain, 2),
                    "valid_m2": round(surf.area_valid, 2),
                    "grid": [surf.grid.H, surf.grid.W]},
        "entities": {"n": len(result.entities),
                     "covered_m2": round(sum(e["area_m2"] for e in result.entities), 2),
                     "covered_share": round(
                         100 * sum(e["area_m2"] for e in result.entities)
                         / max(surf.area_valid, 1e-6), 2),
                     "n_relations": len(result.topology),
                     "by_class": {s["cls"]: s["n_entities"] for s in result.stats}},
        "detect": cfg.detect.to_dict(),
        "config": config_snapshot,
        "outputs": written + ["entities.csv", "metrics.json"],
        "runtime_s": round(time.time() - t.t0, 1),
        "versions": _versions(),
    }
    with open(os.path.join(out, "metrics.json"), "w", encoding="utf-8") as fh:
        json.dump(metrics, fh, ensure_ascii=False, indent=1)
    t(f"wrote {len(written)} artefacts to {out}")
    t(f"total {metrics['runtime_s']}s")
    return metrics


def _versions() -> dict:
    import platform

    import numpy
    import PIL

    return {"python": platform.python_version(), "numpy": numpy.__version__,
            "pillow": PIL.__version__}
