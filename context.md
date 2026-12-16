# `context.md` — URJA-X / VidyutPath Project Memory

**Last Updated:** Phase 9 (2026-12-15)

## 1. Repository Layout (Adapted to Existing `VidyutPath` Repo)
Existing project modules and datasets were **kept intact**:
- `evplan/` — Existing optimization, demand, spatial, forecasting & snapshot-backed FastAPI (`evplan/api/`).
- `forecast_engine/` — Existing 2014–2035 EV time-series forecasting artifacts & Streamlit viewer.
- `web/` — Existing React + TypeScript + Vite + MapLibre GL dashboard.
- `config/`, `data/`, `EV-Roads/`, `Electricity-Data/`, `EV-Charger/`, `EV-Population/`, `EV-NightLights/`, `Trafic data/`, `notebooks/`, `fixtures/`, `experiments/`, `docs/`, `tests/`.

New Phase 0 PostgreSQL/PostGIS & ETL scaffold added alongside existing modules:
- `db/` — `connection.py` (SQLAlchemy engine from `DATABASE_URL`), `alembic.ini`, `migrations/`, `seeds/`.
- `pipeline/` — Modular ETL package (`extract/`, `transform/`, `dedupe/`, `validate/`, `load/`, `refresh/`, `run.py`).
- `api/` — PostGIS + RLS-backed FastAPI application (`app.py`, `routers.py`, `services.py`, `planner_engine.py`, `auth.py`, `deps.py`, `db.py`, `schemas.py`, `v1_db.py`).
- `pipeline/worker.py` & `pipeline/dpr.py`: `FOR UPDATE SKIP LOCKED` job worker (`shortlist_sites`, `generate_dpr`, `recompute_state`) and ReportLab PDF DPR generator saving to `data_lake/dprs/`.
- `web/src/api/workflow.ts`, `web/src/components/WorkflowPanel.tsx`, `web/src/App.tsx` (Data Quality Dashboard inside Audit tab), `docs/API_FLOW.md`: React workflow panel + documented JSON contracts.
- `data_lake/` — `raw/` (gitignored for large on-disk files), `reference/` (committed small lookup tables), `inbox/`, `dprs/`, `backups/`.
- `scripts/` — Cross-platform demo and DB helpers (`demo.ps1`, `demo.sh`, `db.ps1`, `db.sh`, `backup_db.ps1`, `backup_db.sh`), plus `Makefile` `demo` target.
- `docs/` — `DATA_SOURCES.md` (ODbL + update cadence), `ASSUMPTIONS_AND_LIMITS.md`, `DEMO_SCRIPT.md`, `OPEN_QUESTIONS.md`, `SCHEMA.md`, `ev_reconciliation.md`, `API_FLOW.md`.
- `tests/` — DB integration, tiny fixtures (`tests/fixtures/tiny_chargers.csv`), unit, math, budget, E2E, workflow, RLS security, and Phase 9 performance/dashboard tests (`tests/db/test_phase9_hardening_and_fixtures.py`).

## 2. Database & Migrations State
- **Engine:** PostgreSQL 16 + PostGIS 3.4 (`postgis/postgis:16-3.4` in `docker-compose.yml`), persistent volume `urjax_postgis_data`, port `5432`.
- **Pipeline & Scheduler Containers:** Python 3.11 (`Dockerfile.pipeline`), repo mounted at `/app`, `depends_on: postgis (service_healthy)` (`urjax-pipeline` + `urjax-scheduler` running `python -m pipeline.scheduler`).
- **Applied Migrations (`db/migrations/versions/`):**
  - `0001_init_extensions_and_schemas`: **applied & verified** (`postgis` `3.4`, `pg_trgm`, schemas `raw`, `staging`, `core`, `app`).
  - `0002_raw_layer`: **applied & verified** (`raw.ingest_batches`, `raw.chargers_csv`, `raw.vahan_rto_yearly`, `raw.vahan_rto_master`, `raw.vahan_state_class`, `raw.vahan_rto_district_map`, `raw.ihmcl_traffic`, `raw.fuel_pumps`, `raw.electricity_points`, `raw.forecast_state`).
  - `0003_staging_layer`: **applied & verified** (`staging.quarantine`, `staging.chargers`, `staging.vahan_*`, `staging.ihmcl_traffic`, `staging.fuel_pumps`, `staging.grid_assets`, `staging.forecast_state`).
  - `0004_core_layer`: **applied & verified** (`core.states`, `core.districts`, `core.name_aliases`, `core.operators`, `core.stations`, `core.charger_units`, `core.station_source_links`, `core.rto`, `core.ev_registrations_yearly`, `core.ev_registrations_by_category`, `core.vehicle_class_map`, `core.ev_registrations_state_class`, `core.candidate_sites`, `core.grid_assets`, `core.toll_plazas`, `core.toll_traffic_monthly`, `core.forecast_state`, `core.data_quality_runs`).
  - `0005_app_layer`: **applied & verified** (`app.users`, `app.proposals`, `app.budget_pools`, `app.allocations`, `app.sites`, `app.dprs`, `app.jobs`, `app.audit_log`).
  - `0006_name_aliases_state_scope`: **applied & verified** (adds `state_id` scope + updated unique constraint on `core.name_aliases` so identically named districts in different states never collide).
  - `0007_phase3_charger_pipeline`: **applied & verified** (`staging.stations_clean`, `staging.dedupe_audit`, `core.pipeline_runs`, plus `source`/`batch_id` on `core.charger_units`).
  - `0008_phase4_vahan_updates`: **applied & verified** (`uq_core_rto_state_code` on `core.rto`, `is_partial` on yearly tables, and `core.v_ev_by_district` view).
  - `0009_traffic_scope_and_metadata`: **applied & verified** (`data_scope` and `is_half_month` on `core.toll_traffic_monthly`, `matched_source_name` on `core.toll_plazas`).
  - `0010_phase5_derived_layers`: **applied & verified** (`site_name`, `osm_id`, `bays_max` on `core.candidate_sites`; `core.forecast_history`, `core.forecast_state_monthly`; materialized views `core.mv_station_capacity_by_district`, `core.mv_ev_per_charger_by_district`, and `core.refresh_planner_mvs()`).
  - `0011_phase6_orchestration`: **applied & verified** (`dry_run`, `since_date`, `counts`, `error` on `core.pipeline_runs`; `report_path` on `core.data_quality_runs`).
  - `0012_phase7_rls_and_auth`: **applied & verified** (`full_name`/`is_active`/`created_at` on `app.users`, `updated_at` on `app.proposals`, `urjax_app` non-superuser role, and PostgreSQL `FORCE ROW LEVEL SECURITY` policies on `app.proposals`, `app.allocations`, `app.sites`).
  - `0013_phase8_workflow_and_dprs`: **applied & verified** (`planned_config`/`reasoning_scores`/`estimated_cost_inr`/`district_id`/`site_name` on `app.sites`, `allocation_id`/`format` + `uq_app_dprs_site_id` on `app.dprs`, `core.state_benefit_curves`, and `urjax_app` grants).
  - `0014_phase9_performance_indexes`: **applied & verified** (pre-simplified `geom_map` + GIST indexes on `core.states`/`core.districts`, GIST `(geom::geometry)` + `(status, state_id, station_id)` on `core.stations`, expression indexes on `lower(name)`/`lower(code)`/`lower(state_name)`/`lower(district_name)`, `(plaza_id, data_scope, month DESC)` on `core.toll_traffic_monthly`, and partial indexes on `raw.ihmcl_traffic`).
