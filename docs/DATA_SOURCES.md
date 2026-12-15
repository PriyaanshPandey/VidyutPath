# Data Sources & Attribution (`VidyutPath` / `URJA-X`)

All datasets used in this platform are free and open/public datasets. Large raw geospatial dumps (`.osm.pbf`, `.gpkg`, GeoTIFF rasters, raw multi-MB CSV/GeoJSON archives) remain on disk (`data_lake/raw/` or existing top-level raw folders) and are **never** loaded wholesale into PostgreSQL.

## 1. OpenStreetMap (ODbL Attribution — Mandatory)
- **Datasets:** `EV-Roads/` (`india-latest.osm.pbf`, `india_roads.osm.pbf`, `india_highways.gpkg`, `india_nh.gpkg`, `india_corridors.gpkg`, `india_pois.gpkg`) and `Electricity-Data/` (`india_electricity_final.csv`, `india_transmission_lines.geojson`).
- **Source:** OpenStreetMap contributors via Geofabrik (`https://download.geofabrik.de/asia/india-latest.osm.pbf`).
- **License & Attribution:** **Open Database License (ODbL) v1.0** (`https://opendatacommons.org/licenses/odbl/`).
  > Map data © OpenStreetMap contributors, available under the Open Database License (ODbL).
- **Usage:** Road-network graph & travel-time matrices, National Highways backbone, candidate POI extraction (`fuel`, `parking`, `mall`, `bus_station`), and power grid asset proximity.

## 2. MoRTH VAHAN EV Registrations (`ELECTRIC(BOV)`)
- **Datasets:** `EV-Population/vahan/` (`ev_rto_bov_master.csv`, `ev_rto_bov_yearly.csv`, `ev_state_totals.csv`, `rto_district_mapping.csv`, and `raw/`).
- **Source:** Ministry of Road Transport & Highways (MoRTH) VAHAN Dashboard (`https://vahan.parivahan.gov.in/vahan4dashboard/`).
- **Coverage:** 36 States/UTs, 1,372 RTOs, 6,429,726 BOVs as of `2026-12-11` (`2014–2026` yearly series).

## 3. Existing Public EV Charging Stations
- **Datasets:** `EV-Charger/india_ev_charging_raw.csv` (`39,641` raw charger records; `39,524` valid units across `26,703` deduplicated stations).
- **Source:** Public EV charger registries (BEE EV-Yatra / OCM / CPO open listings).

## 4. Upgraded Indian Fuel Pump Database (MIT License)
- **Datasets:** `Electricity-Data/fuel-pumps/india_fuel_pumps.csv` (`104,882` raw outlets; `104,881` valid India outlets, `1` quarantined).
- **Source:** `ForceGT/india-fuel-pumps` (IOCL, BPCL, HPCL, Nayara, JioBP, Shell).
- **License:** **MIT License** (also disclosed in `docs/DATA_DISCLOSURE.md`).

## 5. Administrative Boundaries
- **Datasets:** `data/boundaries/india_states.geojson` (36 ADM1 States/UTs) and `data/boundaries/india_districts.geojson` (735 ADM2 Districts).
- **Source:** geoBoundaries India ADM1/ADM2 (`CC BY 4.0`).

## 6. Population Density & Night-Time Lights Rasters
- **WorldPop Population Density:** `EV-Population/data/ind_pd_2020_1km.tif` (1 km gridded population, `CC BY 4.0`).
- **NOAA/VIIRS Night-Time Lights:** `EV-NightLights/data/india_viirs_ntl_500m.tif` (500 m radiance GeoTIFF, public domain / NOAA).

## 7. IHMCL / NHAI FASTag Highway Toll Traffic
- **Datasets:** `Trafic data/ihmcl_monthly/ihmcl_jan_2026_matched_traffic.csv` (`866` toll plazas, `FULL_TRAFFIC`) and the remaining `11` monthly CSVs in `Trafic data/ihmcl_monthly/*.csv` (`Aug–Dec 2025`, `Feb–Jul 2026`, `ANNUAL_PASS` scope only).
- **Source:** IHMCL / NHAI public toll traffic reports.

