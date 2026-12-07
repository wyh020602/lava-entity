"""GIS deliverables: GeoJSON, WKT, SQLite attribute store, ESRI ASCII grid, world files.

The GeoJSON carries one feature per entity (polygon traced on the 0.1 m entity
raster), the SQLite database carries the attribute store *and* the relations, so
the same result can be opened in QGIS, queried in SQL, or served over HTTP.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone

import numpy as np

from . import raster as R
from .catalogue import CLASSES
from .components import polygonize
from .plyio import save_png, write_ply
from .surface import Surface

RELATION_COLUMNS = ("src_code", "relation", "relation_zh", "dst_code")
NUMERIC_INT = {"id", "n_points", "px_count"}


def _meta_block(meta: dict) -> dict:
    return {
        "generator": "lava-entity",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        **meta,
    }


# ------------------------------------------------------------------- GeoJSON


def entity_geometries(result, surf: Surface) -> dict[int, list]:
    """Polygonise every entity (in its own bounding box) into GeoJSON coordinates."""
    ent = result.raster
    out: dict[int, list] = {}
    for e in result.entities:
        r0 = max(0, int((e["miny"] - surf.grid.ymin) / surf.cs) - 1)
        r1 = min(surf.grid.H, int((e["maxy"] - surf.grid.ymin) / surf.cs) + 2)
        c0 = max(0, int((e["minx"] - surf.grid.xmin) / surf.cs) - 1)
        c1 = min(surf.grid.W, int((e["maxx"] - surf.grid.xmin) / surf.cs) + 2)
        sub = ent[r0:r1, c0:c1] == e["id"]
        if not sub.any():
            out[e["id"]] = []
            continue
        g = R.Grid(surf.grid.xmin + c0 * surf.cs, surf.grid.ymin + r0 * surf.cs,
                   surf.cs, sub.shape[0], sub.shape[1])
        polys = polygonize(sub, g)
        out[e["id"]] = [[np.round(ring, 3).tolist() for ring in poly] for poly in polys]
    return out


def write_geojson(path: str, result, surf: Surface, meta: dict | None = None) -> dict[int, list]:
    geoms = entity_geometries(result, surf)
    neighbours: dict[int, list[str]] = {e["id"]: [] for e in result.entities}
    for t in result.topology:
        if t["relation"] == "adjacent":
            neighbours[t["src_id"]].append(t["dst_code"])

    feats = []
    for e in result.entities:
        polys = geoms.get(e["id"], [])
        if not polys:
            continue
        multi = len(polys) > 1
        props = {k: v for k, v in e.items()}
        props["neighbours"] = neighbours.get(e["id"], [])
        feats.append({
            "type": "Feature",
            "id": e["id"],
            "geometry": {"type": "MultiPolygon" if multi else "Polygon",
                         "coordinates": polys if multi else polys[0]},
            "properties": props,
        })
    fc = {
        "type": "FeatureCollection",
        "name": "lava_entities",
        "features": feats,
        "metadata": _meta_block({**(meta or {}), "geometry": "entity footprint, 0.1 m raster trace"}),
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(fc, fh, ensure_ascii=False, indent=1)
    return geoms


def wkt_of(polys) -> str | None:
    if not polys:
        return None

    def ring(r):
        return "(" + ", ".join(f"{x:.3f} {y:.3f}" for x, y in r) + ")"

    if len(polys) == 1:
        return "POLYGON " + "(" + ", ".join(ring(r) for r in polys[0]) + ")"
    return "MULTIPOLYGON (" + ", ".join("(" + ", ".join(ring(r) for r in p) + ")" for p in polys) + ")"


# ------------------------------------------------------------------- tabular


def to_records(result) -> list[dict]:
    return [{k: v for k, v in e.items()} for e in result.entities]


def write_csv(path: str, result) -> None:
    import pandas as pd

    pd.DataFrame(to_records(result)).to_csv(path, index=False, encoding="utf-8-sig")


def write_xlsx(path: str, result, rules: dict | None = None, meta: dict | None = None) -> None:
    import pandas as pd

    from .entities import FIELDS, ZH

    df = pd.DataFrame(to_records(result))
    cols = [c for c in FIELDS if c in df.columns]
    df = df[cols]
    df_zh = df.rename(columns={c: f"{ZH.get(c, c)}" for c in cols})
    stat = pd.DataFrame(result.stats)
    topo = pd.DataFrame(result.topology)
    if not topo.empty:
        topo = topo[["src_code", "relation_zh", "dst_code"]].rename(
            columns={"src_code": "实体A", "relation_zh": "关系类型", "dst_code": "实体B"})
    dictionary = pd.DataFrame(
        [{"field": c, "字段": ZH.get(c, c), "unit": _unit(c)} for c in cols])
    rules_rows = []
    for group, items in (rules or {}).items():
        for k, v in items.items():
            rules_rows.append({"group": group, "parameter": k, "value": v})

    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        df_zh.to_excel(xw, sheet_name="实体属性表", index=False)
        stat.to_excel(xw, sheet_name="分类统计", index=False)
        topo.to_excel(xw, sheet_name="拓扑关系", index=False)
        dictionary.to_excel(xw, sheet_name="字段说明", index=False)
        if rules_rows:
            pd.DataFrame(rules_rows).to_excel(xw, sheet_name="判别阈值", index=False)
        for sheet in xw.book.worksheets:
            for col in sheet.columns:
                width = max(10, min(30, max(len(str(c.value or "")) for c in col) * 1.7))
                sheet.column_dimensions[col[0].column_letter].width = width
    _ = meta


def _unit(field: str) -> str:
    if field.endswith("_m2"):
        return "m2"
    if field.endswith("_m3"):
        return "m3"
    if field.endswith("_m"):
        return "m"
    if field.endswith("_deg"):
        return "deg"
    if field in {"elongation", "compactness", "width_depth_ratio"}:
        return "ratio"
    return ""


# -------------------------------------------------------------------- SQLite


SCHEMA = """
PRAGMA journal_mode=DELETE;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE classes (
  cls TEXT PRIMARY KEY, name_cn TEXT, name_en TEXT, color TEXT,
  evidence TEXT, params TEXT, n_entities INTEGER, area_m2 REAL, area_share REAL
);
CREATE TABLE entities (
  id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, cls TEXT NOT NULL REFERENCES classes(cls),
  name_cn TEXT, name_en TEXT,
  area_m2 REAL, perimeter_m REAL, length_m REAL, width_m REAL,
  elongation REAL, compactness REAL, orientation_deg REAL,
  cx REAL, cy REAL, cz REAL, minx REAL, miny REAL, maxx REAL, maxy REAL,
  bbox_w REAL, bbox_h REAL, depth_m REAL, height_m REAL, relief_m REAL,
  slope_deg REAL, slope_fine_deg REAL, roughness_m REAL, convexity_1m REAL,
  n_points INTEGER, px_count INTEGER, valid_fraction REAL, gap_fraction REAL,
  quality TEXT, volume_m3 REAL, width_depth_ratio REAL, flat_fraction REAL, form TEXT,
  geometry_wkt TEXT
);
CREATE TABLE relations (
  id INTEGER PRIMARY KEY, src_id INTEGER REFERENCES entities(id),
  relation TEXT, relation_zh TEXT, dst_id INTEGER REFERENCES entities(id),
  src_code TEXT, dst_code TEXT
);
CREATE INDEX idx_entities_cls ON entities(cls);
CREATE INDEX idx_entities_area ON entities(area_m2);
CREATE INDEX idx_entities_depth ON entities(depth_m);
CREATE INDEX idx_relations_src ON relations(src_id);
CREATE VIEW class_summary AS
  SELECT c.cls, c.name_cn, COUNT(e.id) AS n_entities,
         ROUND(SUM(e.area_m2), 2) AS area_m2,
         ROUND(AVG(e.slope_deg), 1) AS slope_mean_deg,
         ROUND(AVG(e.depth_m), 3) AS depth_mean_m
  FROM classes c LEFT JOIN entities e ON e.cls = c.cls
  GROUP BY c.cls ORDER BY c.cls;
