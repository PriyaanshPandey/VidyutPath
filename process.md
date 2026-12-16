# `process.md` — Phase Execution Log

## RecSys v2 Spatial Dispersion & Map Visibility Fix (All 36 States)
**Status:** Complete & Verified (`2026-12-16`)

### What Was Done
- Diagnosed and eliminated nationwide rural/interior candidate starvation in `evplan/recsys/scoring.py` (eligible candidates expanded `4.7×` from `26,005` to `123,060` across `490,102` `core.site_scores` rows; `!grid_reachable` sites now remain eligible with bounded `feeder_tap_cap_km: 3.0` (`OPT-06`) and `needs_manual_check=True`).
- Extended cross-district budget equity (`_rebalance_district_budgets`) to `<5`-district states (such as Goa), introduced `H3` resolution-7 macro-zone round-robin sampling (`optimizer_v2.py` & `proposal_v2.py`), and added adaptive intra-district minimum separation (`_compute_district_target_sep_m` scaling up to `6000.0 m`).
- Fixed `ws-chargers` visibility in `web/src/ux/components/WorkspaceDistrictMap.tsx` (unclustered sky-cyan dots, `focusedBbox` clipping when a district is selected, eager `style.load` initialization) and verified `npm run build` (`vite build` exit 0), 21/21 RecSys v2 + UX pytest checks (including Kerala, Goa, and Maharashtra invariants), and Playwright screenshots (`Goa`, `North Goa`, `Kerala`).

---

## Phase 9 — Hardening, Data Quality Dashboard, Performance & Demo Prep
**Status:** Complete & Verified

### What Was Done
- Added EV reconciliation metrics (`total_rtos`, `mapped_rtos`, `unmapped_rtos`, `states_over_5pct_gap`, `worst_10_gaps`) into `pipeline/quality/report.py`, exposed `GET /data/quality/dashboard?format=json|html` via `api/services.py` and `api/routers.py`, and wired the live dashboard into the React UI `audit` tab (`web/src/App.tsx`; verified via `npm run build`).
- Added Alembic migration `0014_phase9_performance_indexes` (functional GIST index on `(core.stations.geom::geometry)`, composite btree & case-insensitive `lower(...)` indexes, traffic partial indexes, plus pre-simplified `geom_map` columns with GIST indexes on `core.states` and `core.districts`), and updated `api/v1_db.py` and `evplan/api/app.py` (added `bbox` support on `GET /v1/map/chargers`).
- Created tiny fixture `tests/fixtures/tiny_chargers.csv` and Phase 9 verification suite `tests/db/test_phase9_hardening_and_fixtures.py` (fixture E2E idempotency, dashboard JSON/HTML, `< 50 ms` `EXPLAIN ANALYZE` query latency, `bbox` filtering).
- Added one-command demo bootstrap (`scripts/demo.ps1`, `scripts/demo.sh`, `Makefile` `demo` & `api` targets) and verified `.\scripts\demo.ps1 -NoServer` end-to-end.
- Updated documentation: `README.md` (clean setup + Mermaid architecture diagram), `docs/DATA_SOURCES.md` (added Section 9 source registry & update cadence matrix alongside ODbL attribution), `docs/ASSUMPTIONS_AND_LIMITS.md`, `docs/DEMO_SCRIPT.md`, and `docs/SCHEMA.md`.
- Executed backup + restore verification: generated `pg_dump` via `.\scripts\backup_db.ps1` (`18,531,630` bytes), restored into a fresh `postgis/postgis:16-3.4` container on port `5439`, passed `test_postgis_smoke.py`, and confirmed restored row counts (`36` states, `735` districts, `26,529` stations, `28,485` units, `1,372` RTOs, `7,278` candidates, `6,036` grid assets, `879` toll plazas, `4` users, `2` proposals).
- Verified `ruff check`, `ruff format --check` (`81` files), `mypy` (`76` files), and `pytest` (`136 passed` across DB, unit, math, budget, E2E, fixture, RLS security, workflow, and performance suites; `68%` coverage across `api`, `pipeline`, `db`).

