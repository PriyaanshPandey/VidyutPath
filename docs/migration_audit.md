# URJA-X / VidyutPath — Phase 1 Data Gap Audit & Migration Plan

**Date:** 2026-12-13  
**OLD (Read-Only):** `/Users/vishal/code/urjax_prototype/urjax`  
**NEW (Target):** `/Users/vishal/code/final_bombay/VidyutPath`  
**Mode:** Phase 1 Audit Only (read-only; no data/code modified)

---

## 1. Executive Verdict

**Carried forward?** **PARTIALLY** — **~66% of useful OLD data assets are already in NEW** (including VAHAN 1,372-RTO EVs, 39,641 chargers, 1.7M electricity points, 47,714 transmission lines, Jan 2026 full toll traffic, plus NEW-only WorldPop, VIIRS NightLights, OSM roads/POIs, and `geoBoundaries` polygons).  
**Key missing upgrades in NEW:**
1. **Upgraded Fuel Pump Database (`india_fuel_pumps.csv`, 104,882 outlets, MIT License)** — **MISSING** in NEW (NEW currently uses only `6,146` subsampled OSM fuel pumps inside `real_india_candidates.parquet`).
2. **Multi-Month IHMCL Annual Pass Toll Traffic (`ihmcl_monthly/*.csv`, 11 months, 10,279 rows)** — **MISSING** in NEW (NEW only has Jan 2026 full traffic, `866` rows).
3. **DuckDB/Parquet Architecture (`docs/DB_ARCHITECTURE_PLAN.md`)** — **NOT YET IMPLEMENTED** in NEW (NEW uses Parquet snapshots + `real_india_candidates.parquet`, no `.duckdb` store, no `v1_baseline` vs `v2_upgraded` snapshot separation).

---

## 2. Doc-vs-Files Discrepancies Found

| Claim in Docs / Context | Actual State on Disk |
|---|---|
| `DB_ARCHITECTURE_PLAN.md` & prompt cite **5 months (`Aug–Dec 2025`, 3,895 rows)** of IHMCL Annual Pass traffic | OLD actually has **11 months (`Aug–Dec 2025` + `Feb–Jul 2026`, `10,279` rows)** in `data/raw/Trafic data/ihmcl_monthly/*.csv` plus **11 source PDFs** in OLD root. |
| `DB_ARCHITECTURE_PLAN.md` says `ind_pd_2020_1km.tif`, `india_viirs_ntl_500m.tif`, `geoBoundaries`, `EV-Roads/` are missing | In **NEW (`VidyutPath`)**, **all 21 paths** in `config/data_sources.yaml` exist on disk (`EV-Population/data/ind_pd_2020_1km.tif`, `EV-NightLights/data/india_viirs_ntl_500m.tif`, `EV-Roads/*.gpkg`, `data/boundaries/*.geojson`). |
| `EV-Population/vahan/` vs `data/raw/EV-Vehicle/rto/` in OLD | Exact duplicate of 80 files inside OLD; all 160 files match NEW's `EV-Population/vahan/` **100% by content** (differ only by CRLF `\r\n` vs LF `\n` due to NEW's `.gitattributes`). |
| `forecast_engine/artifacts/national_summary.json` reports `8,810,476` EVs (`2026-05-01`) | `EV-Population/vahan/ev_state_totals.csv` (`2026-12-11`) totals `6,429,726` `ELECTRIC(BOV)` — `forecast_engine` was trained on the broader `EV Sales Data.xlsx` series. |

---

## 3. Bucket Classification Summary (319 OLD Files)

| Bucket | Count | Details |
|---|---:|---|
| **1. CARRIED** | 0 | Exact path + exact SHA-256 (0 because NEW uses LF line endings and restructured top-level folders). |
| **2. CARRIED BUT DIFFERENT** | 168 | `160` VAHAN CSV/MD + `1` `india_ev_charging_raw.csv` are **100% content-identical** after `\r\n`→`\n` normalization; `4` `.gitkeep`; `3` genuinely different (`config/params.yaml`, `manifest.json`, `web/index.html`). |
| **3. MISSING IN NEW** | 37 | `india_fuel_pumps.csv` (1), `ihmcl_monthly/*.csv` (11), `*-Annual-Pass-Data*.pdf` (11), `config/district_crosswalk.csv` (1), OLD `data/processed/*` GeoJSON/JSON (10), `docs/reference/*.pdf` (2), `web/src/config/palettes.ts` (1). |
| **4. RENAMED/MOVED** | 3 | Exact SHA-256 at new top-level paths: `india_electricity_final.csv`, `india_transmission_lines.geojson`, `ihmcl_jan_2026_matched_traffic.csv`. |
| **5. SUPERSEDED** | 111 | `EV Sales Data.xlsx` (1) + `opencity_ev_data/*.csv` (110) — superseded by NEW's national 1,372-RTO VAHAN dataset. |
| **Total** | **319** | All OLD data/config/artifact files accounted for. |

