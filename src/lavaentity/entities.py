"""Entity assembly: stable codes, attribute table, topology, per-class statistics.

A *entity* is a connected object of one semantic class, carrying

* an identity: ``LT-E06-003`` (class + ordinal, stable across runs),
* geometry: area, perimeter, PCA axes, orientation, bbox, centroid,
* morphology: depth / height / relief / slope / roughness,
* data quality: share of valid DSM cells, void adjacency,
* relations: ``adjacent`` / ``contains`` / ``cuts`` to other entities.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import raster as R
from .catalogue import CLASSES, class_of
from .components import comp_table
from .features import PointSet
from .surface import Surface

RELATIONS = {
    "adjacent": "相邻",
    "contains": "包含",
    "cuts": "切割",
}

# canonical attribute order (= GeoJSON property order = SQLite column order)
FIELDS = (
    "id", "code", "cls", "name_cn", "name_en",
    "area_m2", "perimeter_m", "length_m", "width_m", "elongation", "compactness",
    "orientation_deg", "cx", "cy", "cz",
    "minx", "miny", "maxx", "maxy", "bbox_w", "bbox_h",
    "depth_m", "height_m", "relief_m", "slope_deg", "slope_fine_deg", "roughness_m",
    "convexity_1m", "n_points", "px_count", "valid_fraction", "gap_fraction", "quality",
    "volume_m3", "width_depth_ratio", "form",
)

ZH = {
    "id": "编号", "code": "实体编码", "cls": "类别编码", "name_cn": "实体名称",
    "name_en": "英文名称", "area_m2": "投影面积/m2", "perimeter_m": "周长/m",
    "length_m": "长轴/m", "width_m": "短轴/m", "elongation": "延伸率",
    "compactness": "紧凑度", "orientation_deg": "走向/(°)", "cx": "中心X/m",
    "cy": "中心Y/m", "cz": "中心高程/m", "minx": "最小X/m", "miny": "最小Y/m",
    "maxx": "最大X/m", "maxy": "最大Y/m", "bbox_w": "外接框宽/m", "bbox_h": "外接框高/m",
    "depth_m": "最大深度/m", "height_m": "最大隆起高度/m", "relief_m": "平均相对起伏/m",
    "slope_deg": "平均坡度/(°)", "slope_fine_deg": "细尺度平均坡度/(°)",
    "roughness_m": "平均粗糙度/m", "convexity_1m": "平均凸度/1/m",
    "n_points": "点云数/个", "px_count": "像元数/个", "valid_fraction": "有效数据占比",
    "gap_fraction": "空洞邻接比例", "quality": "数据质量等级",
    "volume_m3": "体积/m3", "width_depth_ratio": "宽深比", "form": "剖面形态",
}


@dataclass
class EntityResult:
    entities: list[dict]
    raster: np.ndarray            # (H, W) int32 entity id, 0 = background
    topology: list[dict]
    stats: list[dict]
    index: dict[int, dict]

    @property
    def codes(self) -> dict[int, str]:
        return {e["id"]: e["code"] for e in self.entities}


def _blank_entity(cls_code: str) -> dict:
    return {k: None for k in FIELDS} | {"cls": cls_code}


def build(cls: np.ndarray, surf: Surface, pts: PointSet, min_area_scale: float = 1.0,
          log=None) -> EntityResult:
    """Turn the class raster into numbered entities with attributes and topology."""
    g, cs = surf.grid, surf.cs
    H, W = cls.shape
    fields = {"z": surf.z2, "slope": surf.slope, "slope_f": surf.slope_f,
              "rough": surf.rough, "conv": surf.convexity,
              "dep8": surf.dep[8], "dep4": surf.dep[4],
              "bmp4": surf.bmp[4], "bmp8": surf.bmp[8], "relief": surf.relief}

    raw: list[tuple[int, int, dict]] = []   # (class idx, label, component dict)
    class_labs: dict[int, np.ndarray] = {}
    for spec in CLASSES[1:]:
        mask = cls == spec.idx
        if not mask.any():
            continue
        lab, n = R.label_runs(mask)
        class_labs[spec.idx] = lab
        table = comp_table(g, lab, n, fields, min_area=spec.min_area * min_area_scale)
        for k, d in enumerate(table):
            if k == 0 or d is None:
                continue
            raw.append((spec.idx, k, d))

    raw.sort(key=lambda t: (t[0], -t[2]["area"]))
    counter: dict[str, int] = {}
    entities: list[dict] = []
    ent = np.zeros((H, W), np.int32)

    for idx, (cls_idx, label, d) in enumerate(raw, start=1):
        spec = class_of(cls_idx)
        counter[spec.code] = counter.get(spec.code, 0) + 1
        e = _blank_entity(spec.code)
        e.update(
            id=idx, code=f"LT-{spec.code}-{counter[spec.code]:03d}",
            name_cn=spec.name_cn, name_en=spec.name_en,
            area_m2=round(d["area"], 3), perimeter_m=round(d["perim"], 3),
            length_m=round(d["L"], 3), width_m=round(d["W"], 3),
            elongation=round(d["elong"], 3), compactness=round(d["circ"], 3),
            orientation_deg=round(d["orient"], 2), cx=round(d["cx"], 3), cy=round(d["cy"], 3),
            cz=round(d.get("z_mean", np.nan), 3),
            minx=round(g.xmin + d["cmin"] * cs, 3), miny=round(g.ymin + d["rmin"] * cs, 3),
            maxx=round(g.xmin + (d["cmax"] + 1) * cs, 3),
            maxy=round(g.ymin + (d["rmax"] + 1) * cs, 3),
            depth_m=round(d["dep8_max"], 3), height_m=round(d["bmp8_max"], 3),
            relief_m=round(d["relief_mean"], 3), slope_deg=round(d["slope_mean"], 2),
            slope_fine_deg=round(d["slope_f_mean"], 2),
            roughness_m=round(d["rough_mean"], 4), convexity_1m=round(d["conv_mean"], 4),
            px_count=d["npx"],
        )
        e["bbox_w"] = round(e["maxx"] - e["minx"], 3)
        e["bbox_h"] = round(e["maxy"] - e["miny"], 3)
        # keep raster label for painting, then drop it
        entities.append(e)
        ent[(class_labs[spec.idx] == label)] = idx
        entities[-1]["_label"] = (spec.idx, label)

    # ------------------------------------------------------------- quality
    gap = ~surf.valid
    core = surf.valid & (cls != -2)
    rr, cc = g.rc(pts.xyz)
    pid = ent[rr, cc]
    pc = np.bincount(pid, minlength=len(entities) + 1)
    for e in entities:
        m = ent == e["id"]
        dil = R.dilate_mask(m, 3)
        e["gap_fraction"] = round(float((dil & gap).sum() / max(dil.sum(), 1)), 3)
        e["valid_fraction"] = round(float((core & m).sum() / max(m.sum(), 1)), 3)
        e["n_points"] = int(pc[e["id"]])
        e["quality"] = "A" if e["valid_fraction"] > 0.9 else (
            "B" if e["valid_fraction"] > 0.6 else "C")

    topology = _topology(entities, ent, cs)
    stats = _stats(entities, cls, surf)
    for e in entities:
        e.pop("_label", None)
    order = {k: i for i, k in enumerate(FIELDS)}
    entities = [{k: _num(e.get(k)) for k in sorted(e, key=lambda x: order.get(x, 999))}
                for e in entities]
    index = {e["id"]: e for e in entities}
    if log:
        log(f"{len(entities)} entities, {sum(e['area_m2'] for e in entities):.1f} m2, "
            f"{len(topology)} relations")
    return EntityResult(entities=entities, raster=ent, topology=topology, stats=stats,
                        index=index)


def _num(v):
    """Make numpy scalars JSON-safe and turn non-finite floats into None."""
    if isinstance(v, (np.floating, float)):
        v = float(v)
        return v if np.isfinite(v) else None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    return v


def _topology(entities: list[dict], ent: np.ndarray, cs: float) -> list[dict]:
    ids = [e["id"] for e in entities]
    idx = {e["id"]: e for e in entities}
    seen: set[tuple] = set()
    triples: list[dict] = []

    def add(a: int, rel: str, b: int):
        key = (a, rel, b)
        if key not in seen and a != b:
            seen.add(key)
            triples.append({"src_id": a, "relation": rel, "relation_zh": RELATIONS[rel],
                            "dst_id": b, "src_code": idx[a]["code"], "dst_code": idx[b]["code"]})

    for i in ids:
        m = ent == i
        ring = R.dilate_mask(m, 1) & ~m
        for j in np.unique(ent[ring]):
            j = int(j)
            if j > 0 and j != i and j > i:
                add(i, "adjacent", j)
                add(j, "adjacent", i)

    for i in ids:
        grow = R.dilate_mask(ent == i, 2) & ~(ent == i)
        for j in np.unique(ent[grow]):
            j = int(j)
            if j > 0 and idx[j]["area_m2"] > 3 * idx[i]["area_m2"]:
                add(j, "contains", i)

    for e in entities:
        if e["cls"] != "E02":
            continue
        a = e
        for b in entities:
            if b["id"] == a["id"]:
                continue
            if (b["minx"] - cs) <= a["minx"] and (b["maxx"] + cs) >= a["maxx"] \
                    and (b["miny"] - cs) <= a["miny"] and (b["maxy"] + cs) >= a["maxy"]:
                add(a["id"], "cuts", b["id"])
    return triples


def _stats(entities: list[dict], cls: np.ndarray, surf: Surface) -> list[dict]:
    core_area = float((surf.dom & (cls != -2)).sum()) * surf.cs ** 2
    rows = []
    for spec in CLASSES:
        sub = [e for e in entities if e["cls"] == spec.code]
        area = sum(e["area_m2"] for e in sub)
        rows.append({
            "cls": spec.code, "name_cn": spec.name_cn, "name_en": spec.name_en,
            "color": spec.color, "n_entities": len(sub), "area_m2": round(area, 3),
            "area_share": round(100 * area / max(core_area, 1e-6), 2),
            "area_min_m2": round(min((e["area_m2"] for e in sub), default=0.0), 3),
            "area_max_m2": round(max((e["area_m2"] for e in sub), default=0.0), 3),
            "slope_mean_deg": round(float(np.mean([e["slope_deg"] for e in sub])), 2)
            if sub else None,
            "roughness_mean_m": round(float(np.mean([e["roughness_m"] for e in sub])), 4)
            if sub else None,
            "n_points": int(sum(e["n_points"] for e in sub)),
        })
    return rows