### `[MANUAL]` Next Step
- Do a 3-minute dry run of `docs/DEMO_SCRIPT.md` with a teammate and note anything confusing; optionally review `core.vehicle_class_map` (`verified=false`) and `data_lake/reference/district_alias_review.csv`.

---

## Phase 8 — End-to-End Workflow, Worker Jobs, DPRs & Auto-Update
**Status:** Complete & Verified

### What Was Done
- Added Alembic migration `0013_phase8_workflow_and_dprs` adding site planning columns (`district_id`, `site_name`, `estimated_cost_inr`, `planned_config`, `reasoning_scores`), `allocation_id`/`format` on `app.dprs`, `core.state_benefit_curves`, and `urjax_app` permissions.
- Implemented `api/planner_engine.py` driving DB-backed state proposal generation (`POST /proposals/generate` + auto-generate on `POST /proposals`), `shortlist_sites`, and `recompute_state` benefit curves via real `evplan` demand/placement functions.
- Updated `POST /mhi/allocations` so allocation creation, proposal `'accepted'` status update, `app.jobs(job_type='shortlist_sites')` enqueueing, and `app.audit_log` run in one atomic transaction.
- Built `pipeline/worker.py` (`SELECT ... FOR UPDATE SKIP LOCKED` polling worker) and `pipeline/dpr.py` (ReportLab tender PDF DPRs strictly from DB values saved to `data_lake/dprs/` and indexed in `app.dprs`).
- Updated `PATCH /sites/{id}/status` (`state` role only, own state only, strict single-step `shortlisted -> approved -> under_construction -> completed`, idempotent re-completion) registering `source='nodal_officer'`, `status='completed_new'` stations with pipeline `deterministic_station_id` hash, units, audit log, and `recompute_state` job; plus `<= 50 m` merge into existing `nodal_officer` stations in `pipeline/load/chargers.py` upgrading status to `'active'`.
- Documented frontend JSON contracts in `docs/API_FLOW.md` and wired `web/src/api/workflow.ts`, `web/src/components/WorkflowPanel.tsx`, `web/vite.config.ts`, and `web/src/App.tsx`.

### What Is Pending (Next Phases)
- Optional admin dashboard UI for entering official external API connection URLs dynamically once portal endpoints are approved.

---

## Phase 7 — FastAPI Backend Connected to PostgreSQL + Auth + RLS
**Status:** Complete & Verified

### What Was Done
- Audited all existing `/v1/...` routes in `evplan/api/app.py` and `evplan/api/service.py` and switched them to read PostgreSQL (`api/v1_db.py`) for health, data quality, stations, districts, accessibility, IHMCL traffic, gaps, and forecasts while preserving exact response JSON shapes (`evplan/api/service.py` fallback kept only for `SYNTH` tier).
- Added Alembic migration `0012_phase7_rls_and_auth` adding user metadata (`full_name`, `is_active`, `created_at`), `updated_at` on `app.proposals`, non-superuser `urjax_app` role, and PostgreSQL `FORCE ROW LEVEL SECURITY` policies on `app.proposals`, `app.allocations`, and `app.sites` driven by `SET LOCAL ROLE urjax_app` and `app.current_role` / `app.current_state_id`.
- Implemented bcrypt + PyJWT access/refresh authentication (`api/auth.py`, `api/deps.py`), Pydantic v2 schemas (`api/schemas.py`), service-layer RBAC + `app.audit_log` writes (`api/services.py`, `api/db.py`), and REST endpoints (`api/routers.py`, unified in `api/app.py` and `evplan/api/app.py` with OpenAPI at `/docs`): `/auth/login`, `/auth/refresh`, `/admin/users`, `/stations`, `/stations/{id}`, `/ev/summary`, `/proposals`, `/proposals/{id}/submit`, `/mhi/proposals`, `/mhi/budget-pool`, `/mhi/allocations`, `/state/allocation`, `/sites`, `/sites/{id}/status`, and `/data/quality`.
- Added idempotent demo seed script `db/seeds/seed_demo_users.py` reading passwords from `.env` (`DEMO_*_PASSWORD`).
- Verified cross-state isolation (API + direct SQL RLS), MHI read-all / cannot-edit-draft enforcement, full allocation/site completion audit trail, `/docs` Swagger UI, and `/v1/...` response-shape snapshot checks.

