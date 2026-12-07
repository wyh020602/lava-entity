"""Digital surface model and the geomorphometric layers that feed detection.

All morphological operators work on an edge-extended surface (nearest-neighbour
extrapolation outside the data footprint) so that closing / opening / flooding do
not create artefacts along the coverage boundary; the results are masked back to
the domain afterwards.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from . import raster as R

SCALES = (1, 2, 4, 8, 15, 25)


@dataclass
class Surface:
    """Regular 0.1 m grid derived from a clean point set."""

    grid: R.Grid
    cs: float
    cnt: np.ndarray
    valid: np.ndarray
    dom: np.ndarray
    z1: np.ndarray
    z2: np.ndarray
    z4: np.ndarray
    z8: np.ndarray
    slope: np.ndarray
    aspect: np.ndarray
    slope_f: np.ndarray
    convexity: np.ndarray
    rough: np.ndarray
    relief: np.ndarray
    pit_depth: np.ndarray
    bump_height: np.ndarray
    open_p: np.ndarray
    open_n: np.ndarray
    dep: dict[int, np.ndarray] = field(default_factory=dict)
    bmp: dict[int, np.ndarray] = field(default_factory=dict)

    # ------------------------------------------------------------------ helpers
    @property
    def shape(self) -> tuple[int, int]:
        return self.grid.shape

    @property
    def area_domain(self) -> float:
        return float(self.dom.sum()) * self.cs * self.cs

    @property
    def area_valid(self) -> float:
        return float(self.valid.sum()) * self.cs * self.cs

    def dep_(self, scale: int) -> np.ndarray:
        return self.dep[scale]

    def bmp_(self, scale: int) -> np.ndarray:
        return self.bmp[scale]

    def to_npz(self, path: str) -> None:
        payload: dict[str, np.ndarray] = {
            "xmin": np.array(self.grid.xmin),
            "ymin": np.array(self.grid.ymin),
            "cs": np.array(self.cs),
            "H": np.array(self.grid.H),
            "W": np.array(self.grid.W),
        }
        for name in ("cnt", "valid", "dom", "z1", "z2", "z4", "z8", "slope", "aspect",
                     "slope_f", "convexity", "rough", "relief", "pit_depth", "bump_height",
                     "open_p", "open_n"):
            payload[name] = getattr(self, name)
        for k, v in self.dep.items():
            payload[f"dep{k}"] = v
        for k, v in self.bmp.items():
            payload[f"bmp{k}"] = v
        np.savez_compressed(path, **payload)

    @classmethod
    def from_npz(cls, path: str) -> Surface:
        a = np.load(path)
        grid = R.Grid(a["xmin"], a["ymin"], a["cs"], a["H"], a["W"])
        kw = {k: a[k] for k in ("cnt", "valid", "dom", "z1", "z2", "z4", "z8", "slope",
                                "aspect", "slope_f", "convexity", "rough", "relief",
                                "pit_depth", "bump_height", "open_p", "open_n")}
        kw["dep"] = {k: a[f"dep{k}"] for k in SCALES if f"dep{k}" in a}
        kw["bmp"] = {k: a[f"bmp{k}"] for k in SCALES if f"bmp{k}" in a}
        return cls(grid=grid, cs=float(a["cs"]), **kw)


def build(xyz: np.ndarray, cs: float = 0.10, grow: int = 2, log=None) -> Surface:
    """Rasterise a point set into a DSM plus 20+ geomorphometric layers."""
    xyz = np.asarray(xyz, dtype=np.float64)
    g = R.make_grid(xyz, cs)
    cnt = R.rasterize(g, xyz, how="count", fill=0.0)
    zmean = R.rasterize(g, xyz, xyz[:, 2], how="mean")
    valid = cnt >= 1
    dom = R.dilate_mask(valid, grow) if grow else valid.copy()

    z = R.fill_holes_nan(np.where(valid, zmean, np.nan), 300)
    z[~dom] = np.nan
    zext = R.fill_holes_nan(np.where(dom, z, np.nan), 400)

    z1, z2, z4, z8 = (R.box_blur(zext, r) for r in (1, 2, 4, 8))
    slope, aspect, _, _ = R.slope_aspect(z2, cs)
    slope_f, _, _, _ = R.slope_aspect(z1, cs)

    lap = (np.roll(z2, 1, 0) + np.roll(z2, -1, 0)
           + np.roll(z2, 1, 1) + np.roll(z2, -1, 1) - 4 * z2) / cs ** 2
    convexity = -lap
    resid = zext - R.box_blur(zext, 5)
    rough = R.box_blur(resid * resid, 5) ** 0.5
    relief = z2 - z8
    open_p = R.openness(z2, cs, r=8, positive=True)
    open_n = R.openness(z2, cs, r=8, positive=False)

    filled = R.priority_flood(z2)
    pit_depth = np.maximum(filled - z2, 0.0)
    filled_i = R.priority_flood(-z2)
    bump_height = np.maximum(filled_i + z2, 0.0)

    dep, bmp = {}, {}
    for r in (1, 2, 4, 8, 15, 25):
        dep[r] = np.maximum(R.closing(z2, r) - z2, 0.0)
        bmp[r] = np.maximum(z2 - R.opening(z2, r), 0.0)

    if log:
        log(f"DSM {g.H}x{g.W} @ {cs} m, domain {dom.sum() * cs * cs:.0f} m2")

    surf = Surface(grid=g, cs=cs, cnt=cnt, valid=valid, dom=dom,
                   z1=z1, z2=z2, z4=z4, z8=z8, slope=slope, aspect=aspect,
                   slope_f=slope_f, convexity=convexity, rough=rough, relief=relief,
                   pit_depth=pit_depth, bump_height=bump_height,
                   open_p=open_p, open_n=open_n, dep=dep, bmp=bmp)
    for v in list(surf.__dict__.values()):
        if isinstance(v, np.ndarray) and v.dtype == np.float64 and v.shape == dom.shape:
            v[~dom] = np.nan
    for d in (surf.dep, surf.bmp):
        for v in d.values():
            v[~dom] = np.nan
    return surf