## 8. Robots.txt, Terms of Service & Automated Download Policy
`pipeline/sources.yaml` governs scheduled ingestion cleanly without violating portal ToS or `robots.txt`:
- **No Unattended Scraping:** Public government/portal dashboards without an official bulk API (MoRTH VAHAN4 dashboard using stateful JSF requests, BEE EV-Yatra / public charger portals, IHMCL FASTag monthly reports) are configured strictly as `type: manual_upload` watching `data_lake/inbox/`. Operators drop freshly downloaded CSV exports into `data_lake/inbox/{chargers,vahan,traffic}/`, which `pipeline.run` detects automatically.
- **Approved / Open-Data Downloads Only:** Automated `url_download` entries in `pipeline/sources.yaml` stay `null`/disabled until the project owner confirms a sanctioned endpoint and license (`[MANUAL]` sign-off).
- **Open-Data Attribution Preserved:**
  - OpenStreetMap extracts (`EV-Roads/`, `Electricity-Data/`): **ODbL v1.0** (`© OpenStreetMap contributors`).
  - geoBoundaries ADM1/ADM2 (`data_lake/reference/`): **CC BY 4.0**.
  - WorldPop 1 km population density raster: **CC BY 4.0**.
  - NOAA VIIRS 500 m night-time lights raster: **Public Domain**.
  - ForceGT India Fuel Pumps: **MIT License**.

## 9. Source Registry & Update Cadence (`pipeline/sources.yaml`)

| Source Key | Dataset | Origin / Owner | License & Attribution | Update Cadence | Ingestion Type & Local Fallback |
|---|---|---|---|---|---|
| `chargers_public` | Public EV Chargers CSV | BEE EV-Yatra / CPO public listings | Public regulatory snapshot; manual export | **Weekly** (`0 2 * * 0` UTC) | `manual_upload`: `data_lake/inbox/chargers/` -> fallback `EV-Charger/india_ev_charging_raw.csv` |
| `vahan_ev_registrations` | MoRTH VAHAN EV BOV (F1–F4) | Ministry of Road Transport & Highways (MoRTH) | Government public statistical dashboard | **Monthly** (`0 3 1 * *` UTC) | `manual_upload`: `data_lake/inbox/vahan/` -> fallback `EV-Population/vahan/` |
| `ihmcl_toll_traffic` | IHMCL / NHAI FASTag Traffic | IHMCL / NHAI | Government public toll traffic reports | **Monthly** (`15 3 1 * *` UTC) | `manual_upload`: `data_lake/inbox/traffic/` -> fallback `Trafic data/ihmcl_monthly/` |
| `candidate_sites_snapshot` | POI Candidate Sites | OpenStreetMap POIs + WorldPop + NOAA VIIRS | **© OpenStreetMap contributors (ODbL v1.0)**; WorldPop (CC BY 4.0); VIIRS (Public Domain) | **Monthly** (`30 3 1 * *` UTC) | `local_file`: `data/snapshots/real_india_candidates.parquet` |
| `electricity_grid_points` | Substations / Transformers / Plants | OpenStreetMap power extract | **© OpenStreetMap contributors (ODbL v1.0)** | **Monthly** (`30 3 1 * *` UTC) | `local_file`: `Electricity-Data/Points/india_electricity_final.csv` (`129 MB` `india_transmission_lines.geojson` stays on disk) |
| `ev_forecasts` | State EV Forecast & History | Internal URJA-X SARIMAX / ETS outputs (from VAHAN) | Internal derived data | **Monthly** (`30 3 1 * *` UTC) | `local_file`: `forecast_engine/artifacts/{forecasts_state,history_state}.parquet` |
| `admin_boundaries` | India States (`36`) & Districts (`735`) | geoBoundaries (ADM1 / ADM2) | **CC BY 4.0** (WmGeoLab / geoBoundaries) | **Static** | `local_file`: `data_lake/reference/{india_states,india_districts}.geojson` |
| `rasters_population_viirs` | Population Density & Nightlights GeoTIFFs | WorldPop 2020 (1 km) & NOAA VIIRS DNB (500 m) | WorldPop **CC BY 4.0**; NOAA VIIRS **Public Domain** | **Static** | `local_file` (stays on disk, sampled via `pipeline/enrich_candidates.py`) |