"""


def write_sqlite(path: str, result, surf: Surface, rules: dict | None = None,
                 meta: dict | None = None) -> None:
    """Write the attribute store atomically.

    The database is built in a temporary file and moved into place, so a viewer
    that is currently serving the previous run never sees a half-written file
    (and Windows never trips over an exclusive lock while deleting).
    """
    geoms = entity_geometries(result, surf)
    tmp = f"{path}.{os.getpid()}.tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    con = sqlite3.connect(tmp)
    con.executescript(SCHEMA)
    cur = con.cursor()

    for k, v in _meta_block({**(meta or {}), "classes": len(CLASSES) - 1,
                             "entities": len(result.entities)}).items():
        cur.execute("INSERT INTO meta VALUES (?,?)", (k, json.dumps(v, ensure_ascii=False)))

    shares = {s["cls"]: s for s in result.stats}
    for spec in CLASSES:
        s = shares.get(spec.code, {})
        cur.execute("INSERT INTO classes VALUES (?,?,?,?,?,?,?,?,?)",
                    (spec.code, spec.name_cn, spec.name_en, spec.color, spec.evidence,
                     spec.params, s.get("n_entities", 0), s.get("area_m2", 0.0),
                     s.get("area_share", 0.0)))

    for e in result.entities:
        wkt = wkt_of(geoms.get(e["id"], []))
        cur.execute(
            "INSERT INTO entities VALUES (" + ",".join("?" * 38) + ")",
            (e["id"], e["code"], e["cls"], e["name_cn"], e["name_en"],
             e["area_m2"], e["perimeter_m"], e["length_m"], e["width_m"],
             e["elongation"], e["compactness"], e["orientation_deg"],
             e["cx"], e["cy"], e["cz"], e["minx"], e["miny"], e["maxx"], e["maxy"],
             e.get("bbox_w"), e.get("bbox_h"), e.get("depth_m"), e.get("height_m"),
             e.get("relief_m"), e.get("slope_deg"), e.get("slope_fine_deg"),
             e.get("roughness_m"), e.get("convexity_1m"), e.get("n_points"),
             e.get("px_count"), e.get("valid_fraction"), e.get("gap_fraction"),
             e.get("quality"), e.get("volume_m3"), e.get("width_depth_ratio"),
             e.get("flat_fraction"), e.get("form"), wkt))

    for t in result.topology:
        cur.execute("INSERT INTO relations (src_id, relation, relation_zh, dst_id, src_code, "
                    "dst_code) VALUES (?,?,?,?,?,?)",
                    (t["src_id"], t["relation"], t["relation_zh"], t["dst_id"],
                     t["src_code"], t["dst_code"]))
    con.commit()
    con.close()
    try:
        os.replace(tmp, path)
    except PermissionError:
        # the file is open in another process (e.g. `lava-entity serve`): keep
        # that run intact and write a side-by-side copy instead of failing.
        alt = path.replace(".sqlite", f"-{os.getpid()}.sqlite")
        os.replace(tmp, alt)
        print(f"warning: {path} is locked, wrote {alt} instead")
    _ = rules


# ------------------------------------------------------------------- rasters


def write_ascii_grid(path: str, arr: np.ndarray, g: R.Grid, nodata: float = -9999.0) -> None:
    """ESRI ASCII grid (north row first), NaN -> nodata."""
    a = np.flipud(np.asarray(arr, dtype=np.float64))
    a = np.where(np.isfinite(a), a, nodata)
    with open(path, "w", encoding="ascii") as fh:
        fh.write(f"ncols {g.W}\nnrows {g.H}\n")
        fh.write(f"xllcorner {g.xmin:.4f}\nyllcorner {g.ymin:.4f}\n")
        fh.write(f"cellsize {g.cs:.4f}\nNODATA_value {int(nodata)}\n")
        np.savetxt(fh, a, fmt="%.4f")


def write_world_file(path: str, g: R.Grid) -> None:
    """ESRI world file for a PNG rendered in grid orientation."""
    ymax = g.ymin + g.H * g.cs
    with open(path, "w", encoding="ascii") as fh:
        fh.write("\n".join([f"{g.cs:.6f}", "0.000000", "0.000000", f"-{g.cs:.6f}",
                            f"{g.xmin + g.cs / 2:.6f}", f"{ymax - g.cs / 2:.6f}"]) + "\n")


def write_hillshade(path: str, surf: Surface, az: float = 315.0, alt: float = 40.0) -> None:
    """Hillshade with a mild gamma so the minimap and QGIS backdrop stay readable."""
    hs = R.hillshade(surf.z2, surf.cs, az, alt)
    hs = np.clip(hs, 0.0, 1.0) ** 0.75
    save_png(np.where(surf.dom, 0.10 + 0.90 * hs, 0.0), path)


def write_class_map(path: str, cls: np.ndarray, surf: Surface) -> None:
    from .palette import hex_to_rgb

    img = np.zeros((*cls.shape, 3))
    for spec in CLASSES:
        rgb = hex_to_rgb(spec.color)
        img[cls == spec.idx] = rgb
    hs = R.hillshade(surf.z2, surf.cs, 315, 40)
    lit = img * 0.80 + hs[..., None] * 0.30
    save_png(np.where(surf.dom[..., None], np.clip(lit, 0, 1), 0.0), path)


def write_semantic_ply(path: str, xyz: np.ndarray, result, cls: np.ndarray, surf: Surface,
                       features: dict | None = None) -> int:
    """Per-point semantic cloud for CloudCompare / QGIS 3D."""
    g = surf.grid
    rr, cc = g.rc(xyz)
    eid = result.raster[rr, cc]
    cid = cls[rr, cc]
    props = [eid.astype(np.float32), cid.astype(np.float32)]
    names = ["entity_id", "class_id"]
    for k, v in (features or {}).items():
        props.append(np.asarray(v, dtype=np.float32))
        names.append(k)
    comments = [
        "lava-entity semantic cloud",
        "class_id: 0=E00 pavement, 1..9=E01..E09, -1 outside footprint, -2 edge band",
        "entity_id: 0=background, else entities.id in entities.csv",
    ]
    return write_ply(path, np.asarray(xyz, dtype=np.float32), props, names, comments)