### What Is Pending (Next Phases)
- Phase 8+: Wire React frontend (`web/`) to Phase 7 JWT auth + `/proposals`, `/mhi/*`, `/state/*`, and admin API connection URL settings page.

---

## Phase 6 — Orchestration, Scheduled Refresh & Inactive Station Detection
**Status:** Complete & Verified

### What Was Done
- Added Alembic migration `0011_phase6_orchestration` adding `dry_run`, `since_date`, `counts`, and `error` on `core.pipeline_runs` plus `report_path` on `core.data_quality_runs`.
- Implemented unified CLI & orchestrator in `pipeline/run.py`: subcommands `chargers`, `ev` (and `vahan` alias), `traffic`, `derived`, `refresh-mvs`, `dq-report`, and `all`, with `--dry-run`, `--since`, and `--force-missing-check`.
- Implemented source registry (`pipeline/sources.yaml` + `pipeline/sources.py`) with automatic `data_lake/inbox/` pickup for `manual_upload` portals (VAHAN, chargers, IHMCL) and documented robots/ToS policies in `docs/DATA_SOURCES.md`.
- Updated `pipeline/load/chargers.py` (`apply_missing_station_refresh`) for inactive detection: 1–2 misses stay `'active'`, 3 misses -> `'potentially_inactive'`, 6 misses -> `'inactive'`, never deleting rows, resetting to `'active'` when seen again, and keeping `source = 'nodal_officer'` exempt until verified by a later source.
- Implemented `pipeline/quality/report.py` generating `core.data_quality_runs` rows and `data/quality/latest_data_quality_report.json` (null rates, quarantine counts by reason, dedupe merges, station status/change counts, source freshness) + `get_latest_data_quality_report_path()`.
- Added PostgreSQL advisory locking + stale-run crash cleanup (`pipeline/locks.py`), APScheduler daemon (`pipeline/scheduler.py` + `scheduler` service in `docker-compose.yml`), GitHub Actions workflow (`.github/workflows/refresh.yml`), and 7-copy rolling `pg_dump` backups (`pipeline/backup.py`, `scripts/backup_db.ps1`, `scripts/backup_db.sh`).

### What Is Pending (Next Phases)
- User confirmed local Docker Compose `scheduler` (`urjax-scheduler`) as the active scheduler; `pipeline/sources.yaml` keeps `url: null` for now.
- Phase 7+: FastAPI endpoints reading `core.*`, planner MVs, `get_latest_data_quality_report_path()`, plus DB-backed source configuration so admins can enter official **API connection URLs** directly from the frontend dashboard (while any custom scrapers live in `pipeline/` code).

---

## Phase 5 — Load Derived Layers & Planner Materialized Views
**Status:** Complete & Verified

### What Was Done
- Added Alembic migration `0010_phase5_derived_layers` adding candidate metadata (`site_name`, `osm_id`, `bays_max`), `core.forecast_history`, `core.forecast_state_monthly`, materialized views `core.mv_station_capacity_by_district` (`681` rows) and `core.mv_ev_per_charger_by_district` (`3,435` rows) with plain-column unique indexes (`district_key`) for concurrent refresh, and `core.refresh_planner_mvs()`.
- Implemented `pipeline/load/derived.py` (`python -m pipeline.run derived`):
  - `core.candidate_sites`: `7,278` rows from `data/snapshots/real_india_candidates.parquet` (`0` skipped), all resolved spatially to `state_id`/`district_id` (`7,278` / `7,278`).
  - `core.grid_assets`: filtered `6,038` assets (`263` substations, `5,752` transformers, `23` plants) out of `1,718,569` rows in `Electricity-Data/Points/india_electricity_final.csv`; all `6,038` passed India bbox validation (`0` quarantined); `2` pairs were exact `(asset_type, round(lat, 5), round(lon, 5), name)` transformer duplicates (`(16.50785, 80.72022)` and `(15.59081, 73.81048)`), leaving `6,036` unique deterministic rows in `core.grid_assets`. Left `Electricity-Data/Lines/india_transmission_lines.geojson` (129 MB) on disk with a TODO note (not read at runtime).
  - `core.forecast_state`, `core.forecast_state_monthly`, `core.forecast_history`: loaded `4,255` forecast rows (`1,080` annual 36-state rows + `12,765` monthly rows across 36 states + `All India`) and `4,936` history rows from `forecast_engine/artifacts/`.
