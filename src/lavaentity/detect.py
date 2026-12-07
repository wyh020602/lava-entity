"""Rule-based entity detection (paper table 1, section 3.2.2 step 3).

Every rule is expressed in scale-free shape descriptors (depth-to-width,
height-to-width, elongation, circularity) measured on connected objects, so the
result does not depend on how much the surface was smoothed to build a slope
field. Thresholds live in :class:`Rules` and can be overridden from the TOML
configuration.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields

import numpy as np

from . import raster as R
from .components import comp_table
from .features import PointSet
from .surface import Surface


@dataclass
class DepressionRules:
    """E01 / E02 / E06 - closed negative relief."""

    area_min: float = 0.25
    mask_dep4: float = 0.09
    mask_dep8: float = 0.12
    depth_gate: float = 1.20
    e02_width_max: float = 1.35
    e02_elong_min: float = 2.3
    e02_len_min: float = 1.3
    e02_depth_min: float = 0.07
    e02_steep_min: float = 0.45
    e01_len_min: float = 7.0
    e01_width_min: float = 1.2
    e01_width_max: float = 6.5
    e01_depth_min: float = 0.18
    e01_steep_min: float = 0.18
    e06_width_min: float = 1.2
    e06_width_max: float = 9.0
    e06_depth_min: float = 0.15
    e06_steep_min: float = 0.30
    e06_elong_max: float = 2.8
    e06_circ_min: float = 0.20


@dataclass
class BumpRules:
    """E09 - small isolated positive relief."""

    area_min: float = 0.30
    mask_bmp8: float = 0.05
    mask_convexity: float = 0.05
    e09_area_min: float = 0.8
    e09_area_max: float = 25.0
    e09_len_min: float = 0.9
    e09_len_max: float = 6.0
    e09_width_min: float = 0.7
    e09_elong_max: float = 2.2
    e09_circ_min: float = 0.45
    e09_height_min: float = 0.05


@dataclass
class ScarpRules:
    """E03 - flow-front scarp."""

    slope_min: float = 18.0
    convexity_min: float = 0.10
    area_min: float = 1.5
    e03_len_min: float = 3.0
    e03_drop_min: float = 0.20
    e03_slope_min: float = 20.0


@dataclass
class DebrisRules:
    """E04 - collapse debris fan."""

    rough_anom_min: float = 0.010
    rough_min: float = 0.042
    slope_min: float = 15.0
    slope_max: float = 44.0
    context_cells: int = 25
    area_min: float = 2.0
    e04_anom_mean_min: float = 0.008
    e04_rough_mean_max: float = 0.30


@dataclass
class PatchRules:
    """E05 - irregular mare patch analogue."""

    rough_anom_max: float = -0.006
    rough_max: float = 0.033
    slope_max: float = 10.0
    bright_anom_min: float = 0.004
    area_min: float = 2.5
    area_max: float = 120.0
    e05_rough_mean_max: float = 0.030
    e05_elong_max: float = 3.0


@dataclass
class TerraceRules:
    """E07 - stacked structural bands."""

    pair_distance: float = 6.0
    orient_tol: float = 25.0
    min_bands: int = 3


@dataclass
class RingRules:
    """E08 - ring ridge."""

    mask_bmp15: float = 0.10
    area_min: float = 8.0
    inner_frac: float = 0.45
    outer_frac: float = 0.72
    ring_ratio_max: float = 0.35
    e08_len_min: float = 6.0
    e08_area_min: float = 15.0


@dataclass
class Rules:
    depression: DepressionRules = field(default_factory=DepressionRules)
    bump: BumpRules = field(default_factory=BumpRules)
    scarp: ScarpRules = field(default_factory=ScarpRules)
    debris: DebrisRules = field(default_factory=DebrisRules)
    patch: PatchRules = field(default_factory=PatchRules)
    terrace: TerraceRules = field(default_factory=TerraceRules)
    ring: RingRules = field(default_factory=RingRules)

    @classmethod
    def from_dict(cls, data: dict | None) -> Rules:
        data = data or {}
        kwargs = {}
        for f in fields(cls):
            sub = getattr(cls(), f.name)
            given = data.get(f.name) or {}
            unknown = set(given) - {sf.name for sf in fields(sub)}
            if unknown:
                raise ValueError(f"unknown key(s) in [detect.{f.name}]: {sorted(unknown)}")
            kwargs[f.name] = type(sub)(**{**asdict(sub), **given})
        return cls(**kwargs)

    def to_dict(self) -> dict:
        return {f.name: asdict(getattr(self, f.name)) for f in fields(self)}


@dataclass
class Detection:
    cls: np.ndarray            # class index raster, -1 outside, -2 edge band
    core: np.ndarray           # cells with full geometric evidence
    bright_anom: np.ndarray
    rough_anom: np.ndarray
    objects: dict[str, list[dict]]
    counts: dict[str, int]


def _radiometry(surf: Surface, pts: PointSet, core: np.ndarray):
    """Ortho colour + brightness / roughness anomalies (context for E04 and E05)."""
    g = surf.grid
    rr, cc = g.rc(pts.xyz)
    acc = np.zeros((g.H, g.W, 3))
    nn = np.zeros((g.H, g.W))
    np.add.at(acc, (rr, cc), pts.rgb)
    np.add.at(nn, (rr, cc), 1)
    orth = acc / np.maximum(nn, 1)[..., None]
    bright = np.stack([R.box_blur(np.where(core, orth[..., k], np.nan), 2)
                       for k in range(3)], -1).mean(-1)
    bright_anom = bright - R.box_blur(bright, 15)
    rough_anom = surf.rough - R.box_blur(np.where(core, surf.rough, np.nan), 12)
    return bright_anom, rough_anom


def detect(surf: Surface, pts: PointSet, rules: Rules | None = None, log=None) -> Detection:
    """Run the six rule groups and return the class raster plus the object table."""
    rules = rules or Rules()
    g, dom = surf.grid, surf.dom
    H, W = dom.shape
    z2, slope, slope_f = surf.z2, surf.slope, surf.slope_f
    rough, conv = surf.rough, surf.convexity
    dep4, dep8 = surf.dep[4], surf.dep[8]
    bmp4, bmp8, bmp15 = surf.bmp[4], surf.bmp[8], surf.bmp[15]

    body = R.dilate_mask(surf.valid, 3)
    lab, _ = R.label_runs(body)
    sizes = np.bincount(lab.ravel())
    sizes[0] = 0
    body = lab == int(np.argmax(sizes))
    body = R.erode_mask(R.dilate_mask(body, 8), 8)
    edge = ~R.erode_mask(body, 5) & dom
    core = surf.valid & ~edge

    cls = np.where(dom, 0, -1).astype(np.int16)
    cls[edge] = -2

    bright_anom, rough_anom = _radiometry(surf, pts, core)
    objects: dict[str, list[dict]] = {}

    # ---------------------------------------------------------- 1) depressions
    dr = rules.depression
    dmask = ((dep4 > dr.mask_dep4) | (dep8 > dr.mask_dep8)) & core
    lab, n = R.label_runs(dmask)
    table = comp_table(g, lab, n, {"depth": dep8, "d4": dep4, "slope": slope_f, "z": z2})
    dep_objs = []
    for k, d in enumerate(table):
        if k == 0 or d is None or d["area"] < dr.area_min:
            continue
        m = lab == k
        dpt = max(d["depth_max"], d["d4_max"])
        steep = dpt / max(d["W"] / 2, 0.05)
        d.update(obj="depression", depth=dpt, steep=float(steep))
        if dpt > dr.depth_gate:
            d["cls"] = None
        elif (d["W"] <= dr.e02_width_max and d["elong"] >= dr.e02_elong_min
              and d["L"] >= dr.e02_len_min and dpt >= dr.e02_depth_min
              and steep >= dr.e02_steep_min):
            d["cls"] = "E02"
        elif (d["L"] >= dr.e01_len_min and dr.e01_width_min < d["W"] < dr.e01_width_max
              and dpt >= dr.e01_depth_min and steep >= dr.e01_steep_min):
            d["cls"] = "E01"
        elif (dr.e06_width_min <= d["W"] <= dr.e06_width_max and dpt >= dr.e06_depth_min
              and steep >= dr.e06_steep_min and d["elong"] <= dr.e06_elong_max
              and d["circ"] >= dr.e06_circ_min):
            d["cls"] = "E06"
        else:
            d["cls"] = None
        dep_objs.append(d)
        if d["cls"]:
            cls[m & (cls >= 0)] = _CI[d["cls"]]
    objects["depression"] = dep_objs

    # --------------------------------------------------------------- 2) bumps
    br = rules.bump
    bmask = (bmp8 > br.mask_bmp8) & (conv > br.mask_convexity) & core & (cls == 0)
    lab2, n2 = R.label_runs(bmask)
    t2 = comp_table(g, lab2, n2, {"b4": bmp4, "b8": bmp8, "b15": bmp15, "conv": conv, "z": z2})
    pos_objs = []
    for k, d in enumerate(t2):
        if k == 0 or d is None or d["area"] < br.area_min:
            continue
        h = d["b8_max"]
        d.update(obj="bump", height=h, steep=float(h / max(d["W"] / 2, 0.05)))
        ok = (br.e09_area_min <= d["area"] <= br.e09_area_max
              and br.e09_len_min <= d["L"] <= br.e09_len_max
              and d["W"] >= br.e09_width_min and d["elong"] <= br.e09_elong_max
              and d["circ"] >= br.e09_circ_min and h >= br.e09_height_min)
        d["cls"] = "E09" if ok else None
        pos_objs.append(d)
        if d["cls"]:
            cls[lab2 == k] = _CI["E09"]
    objects["bump"] = pos_objs

    # ------------------------------------------------- 3) planar / scarp E03
    sr = rules.scarp
    free = cls == 0
    sc = (slope_f > sr.slope_min) & (conv > sr.convexity_min) & free & core
    lab4, n4 = R.label_runs(sc)
    t4 = comp_table(g, lab4, n4, {"slope": slope_f, "z": z2, "relief": surf.relief, "conv": conv})
    scarp = [d for d in t4 if d is not None and d["area"] >= sr.area_min]
    for d in scarp:
        d["obj"] = "scarp"
        d["drop"] = d["z_max"] - d["z_min"]
        d["cls"] = ("E03" if (d["L"] >= sr.e03_len_min and d["drop"] >= sr.e03_drop_min
                              and d["slope_mean"] > sr.e03_slope_min) else None)
        if d["cls"]:
            cls[lab4 == d["label"]] = _CI["E03"]
    objects["scarp"] = scarp

    # ----------------------------------------------------------- 4) debris
    rr_ = rules.debris
    context = R.dilate_mask(np.isin(cls, [1, 2, 3, 6]), rr_.context_cells) & core
    rb = ((rough_anom > rr_.rough_anom_min) & (rough > rr_.rough_min)
          & (slope >= rr_.slope_min) & (slope <= rr_.slope_max) & context & core)
    lab3, n3 = R.label_runs(rb)
    t3 = comp_table(g, lab3, n3, {"rough": rough, "slope": slope, "anom": rough_anom,
                                  "conv": conv})
    rub = [d for d in t3 if d is not None and d["area"] >= rr_.area_min]
    for d in rub:
        d["obj"] = "debris"
        d["cls"] = ("E04" if (d["anom_mean"] > rr_.e04_anom_mean_min
                              and rr_.slope_min <= d["slope_mean"] <= rr_.slope_max
                              and d["rough_mean"] < rr_.e04_rough_mean_max) else None)
        if d["cls"]:
            cls[lab3 == d["label"]] = _CI["E04"]
    objects["debris"] = rub

    # -------------------------------------------------------------- 5) IMP
    pr = rules.patch
    im = ((rough_anom < pr.rough_anom_max) & (rough < pr.rough_max)
          & (slope < pr.slope_max) & (bright_anom > pr.bright_anom_min) & free & core)
    lab5, n5 = R.label_runs(im)
    t5 = comp_table(g, lab5, n5, {"rough": rough, "slope": slope})
    imp = [d for d in t5 if d is not None and pr.area_min <= d["area"] <= pr.area_max]
    for d in imp:
        d["obj"] = "patch"
        d["cls"] = "E05" if (d["rough_mean"] < pr.e05_rough_mean_max
                             and d["elong"] <= pr.e05_elong_max) else None
        if d["cls"]:
            cls[lab5 == d["label"]] = _CI["E05"]
    objects["patch"] = imp

    # ---------------------------------------- 6) terraces E07 (from scarps)
    tr = rules.terrace
    cand = [d for d in scarp if d.get("cls") == "E03"]
    parent = list(range(len(cand)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i in range(len(cand)):
        for j in range(i + 1, len(cand)):
            a, b = cand[i], cand[j]
            dist = np.hypot(a["cx"] - b["cx"], a["cy"] - b["cy"])
            do = abs(a["orient"] - b["orient"]) % 180
            do = min(do, 180 - do)
            if dist < tr.pair_distance and do < tr.orient_tol:
                ra, rb2 = find(i), find(j)
                if ra != rb2:
                    parent[rb2] = ra
    groups: dict[int, list[int]] = {}
    for i in range(len(cand)):
        groups.setdefault(find(i), []).append(i)
    terraces = 0
    for mem in groups.values():
        if len(mem) >= tr.min_bands:
            for i in mem:
                cand[i]["cls"] = "E07"
                cls[lab4 == cand[i]["label"]] = _CI["E07"]
            terraces += 1

    # ------------------------------------------------------------- 7) ring
    gr = rules.ring
    bm15 = (bmp15 > gr.mask_bmp15) & core & (cls == 0)
    lab6, n6 = R.label_runs(bm15)
    t6 = comp_table(g, lab6, n6, {"b15": bmp15, "b8": bmp8, "z": z2})
    ring = []
    for k, d in enumerate(t6):
        if k == 0 or d is None or d["area"] < gr.area_min:
            continue
        ys, xs = np.nonzero(lab6 == k)
        rad = np.hypot(xs - xs.mean(), ys - ys.mean())
        rmax = float(rad.max()) if rad.size else 0.0
        hh = bmp8[ys, xs]
        inner_sel = rad < gr.inner_frac * rmax
        outer_sel = rad > gr.outer_frac * rmax
        if not inner_sel.any() or not outer_sel.any():
            continue
        inner = np.nanmean(hh[inner_sel])
        outer = np.nanmean(hh[outer_sel])
        d["ring_ratio"] = float(inner / max(outer, 1e-6))
        d["obj"] = "ring"
        d["cls"] = ("E08" if (d["ring_ratio"] < gr.ring_ratio_max and d["L"] >= gr.e08_len_min
                              and d["area"] >= gr.e08_area_min) else None)
        ring.append(d)
        if d["cls"]:
            cls[lab6 == k] = _CI["E08"]
    objects["ring"] = ring

    counts = {code: sum(1 for objs in objects.values() for d in objs if d.get("cls") == code)
              for code in ("E01", "E02", "E03", "E04", "E05", "E06", "E07", "E08", "E09")}
    if log:
        log("detected " + ", ".join(f"{k}:{v}" for k, v in counts.items() if v) +
            f"; terraces={terraces}")
    return Detection(cls=cls, core=core, bright_anom=bright_anom, rough_anom=rough_anom,
                     objects=objects, counts=counts)


_CI = {code: i for i, code in enumerate(
    ["E00", "E01", "E02", "E03", "E04", "E05", "E06", "E07", "E08", "E09"])}