- **Loaded Tables (`core.*`):**
  - `core.states`: **36** rows (`0` invalid geometries, `ST_SimplifyPreserveTopology(..., 0.001)` + `ST_MakeValid`, SRID `4326`).
  - `core.districts`: **735** rows (`0` invalid geometries, parent `state_id` attached spatially, SRID `4326`).
  - `core.operators`: **67** canonical operators deduplicated from 70 raw CPO names.
  - `core.stations`: **26,529** deduplicated active stations from `EV-Charger/india_ev_charging_raw.csv` (deterministic `ST_<24hex>` IDs).
  - `core.charger_units`: **28,485** distinct station-unit specifications (preserving raw text in `raw_text_charger_type` / `raw_text_rating`).
  - `core.station_source_links`: **39,417** source-record provenance links.
  - `core.rto`: **1,372** RTOs (`1,246` mapped to `district_id`, `126` `district_id IS NULL`: `8` `low`-confidence + `118` unresolved `high`/`medium` district spellings pending `district_alias_approved.csv`).
  - `core.ev_registrations_yearly`: **17,836** rows (`2014–2026`; `y2026` flagged `is_partial = true`).
  - `core.ev_registrations_by_category`: **6,860** rows (`6,429,726` total BOVs across `2W`, `3W`, `4W`, `BUS`, `OTHER`).
  - `core.ev_registrations_state_class`: **684** rows (`36` states × `19` VAHAN class codes; `6,429,726` total BOVs).
  - `core.v_ev_by_district`: View summing confident RTOs (`high`/`medium` with resolved `district_id`) + one `'unmapped'` remainder row per state (`SUM = 6,429,726`).
  - `core.data_quality_runs`: stores JSON reconciliation reports; human-readable report written to `docs/ev_reconciliation.md`.
  - `core.toll_plazas`: **879** IHMCL FASTag toll plazas (`Point(4326)` GIST).
  - `core.toll_traffic_monthly`: **8,761** monthly traffic rows across all **12** months (`Aug 2025 – Jul 2026` from `Trafic data/ihmcl_monthly/*.csv`; `866` `FULL_TRAFFIC` for Jan 2026, `7,895` `ANNUAL_PASS` for remaining 11 months; `Aug 2025` flagged `is_half_month = true`; `2,382` null-coord unmatched rows quarantined in `staging.quarantine`).
  - `core.candidate_sites`: **7,278** enriched candidate POI sites (`data/snapshots/real_india_candidates.parquet`, `Point(4326)` GIST, all resolved spatially to `state_id` and `district_id`).
  - `core.grid_assets`: **6,036** power grid points (`263` substations, `5,750` unique transformers after 2 exact coord/name duplicates from 5,752 rows, `23` plants; filtered from `1,718,569` rows in `Electricity-Data/Points/india_electricity_final.csv`, `Point(4326)` GIST). `Electricity-Data/Lines/india_transmission_lines.geojson` (129 MB) remains on disk (not loaded; TODO note in `pipeline/load/derived.py`).
  - `core.forecast_state`: **1,080** annual December EOY forecast rows (`36` states × `10` years `2026–2035` × `3` scenarios with `lo80/hi80/lo95/hi95` from `forecast_engine/artifacts/forecasts_state.parquet`).
  - `core.forecast_state_monthly`: **12,765** monthly forecast rows (`4,255` source rows across 36 states + `All India` × `3` scenarios, `2026-06`–`2035-12`).
  - `core.forecast_history`: **4,936** monthly historical EV rows (`2014-01`–`2026-05` from `forecast_engine/artifacts/history_state.parquet`).
  - `core.mv_station_capacity_by_district`: **681** rows summarizing active station/unit/connector capacity per district/state.
  - `core.mv_ev_per_charger_by_district`: **3,435** rows joining district EV stock (`core.v_ev_by_district`) with charger supply (`core.mv_station_capacity_by_district`).
  - `staging.quarantine`: **224** rejected rows (`104` `COORDS_LAT_EQUALS_LON`, `93` `STATE_POLYGON_MISMATCH`, `14` `COORDS_OUTSIDE_INDIA_POLYGON`, `12` `COORDS_OUTSIDE_INDIA_BBOX`, `1` `COORDS_NON_NUMERIC`).
  - `staging.dedupe_audit`: **7,300+** merge clusters (`12,888` total row merges).
  - `core.name_aliases`: `245` manual/variant state alias entries (`source='manual'`) + `1,762` exact/`rapidfuzz >= 95` district aliases (`source='boundary'`, `'rto_district_mapping_exact'`, `'chargers_csv_exact'`, `'rapidfuzz_ge95'`).
  - Full-resolution GeoJSONs kept in `data_lake/reference/india_states.geojson` and `data_lake/reference/india_districts.geojson` (LFS-tracked).
  - Unmatched/low-confidence district suggestions (`token_set_ratio < 95`): **148** rows written to `data_lake/reference/district_alias_review.csv` (not auto-accepted).