- Implemented `pipeline/enrich_candidates.py` to recompute spatial state/district joins, PostGIS `<->` KNN nearest grid asset & toll plaza distances/proxies, and `rasterio` samples from on-disk WorldPop (`ind_pd_2020_1km.tif`) and VIIRS (`india_viirs_ntl_500m.tif`) rasters.
- Implemented `pipeline/refresh/mvs.py` (`python -m pipeline.run refresh-mvs`).
- Verified idempotency (`python -m pipeline.run derived` twice), `< 100 ms` `EXPLAIN ANALYZE` district spatial queries (`0.516 ms` candidates, `0.196 ms` grid assets, `22.317 ms` stations within 10 km), `enrich_candidates`, and `tests/db/test_phase5_derived_layers.py`.

### What Is Pending (Next Phases)
- Phase 6+: Build FastAPI endpoints reading from `core.*` tables and planner materialized views (`api/`), replacing snapshot/parquet file reads in `evplan/api/`.
- Carryover `[MANUAL]` items from earlier phases: review `core.vehicle_class_map` (`verified=false`), `district_alias_review.csv`, and unmapped RTO policy.

---

## Data Sync Check (`EV-Population/vahan/raw/`) + 12-Month IHMCL Traffic Pipeline
**Status:** Complete & Verified

### What Was Done
- **Verified `EV-Population/vahan/raw/` vs Unified CSVs:** Row-by-row comparison across all `1,372` RTOs (`total_bov = 6,429,726` in `ev_rto_bov_master.csv` and all `2014..2026` yearly columns in `ev_rto_bov_yearly.csv` using `andhra_pradesh_rto_bov_yearly_2014_2026.csv` and `gujarat_rto_bov_yearly_2014_2026.csv`) confirmed **0 differences** in counts (`rto_name` casing differs only because unified CSVs are title-cased).
- **Fixed `config/data_sources.yaml`:** Updated `traffic_csv` to `"Trafic data/ihmcl_monthly/ihmcl_jan_2026_matched_traffic.csv"` after `ihmcl_jan_2026_matched_traffic.csv` was moved into `Trafic data/ihmcl_monthly/` alongside the other 11 months.
- **Built & Ran 12-Month Traffic ETL:** Added migration `0009_traffic_scope_and_metadata`, `pipeline/extract/traffic.py`, `pipeline/transform/traffic.py`, `pipeline/load/traffic.py`, and `python -m pipeline.run traffic`. Loaded all `12` CSVs (`11,145` raw rows -> `8,763` valid + `2,382` `COORDS_MISSING` quarantined -> `879` toll plazas + `8,761` monthly rows with `data_scope` `'FULL_TRAFFIC'`/`'ANNUAL_PASS'` and `is_half_month` for Aug 2025). Verified idempotent re-run (`skipped = true`).

---

## Phase 4 — EV Registrations (VAHAN) Pipeline
**Status:** Complete & Verified (awaiting `[MANUAL]` review of `core.vehicle_class_map` & unmapped remainder policy)

