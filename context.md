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