- **Pipeline Modules & Commands (`pipeline/`):**
  - `pipeline/extract/profile_chargers.py`: generates `docs/charger_profile.md`.
  - `pipeline/extract/chargers.py`: idempotent file-hash gated raw extraction (`raw.chargers_csv`, `raw.ingest_batches`).
  - `pipeline/transform/chargers.py`: cleaning, operator canonicalisation, swap detection, Phase 2 admin + spatial state/district lookup, free-text connector/rating parsing.
  - `pipeline/validate/chargers.py`: Pandera + business-rule validation -> `staging.quarantine`.
  - `pipeline/dedupe/chargers.py`: H3-8 spatial blocking, 50 m proximity, operator + location fuzzy clustering, union of units, `staging.dedupe_audit`.
  - `pipeline/load/chargers.py`: idempotent UPSERT into `core.stations`, per-source unit replacement, missing-row refresh tracking, `core.station_source_links`.
  - `pipeline/extract/vahan.py`, `pipeline/transform/vahan.py`, `pipeline/load/vahan.py`: VAHAN F1–F4 raw ingest, unpivot/normalisation, `core.rto` / `core.ev_registrations_*` loading, and reconciliation reports (`core.data_quality_runs`, `docs/ev_reconciliation.md`).
  - `pipeline/extract/traffic.py`, `pipeline/transform/traffic.py`, `pipeline/load/traffic.py`: 12-month IHMCL traffic ingest (`Trafic data/ihmcl_monthly/*.csv`), null-coord quarantine, and `core.toll_plazas` / `core.toll_traffic_monthly` loading.
  - `pipeline/load/derived.py`: loads `core.candidate_sites`, `core.grid_assets` (with `raw.electricity_points` + `staging.grid_assets`), and `core.forecast_state` / `core.forecast_state_monthly` / `core.forecast_history`.
  - `pipeline/enrich_candidates.py`: recomputes candidate `state_id`/`district_id` (`ST_Contains`/KNN), `grid_dist_m`/`spare_kw` (`core.grid_assets` KNN `<->`), `nearest_toll_km`/`traffic_proxy` (`core.toll_plazas` KNN `<->`), and WorldPop (`1 km`) / VIIRS (`500 m`) raster samples from disk via `rasterio`.
  - `pipeline/refresh/mvs.py`: refreshes planner materialized views concurrently via `core.refresh_planner_mvs()`.
  - `pipeline/sources.yaml` & `pipeline/sources.py`: source registry (`manual_upload` via `data_lake/inbox/`, `local_file`, `url_download`), weekly/monthly crons, robots/ToS notes (`docs/DATA_SOURCES.md`).
  - `pipeline/locks.py`: PostgreSQL advisory locking (`pg_try_advisory_lock`) + stale `running` crash recovery (`reconcile_stale_running_runs()`).
  - `pipeline/quality/report.py`: generates DB + JSON data-quality reports (`core.data_quality_runs` + `data/quality/latest_data_quality_report.json`) and exposes `get_latest_data_quality_report_path()`.
  - `pipeline/scheduler.py` & `.github/workflows/refresh.yml`: APScheduler (`scheduler` compose service) and GitHub Actions scheduled/manual workflow.
  - `pipeline/backup.py`, `scripts/backup_db.ps1`, `scripts/backup_db.sh`: rolling 7-copy `pg_dump` backups into `data_lake/backups/`.
  - CLI: `python -m pipeline.run [all | chargers | ev | traffic | derived | refresh-mvs | dq-report] [--dry-run] [--since YYYY-MM-DD]`.
- **Seed Scripts (`db/seeds/`):**
  - `python -m db.seeds.seed_vehicle_class_map`: idempotently seeds all 19 VAHAN state-class codes (`2-3N`..`OTH`) into `core.vehicle_class_map` with `verified=false`.
  - `python -m db.seeds.seed_demo_users`: idempotently seeds 1 Admin, 1 MHI, and 2 State users (MH & KA) + 2 demo proposals from env passwords (`DEMO_*_PASSWORD` in `.env`).
- **FastAPI Run Command (Phase 7):** `uvicorn api.app:app --reload --port 8000` (Swagger UI at `/docs`).
- **Docker Build Note:** `.dockerignore` excludes multi-GB raw data directories and `node_modules` from the `pipeline` image build context (the repo is bind-mounted at `/app`).

## 3. Environment Variables (`.env` / `.env.example`)
- `POSTGRES_USER` (default `urjax`)
- `POSTGRES_PASSWORD` (placeholder in `.env.example`, real local value in `.env`)
- `POSTGRES_DB` (default `urjax`)
- `POSTGRES_HOST` (`localhost` from host; `postgis` inside Docker Compose network)
- `POSTGRES_PORT` (`5432`)
- `DATABASE_URL` (`postgresql+psycopg://urjax:...@localhost:5432/urjax`)
- `JWT_SECRET` (placeholder for future auth phase)
- `DATA_LAKE_DIR` (`data_lake`)

## 4. Commands to Start & Operate
**PowerShell (Windows):**
```powershell
.\scripts\db.ps1 up        # Start PostGIS + pipeline containers
.\scripts\db.ps1 migrate   # Run alembic -c db/alembic.ini upgrade head
.\scripts\db.ps1 test      # Run pytest -q tests/db
.\scripts\db.ps1 psql      # Open psql shell inside postgis container
.\scripts\db.ps1 down      # Stop containers (keeps volume)
```
**Direct / Make / Bash:**
```bash
docker compose up -d
alembic -c db/alembic.ini upgrade head
pytest -q tests/db
# Or: ./scripts/db.sh {up|down|psql|migrate|test}
# Or: make up / make migrate / make db-test / make psql / make down
```

## 5. Key Design Decisions
- Kept existing `evplan/`, `forecast_engine/`, `web/`, and existing top-level raw data folders intact while adding `/db`, `/pipeline`, `/api` (placeholder), and `/data_lake`.
- Used `psycopg` v3 (`postgresql+psycopg://`) + SQLAlchemy 2.x + Alembic (`%(here)s/migrations` in `db/alembic.ini` so `-c db/alembic.ini` works from repo root or inside `db/`).
- Kept existing `Makefile` `test` target unchanged for `evplan` unit/integration tests and added `up`, `down`, `psql`, `migrate`, `db-test`.
- **Scheduler Choice (Phase 6):** Running local Docker Compose `scheduler` (`urjax-scheduler` running `python -m pipeline.scheduler` via APScheduler).
- **External API URLs vs Scrapers:** Keep `url: null` (`manual_upload` via `data_lake/inbox/` + local repo fallbacks) in `pipeline/sources.yaml` for now. In Phase 7+, external **API connection URLs** will be stored in DB and configurable directly from an admin frontend dashboard (no code edits needed), while **scrapers** (if added) will live in `pipeline/` code.

---