### What Was Done
- Added migration `0008_phase4_vahan_updates`: `UNIQUE (state_id, rto_code)` on `core.rto`, `is_partial` flag on yearly registrations (`y2026` marked `is_partial = true`), and `core.v_ev_by_district` view (confident RTOs + `'unmapped'` remainder row per state).
- Implemented `pipeline/extract/vahan.py`, `pipeline/transform/vahan.py`, `pipeline/load/vahan.py`, and `python -m pipeline.run vahan` covering F1 (`ev_rto_bov_yearly.csv`), F2 (`ev_rto_bov_master.csv`), F3 (`ev_state_totals.csv` incl. hyphenated `2-3N`/`2-3T`), and F4 (`rto_district_mapping.csv`).
- Loaded `1,372` RTOs into `core.rto` (`1,246` mapped to `district_id`; `126` kept `NULL` = `8` `low`-confidence + `118` unresolved `high`/`medium` district spellings pending `district_alias_approved.csv`), `17,836` yearly rows, `6,860` category rows (`6,429,726` total BOVs), and `684` state-class rows.
- Ran reconciliation checks (`core.data_quality_runs` + `docs/ev_reconciliation.md`): `0` F2 category-sum mismatches, `0` F1 2014–2026 sum mismatches, `53,694` pre-2014 BOVs across `905` RTOs (`cumulative_total_bov - sum_2014_2026`), `0` state gaps >5% between F2 RTO sums and F3 state totals, and `0` cross-file RTO mismatches.
- Verified idempotent re-run (`skipped = true`) and wrote `tests/db/test_phase4_vahan_pipeline.py`.

### What Is Pending (Next Phases)
- `[MANUAL]` Review all 19 rows in `core.vehicle_class_map` (`verified = false`) and set `verified = true`; decide treatment of the `126` unmapped RTOs (`unmapped` remainder in `core.v_ev_by_district`).
- Phase 5+: Ingest remaining datasets (IHMCL traffic, grid assets, candidates, forecasts) and build DB-backed APIs.

### Known Issues / Notes
- `118` `high`/`medium` RTOs remain `district_id = NULL` until `data_lake/reference/district_alias_approved.csv` is imported and Phase 4 is re-run.
- All 19 `core.vehicle_class_map` rows remain `verified = false`.

---

## Phase 3 — Charger Pipeline (`extract -> raw -> transform -> dedupe -> validate -> load`)
**Status:** Complete & Verified

### What Was Done
- Profiled `EV-Charger/india_ev_charging_raw.csv` (`39,641` rows, `8,428` exact duplicates, `117` out-of-bbox coords, `19` connector strings, `26` connector rating patterns incl. `+`-delimited combos) into `docs/charger_profile.md` before building the transformer.
- Added migration `0007_phase3_charger_pipeline` (`staging.stations_clean`, `staging.dedupe_audit`, `core.pipeline_runs`, and `source`/`batch_id` on `core.charger_units`).
- Implemented idempotent SHA-256 gated raw loader (`pipeline/extract/chargers.py`), transformer (`pipeline/transform/chargers.py`), Pandera + business-rule validator (`pipeline/validate/chargers.py`), H3-8 spatial + fuzzy deduper (`pipeline/dedupe/chargers.py`), core upserter (`pipeline/load/chargers.py`), and CLI orchestration (`python -m pipeline.run chargers --file ...`).
- Ran full real dataset twice:
  - Run 1: `39,641` raw -> `224` quarantined (`104` `COORDS_LAT_EQUALS_LON`, `93` `STATE_POLYGON_MISMATCH`, `14` `COORDS_OUTSIDE_INDIA_POLYGON`, `12` `COORDS_OUTSIDE_INDIA_BBOX`, `1` `COORDS_NON_NUMERIC`) -> `39,417` passing (`37,868` valid + `1,549` warning) -> `26,529` deduplicated stations (`12,888` merges) & `28,485` distinct charger unit configs (`263` combo connector ratings preserved in `raw_text_rating` with scalar `connector_rating_kw = NULL`).
  - Run 2 (same file): `skipped = True`, zero rows changed.
- Wrote `tests/db/test_phase3_charger_pipeline.py` verifying parsing rules, swap detection, synthetic merge vs different-operator non-merge, quarantine rules, idempotency, and modified-file delta updates (3 changed, 2 added, 1 removed).

### What Is Pending (Next Phases)
- `[MANUAL]` Review `docs/charger_profile.md` and top quarantine reasons (`93` `STATE_POLYGON_MISMATCH` border stations, `263` multi-valued combo connector ratings, `14` `> 5 km` outside-polygon coastal/border points) and confirm policies.
- Phase 4+: Ingest VAHAN registrations, traffic, grid assets, candidates, and forecasts into `raw -> staging -> core`.

