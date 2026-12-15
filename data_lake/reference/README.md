# `data_lake/`

- `raw/` (**gitignored**): Large raw geospatial dumps (OSM `.osm.pbf`/`.gpkg`, GeoTIFF rasters, raw CSV/JSON dumps) stay on disk here and are **never** loaded wholesale into PostgreSQL. Only derived tables are loaded into `raw`/`staging`/`core`.
- `reference/` (**committed**): Small curated lookup tables (e.g., unit mappings, connector crosswalks, admin code reference CSVs).