## 6. v2 Charger Site Recommendation Engine — Phase 0 (2026-12-16)
- **What Changed:** Audited live PostGIS tables (`core.candidate_sites` 7,278 rows, `core.stations` 26,529 rows, `core.charger_units` 28,485 rows, VAHAN demand tables `core.rto` / `ev_registrations_*` / `v_ev_by_district` / `mv_*`, and forecast tables `core.forecast_state*` / `core.forecast_history`), documented 2027 & 2030 district demand lookup paths and coordinate quality (7 duplicate 5-decimal candidate pairs, 158 multi-operator station co-locations, 224 quarantined charger rows), froze M1 policy & M2 BEE/DISCOM cost benchmarks alongside UNVERIFIED weights/decay defaults, and created the `evplan.recsys` Pydantic output & config contract.
- **Files Created / Updated:**
  - `evplan/recsys/__init__.py` & `evplan/recsys/schemas.py` (`RecommendedSite`, `PolicyRecsysConfig`, `RecsysWeights`, `load_recsys_policy()`, `load_recsys_weights()`)
  - `config/policy.yaml` (preserved existing `PolicyConfig` keys; added M1 `policy_references`, `spacing_rules`, `pm_edrive_charger_specs`, per-charger-type `decay_by_charger_type`, and M2 `cost_benchmarks`)
  - `config/weights.yaml` (preserved existing `WeightsConfig` keys; added `recsys_component_weights` summing to `1.0`)
  - `docs/recsys_audit.md` (table schemas, null rates, coordinate quality, 2027/2030 district demand workflow)
  - `docs/ASSUMPTIONS.md` (canonical ASSUMPTIONS register — note: located under `docs/ASSUMPTIONS.md`, not repo root; added §2 M1/M2 verified benchmarks & UNVERIFIED v2 parameters)
  - `tests/unit/test_recsys_schemas.py` (unit tests validating YAML loading, unit-sum weights, decay bounds, `RecommendedSite` guards, and preserved legacy `RunConfig`)
- **Open Issues / Pending Verification:**
  - `UNVERIFIED` defaults needing validation before calibration: `spacing_rules.urban_grid_km` (`3.0 km` vs FY 2030 `1.0 km`), `highway_spacing_km` (`25.0 km` vs `20.0 km`), `min_gap_to_existing_m` (`300.0 m`), `hex_resolution` (`8`), all `decay_by_charger_type` radii, `recsys_component_weights` (`0.30/0.25/0.15/0.15/0.10/0.05`), and DISCOM 11 kV overhead vs underground XLPE default selection.
  - `7` duplicate 5-decimal coordinate pairs in `core.candidate_sites` and `126` (`9.18%`) unmapped RTOs in `core.rto` must be handled cleanly in the v2 candidate pool builder.

---

## 7. v2 Charger Site Recommendation Engine — Phase 1 (2026-12-16)
- **What Changed:** Built the full, deduplicated, enriched, hard-filter-flagged nationwide candidate universe in PostgreSQL (`core.candidate_sites_v2`, leaving `core.candidate_sites` `7,278` rows untouched). Combined (a) `Electricity-Data/fuel-pumps/india_fuel_pumps.csv`, (b) all eligible POIs from `EV-Roads/india_pois.gpkg` (no per-district cap), (c) `5 km`-sampled driving corridors from `EV-Roads/india_corridors.gpkg` snapped within `500 m` (or retained as `poi_type='corridor_virtual'`, `needs_manual_check=true`), and (d) best urban fill POIs for populated (`>= 1,500/km²` WorldPop) H3 res-8 hexes lacking candidates. Clustered within `75 m` (priority `fuel_pump > parking > mall > other`, keeping `sources` JSONB list), computed `road_side` (`left`/`right`/`center`) & `chainage_km` on corridor segments, vectorized GeoTIFF raster sampling (`WorldPop 1 km`, `VIIRS 500 m`), batched PostGIS KNN (`<->`) against `core.grid_assets`, `core.toll_plazas`, and `core.stations`, and applied all 5 hard-filter boolean flags without deleting inside-India rows.
- **Scale & Quality Results:** Extracted `305,179` raw candidates -> quarantined `166` outside-India coordinates into `staging.quarantine` (`source_name='candidate_sites_v2'`) -> loaded **`245,051`** deduplicated candidates across **`36` States/UTs** and **`735` Districts** in **`184.73 s`** with **`0.000%` null rate** across all 11 enrichment columns (`is_in_india`: `245,051`; `is_near_road`: `205,150`; `is_not_duplicate_of_station`: `215,173`; `grid_reachable`: `48,095`; `land_type_ok`: `188,563`).
- **Files Created / Updated:**
  - `db/migrations/versions/0015_core_candidate_sites_v2.py` (creates `core.candidate_sites_v2` with GIST + 5 btree indexes)
  - `evplan/recsys/candidates_v2.py` (`build_candidate_sites_v2`, `deduplicate_candidates_v2`, `stable_candidate_id_v2`, vectorized raster & batched PostGIS KNN enrichment, CLI entrypoint)
  - `config/policy.yaml` & `evplan/recsys/schemas.py` (`candidate_v2` thresholds & `CandidateV2Config` validator)
  - `docs/ASSUMPTIONS.md` (`V2-01`–`V2-06`), `docs/SCHEMA.md` (`0015_core_candidate_sites_v2`), `docs/recsys_candidates_v2_report.md` (full audit report)
  - `tests/db/test_recsys_phase1_candidates_v2.py` (nationwide acceptance + 3-district audit for `Pune`, `Bangalore`, `Varanasi`)
- **Open Issues:**
  - `grid_reachable` is `false` for `196,956` candidates (> 5,000 m from the `6,036` OSM power points in `core.grid_assets`); actual DISCOM `11 kV` feeder density is denser than OSM substation coverage (`OQ-005`).
  - `V2-01`–`V2-06` thresholds (`75 m`, `5 km`, `500 m`, `300 m`, `5,000 m`, `1,500/km²`) remain `UNVERIFIED`.

---

