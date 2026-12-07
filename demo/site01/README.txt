lava-entity demo bundle
=======================

Pre-computed results of one full run (see metrics.json for the configuration
snapshot and runtime). Serve it with:

    lava-entity serve -r demo/site01

Files
  scene/                 WebGL viewer assets (points.bin + scene.json + hillshade)
  lava_entities.sqlite   attribute store: entities / relations / classes
  entities.geojson       entity footprints + attributes (QGIS / PostGIS)
  entities.csv           attribute table
  attribute_table.xlsx   formatted workbook
  dsm.asc                digital surface model (ESRI ASCII grid)
  hillshade.png/.pgw     georeferenced hillshade
  classes.png            semantic class map
  metrics.json           run metrics and configuration
  evaluation.json        threshold sensitivity (+-15%, one gate at a time)
  evaluation_global.json all-threshold stress test
