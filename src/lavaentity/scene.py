"""Viewer scene export: one compact binary + one JSON descriptor.

Layout of ``points.bin`` (little endian, offsets in ``scene.json``):

====================  ==========  ==================================
 block                 dtype       meaning
====================  ==========  ==================================
 positions             uint16 x3   (xyz - origin) / quant, 2 mm steps
 colors                uint8 x3    0..255
 class                 uint8       0=E00 .. 9=E09, 255 = outside/edge
 entity                uint16      0 = none, else entities.id
====================  ==========  ==================================

Quantising to 2 mm keeps a 60 m site inside uint16 while staying far below the
centimetre-level accuracy of the survey, and shrinks the payload ~4x vs float32.
"""
from __future__ import annotations

import json
import os

import numpy as np

from . import raster as R
from .catalogue import CLASSES
from .export import write_hillshade
from .features import PointSet
from .surface import Surface

QUANT = 0.002


def export(out_dir: str, pts: PointSet, surf: Surface, result, meta: dict | None = None,
           cls: np.ndarray | None = None, max_points: int | None = None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    xyz = pts.xyz
    rr, cc = surf.grid.rc(xyz)
    if cls is not None:
        c_all = cls[rr, cc]
    else:
        c_all = np.where(result.raster[rr, cc] > 0, 1, 0)
    e_all = result.raster[rr, cc].astype(np.int32)

    # only cells that carry a semantic class (drops the -1/-2 edge band, which is
    # data-quality noise rather than geology)
    idx = np.flatnonzero(c_all >= 0)
    if max_points and idx.size > max_points:
        step = int(np.ceil(idx.size / max_points))
        idx = idx[::step]

    x = xyz[idx]
    c = c_all[idx]
    ent = e_all[idx]
    origin = x.min(0).astype(np.float64)
    q = np.round((x - origin) / QUANT)
    span = q.max(0)
    if span.max() > 65535:
        raise ValueError(f"scene too large for 2 mm uint16 quantisation: {span}")
    pos = q.astype("<u2")
    rgb = np.clip(np.asarray(pts.rgb[idx], dtype=np.float64), 0, 1)
    col = (rgb * 255).astype(np.uint8)
    classes = c.astype(np.uint8)
    ent16 = np.clip(ent, 0, 65535).astype("<u2")

    offsets = {}
    parts = []
    cursor = 0
    for name, arr in (("positions", pos), ("colors", col), ("class", classes),
                      ("entity", ent16)):
        if cursor % 4:
            parts.append(b"\x00" * (4 - cursor % 4))
            cursor += 4 - cursor % 4
        offsets[name] = {"offset": cursor, "count": int(arr.shape[0]),
                         "itemsize": int(arr.dtype.itemsize)}
        raw = arr.tobytes()
        parts.append(raw)
        cursor += len(raw)
    with open(os.path.join(out_dir, "points.bin"), "wb") as fh:
        fh.write(b"".join(parts))

    write_hillshade(os.path.join(out_dir, "hillshade.png"), surf)

    counts = {}
    for i in np.unique(c):
        counts[int(i)] = int((classes == i).sum())
    meta = {
        "version": 1,
        "crs": {"type": "local-enu", "unit": "m",
                "note": "metric ENU, origin = scene bounding-box minimum"},
        "n_points": int(len(idx)),
        "n_points_total": int(len(xyz)),
        "quant": QUANT,
        "origin": [round(float(v), 4) for v in origin],
        "bounds": {"min": [round(float(v), 3) for v in x.min(0)],
                   "max": [round(float(v), 3) for v in x.max(0)]},
        "grid": {"xmin": surf.grid.xmin, "ymin": surf.grid.ymin, "cs": surf.cs,
                 "H": surf.grid.H, "W": surf.grid.W},
        "base_area_m2": round(surf.area_valid, 2),
        "offsets": offsets,
        "classes": [
            {"idx": s.idx, "code": s.code, "name_cn": s.name_cn, "name_en": s.name_en,
             "color": s.color, "count": counts.get(s.idx, 0)}
            for s in CLASSES
        ],
        "entities": result.entities,
        "topology": result.topology,
        "stats": result.stats,
        "layers": {"hillshade": "hillshade.png",
                   "extent": [surf.grid.xmin, surf.grid.ymin,
                              surf.grid.xmin + surf.grid.W * surf.cs,
                              surf.grid.ymin + surf.grid.H * surf.cs]},
        **(meta or {}),
    }
    with open(os.path.join(out_dir, "scene.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, separators=(",", ":"))
    _ = R
    return meta