## 8. v2 Charger Site Recommendation Engine — Phase 2 (2026-12-16)
- **What Changed:** Built the spatial demand surface in PostgreSQL replacing synthetic city cells (`_build_city_placement_instance` and legacy functions left untouched). Disaggregated district VAHAN EV stock (`core.v_ev_by_district` where `is_unmapped=false`) across `180,596` active H3 res-8 hexes weighted inside each district via `[0, 1]`-normalised `w_h = 0.40*pop_density + 0.25*nightlights + 0.20*road_length_density + 0.15*commercial_poi_density` (`config/weights.yaml -> demand_disaggregation_weights`), scaled to horizon years `2026`, `2027`, and `2030` using DB `core.forecast_state_monthly` (`conservative`, `base`, `optimistic` multipliers), and converted segments (`2W`, `3W`, `4W`, `BUS`+`OTHER`) into daily public kWh/day using `config/params.yaml` & `config/policy.yaml`. Built `5 km` highway corridor segments (`core.demand_corridor_seg`) from `EV-Roads/india_corridors.gpkg` with IDW toll PCU interpolation (`core.toll_plazas` / `FULL_TRAFFIC`), state EV traffic flow shares (`core.forecast_history`), and public-charging need factors (`get_demand(state, district, horizon_year, scenario)`).
- **Scale & Verification:** `core.demand_hex`: **`541,788` rows** (`180,596` unique hexes × 3 horizons); `core.demand_corridor_seg`: **`252,678` rows** (`6,023` corridors × 3 horizons); runtime **`162.12 s`**; max district EV conservation error **`0.0%`**; exported Metro (`Bangalore` 2030) and Rural (`Barmer` 2030) GeoJSONs for visual inspection.
- **Files Created / Updated:**
  - `db/migrations/versions/0016_core_demand_surface.py` (`core.demand_hex`, `core.demand_corridor_seg` with GIST & lookup btree indexes)
  - `evplan/recsys/demand_surface.py` (`build_demand_surface`, `compute_dasymetric_hex_weights`, `get_demand`, `export_district_demand_geojson`, CLI `--export-maps`)
  - `config/policy.yaml`, `config/weights.yaml`, `evplan/recsys/schemas.py`, `evplan/recsys/__init__.py` (`demand_surface` & `demand_disaggregation_weights` configs + validators)
  - `docs/ASSUMPTIONS.md` (`D-01`–`D-05`), `docs/SCHEMA.md`, `docs/recsys_demand_v2_notes.md`
  - `data/quality/demand_map_metro_bangalore_2030.geojson`, `data/quality/demand_map_rural_barmer_2030.geojson`
  - `tests/db/test_recsys_phase2_demand_surface.py`
- **Open Issues / Limitations:**
  - `126 / 1,372` RTOs (`306,853` EVs) are unmapped (`is_unmapped = true`) and excluded from mapped district hex totals rather than guessed.
  - Growth multipliers apply uniformly across districts within each state; `demand_disaggregation_weights`, `OTHER` energy parameters, `public_charging_need_factor = 0.45`, `18.0 kWh/charge`, and toll fallback PCUs remain `UNVERIFIED`.

---

## 9. v2 Charger Site Recommendation Engine — Phase 3 (2026-12-16)
- **What Changed:** Built physical station kW supply extraction (`core.stations` + `core.charger_units`, dual-gun cabinet cap `S_j_kw = 466,579.9 kW` across `26,529` active stations; `403` HDV-capable stations), vectorized `scipy.spatial.cKDTree` Two-Step Floating Catchment Area (`E2SFCA`) accessibility (`evplan/recsys/access.py`) with `circuity_factor = 1.3` and separate distance-decay catchments (`urban_2w_3w` `3 km`, `urban_4w` `5 km`, `highway` `25 km`), plus MoP / PM E-DRIVE policy compliance checks (`urban_grid`, `highway_spacing`, `hdv_spacing`) and 36-state scorecard (`88.91 s` nationwide runtime).
- **Scale & Verification:** `core.gap_hex`: **`541,788` rows** across `2026`, `2027`, `2030`; `core.policy_gaps`: **`21,007` rows** (`urban_grid`: `15,950`, `highway_spacing`: `4,287`, `hdv_spacing`: `770`); `core.policy_compliance_scorecard`: **`36` States/UTs**; verified strict E2SFCA monotonicity (adding stations never decreases accessibility or increases `gap_score`) and synthetic gap detection.
- **Files Created / Updated:**
  - `db/migrations/versions/0017_core_supply_gaps_and_compliance.py` (`core.gap_hex`, `core.policy_gaps`, `core.policy_compliance_scorecard` with GIST + btree indexes)
  - `evplan/recsys/access.py` (`load_station_supply`, `compute_e2sfca_access`, `compute_policy_compliance`, `build_supply_gaps_and_compliance`, `decay_weight`, CLI entrypoint)
  - `config/policy.yaml` & `evplan/recsys/schemas.py` (`supply_conventions` & `e2sfca` configs + validators)
  - `docs/ASSUMPTIONS.md` (`S-01`–`S-05`), `docs/SCHEMA.md`, `docs/recsys_compliance_scorecard.md`
  - `tests/db/test_recsys_phase3_access_and_compliance.py`
- **Open Issues:**
  - Dual-gun cabinet kW capping (`S-01`), `circuity_factor = 1.3` (`S-03`), `kwh_per_kw_day_factor = 8.28`, E2SFCA catchment radii (`3/5/25 km`), and `urban_cluster_min_pop_km2 = 1,500` remain `UNVERIFIED`.
  - Corridor compliance evaluates continuous OSM `motorway`/`trunk` chains `>= 25 km`; `1.0 km` FY 2030 urban grid and `20.0 km` highway target are parameterized in `config/policy.yaml` alongside current `3.0 km` / `25.0 km` baseline checks.

---

