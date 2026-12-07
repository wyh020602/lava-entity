# lava-entity

**Point cloud → queryable geo-entities.** A reusable geospatial pipeline that turns UAV / LiDAR
point clouds into semantic objects with codes, attributes and topology — and ships them as
GeoJSON, a SQLite attribute store, ESRI grids and an interactive WebGL viewer.

> Case study: a 63 × 62 m lava plateau (a terrestrial analogue of lunar volcanic terrain),
> 1.49 M Gaussian-splat points, 9 geomorphological entity classes, 48 semantic entities.

## Quick start

```bash
python -m pip install -e .                 # numpy / pandas / openpyxl / pillow
lava-entity run -c configs/site01.toml     # point the config at your own .ply
lava-entity serve -r results/site01        # viewer + REST API on :8765
lava-entity evaluate -r results/site01     # threshold sensitivity + DSM consistency
```

Already-computed demo results ship with the repo:

```bash
lava-entity serve -r demo/site01
```

Synthetic end-to-end smoke test (no survey data needed, ~20 s):

```bash
python tools/smoke.py
python -m unittest discover -s tests
```

## What it produces

| File | Format | Consumer |
|---|---|---|
| `entities.geojson` | GeoJSON polygons + attributes | QGIS / ArcGIS / PostGIS |
| `lava_entities.sqlite` | SQLite (`entities`, `relations`, `class_summary`) | SQL, REST API backend |
| `entities.csv`, `attribute_table.xlsx` | CSV / 5-sheet workbook | Excel, reporting |
| `dsm.asc`, `slope.asc` | ESRI ASCII grid | QGIS raster analysis |
| `hillshade.png` + `.pgw` | PNG + world file | GIS basemap |
| `points_classified.ply` | binary PLY + scalar fields | CloudCompare |
| `scene/` | `scene.json` + `points.bin` | the WebGL viewer |
| `metrics.json` | run metrics + config snapshot | reproducibility |

## Pipeline

```
PLY ─▶ clean (opacity / shell / spray / largest component) ─▶ local PCA scalar fields
    ─▶ 0.1 m DSM + 20 geomorphometric layers (closing/opening, Priority-Flood, openness)
    ─▶ rule-based detection of 9 entity classes (thresholds in TOML)
    ─▶ coding LT-EXX-NNN + attributes + topology
    ─▶ GeoJSON / SQLite / ASC / PLY / viewer scene
```

## Engineering notes

- **No GDAL, SciPy or Open3D**: grayscale morphology, connected components (row runs +
  union-find), Priority-Flood, openness and polygon tracing are implemented in numpy.
- **Memory-mapped PLY reader** handles ASCII / binary / both endians, 3DGS and plain clouds.
- **bbox-local component statistics** keep per-object metrics proportional to object size.
- **Viewer**: `uint16` 2 mm quantised positions (9.0 MB for 752 k points), GPU entity picking
  via a 1×1 offscreen render target, SQL console backed by the same SQLite store.
- **Reproducible**: thresholds live in `configs/*.toml`, every run writes `metrics.json` with a
  full config snapshot; 35 unit tests need no real data.
- **Evaluated**: `lava-entity evaluate` reports point-to-DSM consistency and the sensitivity of
  every key threshold (+-15%, one gate at a time, plus an all-threshold stress test).

## Docs

- [Architecture](docs/architecture.md)
- [Method](docs/method.md)
- [Data dictionary](docs/data_dictionary.md)

## Licence

MIT. Survey data belongs to its collector; only downsampled demo artefacts are included.