---

## 4. Detailed Inventory & Recommendations (Missing / Different / Key Assets)

| Asset (OLD Path) | Bucket | Format / Size | Rows / CRS | Quality & Schema Notes | Usefulness | Action | Risk |
|---|---|---|---|---|---|---|---|
| `data/raw/Electricity-Data/fuel-pumps/india_fuel_pumps.csv` | MISSING | CSV, 56.65 MB | 104,882 / `EPSG:4326` | 0 dup `stationId`; 0 null coords; **1 out-of-India row** (`lat=1.3055`, Nayara Erode); 6 brands; **MIT License** | **HIGH** (17.1x more brownfield sites vs NEW's 6,146) | **Migrate** (`Electricity-Data/fuel-pumps/`, Git LFS) | Low (add MIT attribution) |
| `data/raw/Trafic data/ihmcl_monthly/*.csv` (11 files: Aug–Dec 2025, Feb–Jul 2026) | MISSING | CSV, 1.15 MB total | 10,279 / `EPSG:4326` | **19.1%–26.9% null coords**; 100% null class splits & revenue (`ANNUAL_PASS` scope only); Aug 2025 is half-month | **MEDIUM** (seasonality multiplier for traffic) | **Migrate** (`Trafic data/ihmcl_monthly/` w/ `data_scope`) | Med (must not mix w/ full AADT) |
| `*-Annual-Pass-Data*.pdf` (11 root PDFs) | MISSING | PDF, 4.18 MB total | — | Raw IHMCL PDFs already parsed into `ihmcl_monthly/*.csv` | **LOW** (provenance archive) | **Skip** (or archive outside git) | Low |
| `EV-Population/vahan/*` (80 files) & `data/raw/EV-Vehicle/rto/*` (80 files) | CARRIED BUT DIFF (LF/CRLF) | CSV/MD, 1.07 MB+ | 1,372 RTOs, 36 states | Content-identical to NEW `EV-Population/vahan/`. Note: NEW drops `29,696` `others` & doesn't pop-split `8` low-conf RTOs | **HIGH** (already in NEW) | **Skip copy**; **Fix ingestion** (pop-split 8 low-conf RTOs) | Low |
| `data/raw/EV-Charger/india_ev_charging_raw.csv` | CARRIED BUT DIFF (LF/CRLF) | CSV, 6.48 MB | 39,641 / `EPSG:4326` | Content-identical to NEW `EV-Charger/india_ev_charging_raw.csv` (`39,524` valid, `117` invalid) | **HIGH** (already in NEW) | **Skip** | None |
| `india_electricity_final.csv`, `india_transmission_lines.geojson`, `ihmcl_jan_2026_matched_traffic.csv` | RENAMED/MOVED | CSV/GeoJSON, 370.4 MB | 1.72M / 47.7k / 866 | Exact SHA-256 match in NEW (`Electricity-Data/`, `Trafic data/`) | **HIGH** (already in NEW) | **Skip** | None |
| `config/params.yaml` | CARRIED BUT DIFF | YAML, 8.68 KB vs 4.96 KB | — | Different architecture (`urjax` pipeline vs `evplan` MILP/H4); NEW has `20261212` seed & `evplan` schema | **HIGH** (keep NEW) | **Skip** (never overwrite teammate config) | High if overwritten |
| `data/processed/manifest.json` | CARRIED BUT DIFF | JSON, 5.41 KB vs 851 B | — | OLD `v1` manifest vs NEW `real_india_30e71c4ebf8369df/manifest.json` | **MEDIUM** | **Merge by hand** (versioned `v2_upgraded` manifest) | Low |
| `config/district_crosswalk.csv` | MISSING | CSV, 28.8 KB | 735 | Maps `IND_0001`–`IND_0735`; NEW uses `geoBoundaries` `shapeID` directly | **LOW** | **Skip** (unless `v1` ID cross-ref needed) | Low |
| `data/processed/*.geojson` & `*_summary.json` (10 files) | MISSING | GeoJSON/JSON, 55.66 MB | — | OLD `v1` processed outputs (`39,524` chargers, `735` districts, `287` sites) | **LOW** (`v1_baseline` reference) | **Skip** (or freeze in `v1_baseline` outside git) | Low |
| `data/raw/EV-Vehicle/EV Sales Data.xlsx` + `opencity_ev_data/*.csv` (110 files) | SUPERSEDED | XLSX/CSV, 57.52 MB | 121,487 + 514,241 | State-only / heterogeneous city tables superseded by 1,372-RTO VAHAN | **NONE** | **Skip** | None |
| `docs/reference/*.pdf` (2), `web/index.html`, `web/src/config/palettes.ts` | MISSING / DIFF | PDF/HTML/TS, 4.64 MB | — | OLD docs & UI palette | **NONE** | **Skip** | None |

---

## 5. Structural & Code-Level Audit of NEW (`VidyutPath`)

1. **No `api/store.py` or `pipeline/*.py` in NEW:** Teammates replaced OLD's `api/` and `pipeline/` with `evplan/` (`evplan/api/app.py`, `evplan/api/service.py`, `evplan/data/ingest.py`, `evplan/sites/real_candidates.py`) and `forecast_engine/`.
2. **All `config/data_sources.yaml` paths exist on disk (21/21 `True`):** Unlike OLD (where rasters/boundaries were missing), NEW has `ind_pd_2020_1km.tif`, `india_viirs_ntl_500m.tif`, `EV-Roads/*.gpkg`, and `data/boundaries/*.geojson`.
3. **NEW Snapshot (`data/snapshots/real_india_30e71c4ebf8369df/`):**
   - `admin_boundaries.parquet`: `771` rows (`36` states + `735` districts)
   - `charging_stations.parquet`: `26,703` deduplicated stations (`43,949` total connectors); `charger_units.parquet`: `39,524` valid units (`4,612` `dedup_conflicts.parquet`)
   - `ev_registrations.parquet`: `5,488` rows, **`6,400,030`** EVs (excludes `29,696` `others` from `6,429,726` total BOVs; keeps `8` `low`-confidence RTOs with `district_code = rto_code` instead of splitting by district population share)
   - `traffic_aadt.parquet`: `866` rows (Jan 2026 only)
   - `real_india_candidates.parquet`: `7,278` rows (`6,146` `fuel_pump`, `637` `default`, `309` `parking`, `186` `mall`) — subsampled at 18 POIs/district from OSM `india_pois.gpkg`.

---

## 6. Data-Quality Issues & Expected Impact of Upgraded Data

- **Chargers (`39,641` → `39,524`):** `117` corrupted/equal `lat == lon` rows; NEW already handles this (`39,524` in `charger_units.parquet`).
- **Fuel Pumps (`104,882` → `104,881`):** `1` out-of-India row (`stationId=494e71856670b5f2`, `lat=1.305542, lng=77.679957`, Nayara) must be quarantined/dropped; `8.65%` null `state`, `10.61%` null `city`/`pincode`, `72.98%` null `amenities`. Using `104,881` OMC outlets vs `6,146` OSM fuel pumps expands brownfield candidates **17.1x**, changing district `feasibility_score`, candidate pool size, and `R2`/siting recommendations.
- **VAHAN (`6,429,726` vs `6,400,030` vs `8,810,476`):** `29,696` `others` BOVs dropped in `ev_registrations.parquet`; `8` `low`-confidence statewide RTOs (`56,351` EVs: `DL13, DL51, DL52, DL53, KL15, HR70, PB1, HP62`) are not population-split across districts; `forecast_engine` uses `8,810,476` (`2026-05-01` broader series) vs `6,429,726` (`2026-12-11` `ELECTRIC(BOV)`).
- **IHMCL Monthly Traffic (`10,279` rows across 11 months):** `19.1%–26.9%` null coordinates per month; `100%` null vehicle-class splits & revenue (`ANNUAL_PASS` only); Aug 2025 is half-month (`15–31 Aug`). Must be stored with `data_scope='ANNUAL_PASS'` and used only as a plaza-level seasonality multiplier on Jan 2026 full traffic.
- **Git LFS:** `.gitattributes` tracks `Electricity-Data/**/*.csv` and `*.parquet` via Git LFS, but **does NOT track `.duckdb`** (nor is `.duckdb` in `.gitignore`).

---

## 7. What Could Not Be Verified

- Live execution of `evplan` / `PlannerService` and `pytest` in NEW (`VidyutPath`), because no Python environment with `pydantic_settings` / `highspy` is installed on this machine (only `urjax/.venv` is present).