## 10. v2 Charger Site Recommendation Engine — Phase 4 (2026-12-16)
- **What Changed:** Built the transparent, regionalized site scoring engine (`evplan/recsys/scoring.py`) replacing fixed uniform heuristics (`ux_service/analytics.py` left untouched). Computes 7 `[p2, p98]` percentile-clipped components per region type (`metro`, `urban`, `rural`, `highway`): `demand_served_potential`, `gap_relief`, `policy_gap_closed`, `traffic_exposure`, `dwell_suitability`, `grid_readiness` (M2 BEE upstream + SERC 11 kV upgrade cost), and `site_accessibility`, plus an optional leakage-free LightGBM `operator_prior` (`weight = 0.10 <= 0.15`) trained via 5-fold H3 res-4 spatial block CV (**ROC-AUC = `0.8075`**, **Brier = `0.1611`**, explicitly revealed operator preference only). Computed regional 60% AHP (`CR <= 0.0066 < 0.10`) + 40% Shannon entropy weights persisted into `config/weights.yaml` and documented in `docs/recsys_ahp_and_weights.md`. Preserved all `245,051` candidates per horizon in `core.site_scores` (`490,102` rows across `2027` & `2030`; `26,005` eligible, `219,046` flagged with `exclusion_reason`), each with top-3 plain-English `reason_codes`.
- **Files Created / Updated:**
  - `db/migrations/versions/0018_core_site_scores.py` (`core.site_scores` + regional/eligible indexes)
  - `evplan/recsys/scoring.py` (`build_site_scores`, `compute_ahp_weights`, `compute_entropy_weights`, `score_candidate_monotonic`, `_train_and_score_operator_prior`, CLI `--horizons`)
  - `config/policy.yaml`, `config/weights.yaml`, `evplan/recsys/schemas.py` (`scoring_v2`, `ahp_pairwise_matrices`, `region_scoring_weights` + unit-sum & `CR` validators)
  - `docs/ASSUMPTIONS.md` (`SC-01`–`SC-05`), `docs/SCHEMA.md`, `docs/recsys_ahp_and_weights.md`
  - `notebooks/recsys_v2_top50_state_plot.ipynb` (executed Top-50 Maharashtra 2030 visual map & ranking notebook)
  - `tests/db/test_recsys_phase4_scoring.py`
- **Open Issues:**
  - `grid_reachable <= 5,000 m` OSM substation filter excludes `196,956` rural/highway sites when OSM power extract is sparse (`OQ-005`); `region_scoring_weights` and `operator_prior` weight (`0.10`) remain `UNVERIFIED` priors.

---

## 11. v2 Charger Site Recommendation Engine — Phase 5 (2026-12-16)
- **What Changed:** Built Compliance-First + Efficiency Optimizer v2 (`evplan/recsys/optimizer_v2.py`) and exposed `run_state_placement_v2(...)` in `api/planner_engine.py` while keeping v1 `run_state_placement(...)` callable unchanged. Stage A closes `core.policy_gaps` using weighted greedy set cover (`urban_grid`) and exact 1D Dynamic Programming over chainage (`solve_corridor_chainage_dp` for `highway_spacing` & `hdv_spacing`), reporting uncovered remainders whenever budget or hard-filter candidate sparsity limits coverage. Stage B distributes state budget via `evplan.alloc_city.split_state` and runs `LazyGreedyPlacer` over real `core.demand_hex` & eligible `core.site_scores` (`exclusion_reason IS NULL`), pricing sites with `spare_kw`-first + BEE/SERC upgrade costs, enforcing `min_district_separation_m = 500 m`, aligning `AC_7_4` / `DC_30` / `DC_60` / `HD_DC_240` charger mixes to local demand segment shares, and persisting validated `RecommendedSite` rows idempotently into `core.recommendation_runs` + `core.recommendations`.
- **Live Verification (`Maharashtra`, ₹25 Cr, `2030`, `base`, seed `42`):** Completed in `26.922 s` (`< 60 s` SLA); spend `₹24,55,62,785` (`<= ₹25,00,00,000`); `115` selected sites (`72` Stage A compliance + `43` Stage B efficiency); closed `55 / 1,248` urban grid gaps and `248.85 km` highway spacing gaps; pilot `Mumbai Suburban` HiGHS MILP (`14` cands, `30` cells, `OPTIMAL`) vs `LazyGreedyPlacer` gap = `3.1767%` (`O1 = 3865.4139` vs `3742.6225`).
- **Files Created / Updated:**
  - `db/migrations/versions/0019_core_recommendations.py` (`core.recommendation_runs`, `core.recommendations` with GIST + lookup indexes)
  - `evplan/recsys/optimizer_v2.py` (`solve_urban_grid_set_cover`, `solve_corridor_chainage_dp`, `compare_greedy_vs_milp`, `estimate_station_financials`, `run_state_placement_v2`, CLI entrypoint)
  - `api/planner_engine.py` (`run_state_placement_v2` wrapper alongside intact v1 `run_state_placement`)
  - `config/policy.yaml` & `evplan/recsys/schemas.py` (`optimizer_v2` section & `OptimizerV2Config` validator)
  - `docs/ASSUMPTIONS.md` (`O-01`–`O-06`), `docs/SCHEMA.md`
  - `tests/db/test_recsys_phase5_optimizer_v2.py`
- **Open Issues:**
  - Compliance Stage A mix unit counts, `min_district_separation_m = 500 m`, `max_candidates_per_district = 40`, `max_cells_per_district = 120`, MILP pilot bounds, and `confidence` tier cutoffs (`O-01`–`O-06`) remain `UNVERIFIED` in `docs/ASSUMPTIONS.md`.
  - Rural/highway candidate exclusion from `grid_reachable <= 5,000 m` leaves long rural corridor spans unfillable under strict hard-filter enforcement until DISCOM feeder/substation data is added.

---

## 12. v2 Charger Site Recommendation Engine — Phase 6 (2026-12-16)
- **What Changed:** Built reproducible spatial-block validation, baseline benchmark, `v2` vs `v1` policy efficiency comparison, 3-district MILP optimality check, 200-draw Monte Carlo weight sensitivity, and 4-variant component ablation (`evplan/recsys/backtest.py`, CLI `python -m evplan.recsys.backtest --states MH,KA,UP`). All splits strictly hold out `20%` of `H3 res-4` station blocks per state (`dist_to_train_station_m >= 300 m`, train-only E2SFCA, train-only urban gaps, and train-only LightGBM prior to prevent spatial leakage).
- **Verified Results (`MH`, `KA`, `UP`, `horizon_year=2030`, runtime `292.49 s`):**
  - **Policy compliance per ₹ Crore (`v2` vs `v1` @ ₹25 Cr):** Urban grids closed `% / ₹ Cr`: **MH `0.1827` vs `0.0131` (14.0x)**, **KA `0.1625` vs `0.0722` (2.3x)**, **UP `0.1387` vs `0.0347` (4.0x)**; Highway corridor km closed `% / ₹ Cr`: **MH `0.2849` vs `0.1870`**, **KA `0.7248` vs `0.5737`**, **UP `0.7983` vs `0.3230` (2.5x)**.
  - **Pilot HiGHS MILP Optimality Gaps (3 districts, all `OPTIMAL`):** `Mumbai Suburban` (`MH`) = **`3.18%`**, `Bangalore Rural` (`KA`) = **`6.39%`**, `Aligarh` (`UP`) = **`9.56%`**.
  - **200-Draw Monte Carlo Weight Sensitivity (`±20%`):** Mean Top-20 rank retention = **`93.30%`** (`MH`), **`92.17%`** (`KA`), **`92.05%`** (`UP`).
  - **Spatial-Block Hit Rate & Recall (`<= 1 km`):** `MH`: `v2 = 5.47%` hit (`8.42%` recall vs `2.32%` `ux_service`); `UP`: `v2 = 6.84%` hit (`6.29%` recall vs `1.48%` `ux_service`); `KA`: `20%` H3-4 block split included Bengaluru cluster (`3,089` held-out stations), yielding `72.64%` (`v2`) vs `87.31%` (`ux_service` without 500 m spacing or outer-district compliance spread).
  - **Ablation:** Removing Stage A (`no_compliance_stage`) reduced train-split urban gaps closed in every state (`126->121` MH, `186->183` KA, `276->234` UP).