### Known Issues / Notes
- `26,529` stations / `28,485` units vs earlier pipeline's `26,703` / `39,524`: gap is fully explained by `107` extra quarantined rows (`93` state-polygon mismatches + `14` >5 km off-polygon coordinates), `< 2 m` exact-point same-operator merges, and union-deduplication of `8,428` duplicate raw rows + identical station unit specs.

---

## Phase 2 — States, Districts, Boundaries, Name Normalisation
**Status:** Complete & Verified (awaiting optional manual review of `district_alias_review.csv`)

### What Was Done
- Added Alembic migration `0006_name_aliases_state_scope` so `core.name_aliases` scopes district aliases by `state_id` and handles identically named districts in different states (`Aurangabad`, `Bilaspur`, `Hamirpur`, `Bijapur`, `Balrampur`, `Pratapgarh`, `Raigarh`).
- Copied full-resolution `india_states.geojson` and `india_districts.geojson` into `data_lake/reference/` (LFS-tracked in `.gitattributes`) and loaded 36 states + 735 districts into `core.states` / `core.districts` using `ST_SimplifyPreserveTopology(..., 0.001)` + `ST_MakeValid` (0 invalid geometries, SRID 4326).
- Built `pipeline/transform/name_normaliser.py` (`normalise_name()` handling lowercase, punctuation/whitespace, `&`/`and`, abbreviations, noise words, and transliteration/historical variants).
- Populated `core.name_aliases` with `245` manual state alias entries (`source='manual'`) and `1,762` exact/`rapidfuzz >= 95` district aliases from boundaries, `rto_district_mapping.csv`, and `india_ev_charging_raw.csv`.
- Generated `data_lake/reference/district_alias_review.csv` with **148** `< 95` `token_set_ratio` district suggestions (none auto-accepted) plus `import_approved_district_aliases()` for `district_alias_approved.csv`.
- Implemented `resolve_state(text)`, `resolve_district(text, state_id)`, `resolve_state_from_point(lat, lon)` (`ST_Contains`), and `resolve_district_from_point(lat, lon)` in `pipeline/transform/admin_resolver.py`.
- Verified with `pytest -q tests/db` (**64 passed** including 30+ tricky state/district/fuzzy/spatial cases), `ruff`, and `mypy`.

### What Is Pending (Next Phases)
- `[MANUAL]` Review `data_lake/reference/district_alias_review.csv` (148 suggestions), place approved rows in `data_lake/reference/district_alias_approved.csv`, and run `python -m pipeline.run --import-approved-aliases`.
- Phase 3+: Implement raw->staging->core ingestion for chargers, VAHAN registrations, traffic, fuel pumps, grid assets, candidates, and forecasts.

### Known Issues / Notes
- 148 district names (mostly newly carved districts in Andhra Pradesh, Assam, Chhattisgarh, etc., or spelling variants `< 95` `token_set_ratio`) remain unmapped in `district_alias_review.csv` awaiting human confirmation.

---

## Phase 1 — Database Schema (`raw`, `staging`, `core`, `app`)
**Status:** Complete & Verified

### What Was Done
- Added 4 layer-by-layer Alembic migrations:
  - `0002_raw_layer`: `raw.ingest_batches` (`UNIQUE (source_name, file_hash)`) + raw TEXT tables for chargers, all 4 VAHAN files, IHMCL traffic, fuel pumps, derived electricity points, and state forecasts.
  - `0003_staging_layer`: `staging.quarantine` + cleaned staging tables with `validation_status` and GIST spatial indexes.
  - `0004_core_layer`: `core.*` tables (`states`, `districts`, `name_aliases`, `operators`, `stations`, `charger_units`, `station_source_links`, `rto`, `ev_registrations_*`, `vehicle_class_map`, `candidate_sites`, `grid_assets`, `toll_plazas`, `toll_traffic_monthly`, `forecast_state`, `data_quality_runs`) with GIST indexes on all `geom` columns, btree indexes on `state_id`/`district_id`/`status`, and GIN trigram indexes on `core.stations.name_normalised` and `core.operators.name_canonical`.
  - `0005_app_layer`: `app.*` tables (`users`, `proposals`, `budget_pools`, `allocations`, `sites`, `dprs`, `jobs`, `audit_log`) with GIST, btree, and FK constraints.
