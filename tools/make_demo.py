# -*- coding: utf-8 -*-
"""Copy a result directory into a slim, commit-friendly demo bundle.

Keeps only what the viewer and the deliverables actually need (drops the
intermediate ``work/`` arrays and the 20 MB classified cloud):

    python tools/make_demo.py results/site01 demo/site01
"""
from __future__ import annotations

import os
import shutil
import sys

KEEP_FILES = (
    "entities.csv", "entities.geojson", "attribute_table.xlsx",
    "lava_entities.sqlite", "hillshade.png", "hillshade.pgw", "classes.png",
    "dsm.asc", "metrics.json", "evaluation.json", "evaluation_global.json", "README.txt",
)
KEEP_DIRS = ("scene",)


def main(src: str, dst: str) -> int:
    if not os.path.isdir(src):
        raise SystemExit(f"no such result directory: {src}")
    os.makedirs(dst, exist_ok=True)
    total = 0
    for name in KEEP_FILES:
        p = os.path.join(src, name)
        if os.path.isfile(p):
            shutil.copy2(p, os.path.join(dst, name))
            total += os.path.getsize(p)
    for name in KEEP_DIRS:
        p = os.path.join(src, name)
        if os.path.isdir(p):
            shutil.copytree(p, os.path.join(dst, name), dirs_exist_ok=True)
            total += sum(os.path.getsize(os.path.join(p, f)) for f in os.listdir(p))
    note = os.path.join(dst, "README.txt")
    with open(note, "w", encoding="utf-8") as fh:
        fh.write(
            "lava-entity demo bundle\n"
            "=======================\n\n"
            "Pre-computed results of one full run (see metrics.json for the configuration\n"
            "snapshot and runtime). Serve it with:\n\n"
            "    lava-entity serve -r demo/site01\n\n"
            "Files\n"
            "  scene/                 WebGL viewer assets (points.bin + scene.json + hillshade)\n"
            "  lava_entities.sqlite   attribute store: entities / relations / classes\n"
            "  entities.geojson       entity footprints + attributes (QGIS / PostGIS)\n"
            "  entities.csv           attribute table\n"
            "  attribute_table.xlsx   formatted workbook\n"
            "  dsm.asc                digital surface model (ESRI ASCII grid)\n"
            "  hillshade.png/.pgw     georeferenced hillshade\n"
            "  classes.png            semantic class map\n"
            "  metrics.json           run metrics and configuration\n"
            "  evaluation.json        threshold sensitivity (+-15%, one gate at a time)\n"
            "  evaluation_global.json all-threshold stress test\n")
    print(f"{dst}: {total / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    raise SystemExit(main(sys.argv[1], sys.argv[2]))