- **Files Created / Updated:**
  - `evplan/recsys/backtest.py`, `config/policy.yaml` (`backtest` section), `evplan/recsys/schemas.py` (`BacktestConfig`), `docs/ASSUMPTIONS.md` (`B-01`–`B-04`), `docs/validation_report.md`
  - `results/backtest_summary.json`, `results/backtest_metrics.csv`, `results/policy_compliance_v2_vs_v1.csv`, `results/milp_pilot_gaps.csv`, `results/sensitivity_summary.csv`, `results/sensitivity_draws.csv`, `results/ablation_metrics.csv`, `results/chart1_hit_rate_bars.png`, `results/chart2_compliance_per_rupee.png`, `results/chart3_rank_stability.png`
  - `tests/db/test_recsys_phase6_backtest.py`
- **Open Issues:**
  - Hit rates against active `core.stations` measure **spatial plausibility**, not true kWh utilization/occupancy (`B-02`); DISCOM feeder integration remains needed for rural `grid_reachable` coverage.

---

## 13. v2 Charger Site Recommendation Engine — Phase 7 (2026-12-16)
- **What Changed:** Integrated RecSys v2 into the production FastAPI routers, allocation/worker/completion lifecycle, offline DPR PDF + CSV/GeoJSON/DPR exports, and React MapLibre UX Control Room (`web/src/ux/`).
- **FastAPI Endpoints (`api/routers.py`, `api/schemas.py`, `api/services.py`, `evplan/recsys/service_helpers.py`):**
  - `POST /recommend/run` (state, budget, horizon, scenario -> executes `run_state_placement_v2`, returns `run_id` & run summary)
  - `GET /recommend/{run_id}` (returns ordered `list[RecommendedSite]`)
  - `GET /recommend/{run_id}/export?fmt=csv|geojson|dpr` (returns DPR-ready records with offline reverse-geocoded `address_text`, `charger_mix`, `kw_total`, `grid_connection_tier`, `estimated_capex_inr`, `expected_demand_served_kwh_day`, and `policy_justification`)
  - `GET /gaps/{state}` (returns `demand_hexes`, `gap_hexes`, and `policy_gaps` GeoJSON layers)
  - `GET /compliance/{state}` (returns `core.policy_compliance_scorecard` + latest run reference)
- **Allocation, Worker & Supply Cache Hooks:**
  - MHI central allocations (`pipeline/worker.py:_handle_shortlist_sites` and `evplan/recsys/ux_hooks.py:dispatch_v2_runs_for_allocations`) trigger v2 site shortlisting, push shortlists into `app.sites` / UX `SiteTracking`, and enqueue `generate_dpr` PDFs (`pipeline/dpr.py` extended to join `core.candidate_sites_v2` and embed offline address, expected demand, and policy justification).
  - Marking a site completed (`api/services.py:update_site_status` and `evplan/recsys/ux_hooks.py:sync_completed_ux_site_to_core_stations`) updates `core.stations` (`completed_new`, `nodal_officer`) and calls `invalidate_supply_cache(state_id)`; `optimizer_v2.py` excludes any candidate within `min_gap_to_existing_m` (`300 m`) of `cached_supply` on the next run.
- **UX Control Room Map Layers (`web/src/ux/pages/ControlRoom.tsx`, `web/src/ux/components/ControlRoomMap.tsx`, `web/src/ux/api.ts`, `web/vite.config.ts`):**
  - Added toggleable MapLibre layers for `Demand Hexes (H3-8)`, `Gap Hexes (E2SFCA)`, red `Policy Gaps`, and emerald `Recommended Sites v2` with an interactive click popup displaying rank, score, confidence, `reason_codes`, `charger_mix` (`kW`), estimated capex, `grid_tier`, and explicit `needs_manual_check` badge.
- **Files Created / Updated:** `evplan/recsys/service_helpers.py`, `evplan/recsys/ux_hooks.py`, `evplan/recsys/optimizer_v2.py`, `api/schemas.py`, `api/services.py`, `api/routers.py`, `pipeline/worker.py`, `pipeline/dpr.py`, `ux_service/app.py`, `web/src/ux/api.ts`, `web/src/ux/components/ControlRoomMap.tsx`, `web/src/ux/pages/ControlRoom.tsx`, `web/vite.config.ts`, `tests/db/test_recsys_phase7_api_and_e2e.py`.
- **Open Issues:** Offline reverse geocoding uses local PostGIS `core.stations.address_text` / `city_village` proximity (`<= 8 km`) + district/state boundaries (`OSM` street-level house-number offline gazetteer not bundled).

---

## 14. v2 Charger Site Recommendation Engine — Phase 8 (2026-12-16)
- **What Changed:** Authored complete RecSys v2 technical methodology, policy & benchmark register verification, nodal-officer SOP, 3-minute live judge demo script, and full `UNVERIFIED` assumptions inventory in `docs/methodology_recsys.md` directly from code, configs, `results/*`, and `docs/ASSUMPTIONS.md`.
- **Files Created / Updated:** `docs/methodology_recsys.md`, `context.md`.
- **Open Issues:** All remaining `UNVERIFIED` items (`A-01..A-18`, `R-03..R-09`, `C-08`, `V2-01..V2-06`, `D-01..D-05`, `S-01..S-05`, `SC-01..SC-05`, `O-01..O-06`, `B-01..B-04`) are catalogued in Section 13 of `docs/methodology_recsys.md` pending field DISCOM feeder & charger telemetry verification.

---