- Added idempotent seed script `db/seeds/seed_vehicle_class_map.py` seeding all 19 VAHAN class codes (`ev_state_totals.csv`) with `verified=false`, and logged all 19 guesses in `docs/OPEN_QUESTIONS.md` (`OQ-101`–`OQ-119`).
- Updated `docs/SCHEMA.md` with a Mermaid ER diagram and a one-line purpose per table across all 4 layers.
- Verified `alembic upgrade head`, `alembic downgrade -1`, `alembic upgrade head`, seed execution, `pytest -q tests/db` (`5 passed`), `ruff`, and `mypy`.

### What Is Pending (Next Phases)
- Phase 2+: Implement ETL ingestion (`extract` -> `transform` -> `dedupe` -> `validate` -> `load` -> `refresh`) into `raw`, `staging`, and `core`.
- Phase 4: Human review of `core.vehicle_class_map` (`verified=false`) and open questions in `docs/OPEN_QUESTIONS.md`.

### Known Issues / Notes
- All 19 `core.vehicle_class_map` rows are intentionally marked `verified=false` until domain verification.

---

## Phase 0 — Project Scaffold + PostGIS in Docker
**Status:** Complete & Verified (all acceptance checks passed)

### What Was Done
- Adapted the Phase 0 layout cleanly onto the existing `VidyutPath` repository without breaking `evplan/`, `forecast_engine/`, `web/`, or existing raw datasets.
- Created `db/` (`connection.py`, `alembic.ini`, `migrations/env.py`, `migrations/versions/0001_init_extensions_and_schemas.py`, `seeds/`).
- Created `pipeline/` package skeleton (`extract`, `transform`, `dedupe`, `validate`, `load`, `refresh`, `run.py`).
- Created `api/` placeholder package (`api/__init__.py`, `api/README.md`) and `data_lake/` (`raw/` gitignored, `reference/` committed).
- Created `docker-compose.yml` (`postgis` on `postgis/postgis:16-3.4` + `pipeline` on `python:3.11-slim`), `Dockerfile.pipeline`, and `.dockerignore` (so image builds exclude multi-GB on-disk datasets).
- Created `.env.example`, local `.env`, updated `.gitignore`, updated `pyproject.toml`, added `scripts/db.ps1`, `scripts/db.sh`, and `Makefile` targets (`up`, `down`, `psql`, `migrate`, `db-test`).
- Created `docs/DATA_SOURCES.md` (with OpenStreetMap ODbL attribution), `docs/OPEN_QUESTIONS.md`, `docs/SCHEMA.md`, `context.md`, and `process.md`.
- Created `tests/db/test_postgis_smoke.py` verifying `SELECT PostGIS_Version()`, `postgis`/`pg_trgm` extensions, and `raw`/`staging`/`core`/`app` schemas.
- Executed and passed all Phase 0 live acceptance checks (`docker compose up -d --wait`, `alembic -c db/alembic.ini upgrade head` twice consecutively, `pytest -q tests/db` on both host and `pipeline` container, `python -m pipeline.run --check-db`, `ruff`, and `mypy`).

### What Is Pending (Next Phases)
- Phase 1+: Define `raw`, `staging` (including `staging.quarantine`), `core`, and `app` tables via Alembic migrations.
- Phase 1+: Implement ETL stages inside `pipeline/` (`extract`, `transform`, `dedupe`, `validate`, `load`, `refresh`) and deterministic station ID generation.
- Later phase: Implement DB-backed FastAPI endpoints in `api/`.

### Known Issues / Notes
- `tests/unit/test_real_ingest.py` (run prior to Phase 0) updated timestamps in `data/snapshots/real_india_30e71c4ebf8369df/` and `data/quality/real_india_30e71c4ebf8369df/report.json`; `npm install` updated `web/package-lock.json`.
- Unverified data mappings (8 low-confidence VAHAN RTOs, 206 medium-confidence RTOs, `others` BOV class, unobserved charger uptimes, feeder capacity heuristics, IHMCL monthly pass scaling, placeholder cost/demand assumptions) are logged in `docs/OPEN_QUESTIONS.md`.