## 15. RecSys v2 StateWorkspace Wiring, Zero-Disparity Proposal & Spatial Anti-Clustering (2026-12-16)
- **What Changed:**
  - Built `evplan/recsys/proposal_v2.py` (`build_zero_disparity_proposal`) so pre-sanction State Proposals solve 100% of reachable `urban_grid`, `highway_spacing`, and `hdv_spacing` gaps + E2SFCA district capacity deficit directly over `core.candidate_sites_v2` (strictly clipped to `core.districts.state_id` so adjacent-state POIs cannot leak in), eliminating synthetic `HUB01` centroids and `<75m` stacks.
  - Upgraded `evplan/recsys/optimizer_v2.py` and `config/policy.yaml` (`min_district_separation_m: 1200.0`, `min_corridor_separation_m: 10000.0`, `max_sites_per_h3_r8: 1`, `stage_a_budget_share_cap: 0.60`, `district_min_budget_share: 0.025`, `district_max_budget_share: 0.22`) with spatial candidate diversity pre-selection and district equity budget rebalancing (`_rebalance_district_budgets`).
  - Wired `ux_service/analytics.py` (`state_ranked_plan_options`, `get_chargers_geojson` with live DB district names `"d"`, `get_policy_gaps_geojson`) and `ux_service/app.py` (`GET /ux/layers/policy-gaps`) to RecSys v2.
  - Upgraded `web/src/ux/components/WorkspaceDistrictMap.tsx` and `web/src/ux/pages/StateWorkspace.tsx` with pre-sanction 0%-disparity proposal pins, MapLibre clustering & cyan ring icons for `ws-chargers`, non-overlapping hollow amber diamonds for `ws-candidates`, emerald hero pins for `ws-recommended`, toggleable red `ws-policy-gaps`, strict district isolation when `focusedDistrict` is selected, and live-count SVG legend pills.
- **Files Created / Updated:** `config/policy.yaml`, `evplan/recsys/schemas.py`, `evplan/recsys/optimizer_v2.py`, `evplan/recsys/proposal_v2.py`, `ux_service/analytics.py`, `ux_service/app.py`, `web/src/ux/types.ts`, `web/src/ux/api.ts`, `web/src/ux/components/WorkspaceDistrictMap.tsx`, `web/src/ux/pages/StateWorkspace.tsx`, `docs/ASSUMPTIONS.md`, `tests/db/test_recsys_anti_clustering_and_ux.py`.
- **Open Issues:** Items `OPT-01..OPT-05` in `docs/ASSUMPTIONS.md` remain `UNVERIFIED` planning policy priors subject to nodal officer & MHI tuning.

---

## 16. RecSys v2 Nationwide Candidate Unlock, H3-7 Macro-Zone Dispersion & Charger Map Visibility Fix (2026-12-16)
- **What Changed:**
  - **Nationwide Candidate Unlock (`evplan/recsys/scoring.py`, `core.site_scores`, `OPT-06`):** Stopped excluding road-adjacent, land-valid candidates solely because OSM HV substations sit `>5 km` away (`GRID_UNREACHABLE`); refreshed `core.site_scores` (`490,102` scored rows across `2027`/`2030`) boosting eligible candidates from `26,005` to `123,060` across all 36 States/UTs while keeping `LAND_TYPE_RESTRICTED`, `TOO_FAR_FROM_ROAD`, and `NEAR_EXISTING_STATION` exclusions strict. Added `feeder_tap_cap_km: 3.0` (`config/policy.yaml`, `evplan/recsys/schemas.py`, `docs/ASSUMPTIONS.md` `OPT-06`) and flagged `!grid_reachable` sites with `needs_manual_check=True` in both `optimizer_v2.py` and `proposal_v2.py`.
  - **All-States Spatial Dispersion (`evplan/recsys/optimizer_v2.py`, `evplan/recsys/proposal_v2.py`, `config/policy.yaml`):** Removed the `len(active) < 5` bypass in `_rebalance_district_budgets` (fixing small `<5`-district states like Goa); added `H3` resolution-7 macro-zone stratified round-robin sampling (`_select_spatially_stratified_cells`, `_select_spatially_diverse_candidates`, and `proposal_v2.py`), adaptive intra-district target spacing (`_compute_district_target_sep_m` up to `6000.0 m` with `max_sites_per_h3_r7: 1`), and tuned Stage B bounds (`max_candidates_per_district: 60`, `max_cells_per_district: 120`).
  - **Existing Charger Map Visibility (`web/src/ux/components/WorkspaceDistrictMap.tsx`):** Replaced broken `ws-chargers` clustering expressions with unclustered high-contrast sky-cyan dots (`ws-chargers-glow` `#0EA5E9` / `ws-chargers-dots` `#38BDF8`), added `focusedBbox` spatial filtering in `scopedChargersGeo` to remove neighbor-district bleed, and added eager `map.isStyleLoaded()` + `style.load` initialization so overlays paint immediately on load.
  - **Verification:** `npm run build` passed (`tsc -b && vite build`); added multi-state dispersion assertions for `GA` and `MH` in `tests/db/test_recsys_anti_clustering_and_ux.py`; all 21 targeted RecSys v2 + UX tests passed (`tests/unit/test_recsys_schemas.py`, `tests/db/test_recsys_phase4_scoring.py`, `tests/db/test_recsys_phase5_optimizer_v2.py`, `tests/db/test_recsys_anti_clustering_and_ux.py`, `tests/ux/test_ux_service.py`; pre-existing `tests/unit/test_no_hardcoding.py` fails on pre-existing RecSys literals outside this change); verified live map renders in headless Playwright for `GA` statewide, `North Goa` focused (`96` cyan chargers + `207` amber candidates + `7` well-spaced emerald pins), and `KL` (`108` auto-picked emerald pins across districts).
- **Files Updated:** `config/policy.yaml`, `evplan/recsys/schemas.py`, `evplan/recsys/scoring.py`, `evplan/recsys/optimizer_v2.py`, `evplan/recsys/proposal_v2.py`, `web/src/ux/components/WorkspaceDistrictMap.tsx`, `docs/ASSUMPTIONS.md`, `tests/db/test_recsys_anti_clustering_and_ux.py`, `context.md`, `process.md`.
- **Open Issues:** Items `OPT-01..OPT-06` in `docs/ASSUMPTIONS.md` remain `UNVERIFIED`; any pre-existing state plans previously confirmed under the old engine in `ux.sqlite` (e.g. `KL`) need clicking `Auto-Pick Top Sites` -> `Update Plan` in the UI (or a fresh proposal/allocation cycle) to overwrite legacy IDs.
