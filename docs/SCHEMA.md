# Database Schema Architecture (`PostgreSQL 16 + PostGIS 3.4`)

All schema changes are managed exclusively through Alembic migrations in `db/migrations/` (never by hand-editing the database).

## Extensions & Schema Layers
- **Extensions:** `postgis` (SRID `4326` geometry/geography + GIST indexes), `pg_trgm` (GIN trigram indexes for fuzzy station/operator/admin matching).
- **Layers:** `raw` (immutable source records + batch metadata) -> `staging` (cleaned rows, validation status, `staging.quarantine`) -> `core` (verified entities with deterministic IDs) -> `app` (users, proposals, budgets, allocations, sites, DPRs, jobs, audit log).

## Entity-Relationship Diagram

```mermaid
erDiagram
    raw_ingest_batches ||--o{ raw_chargers_csv : tracks
    raw_ingest_batches ||--o{ raw_vahan_rto_yearly : tracks
    raw_ingest_batches ||--o{ raw_vahan_rto_master : tracks
    raw_ingest_batches ||--o{ raw_vahan_state_class : tracks
    raw_ingest_batches ||--o{ raw_vahan_rto_district_map : tracks
    raw_ingest_batches ||--o{ staging_quarantine : logs

    core_states ||--o{ core_districts : contains
    core_states ||--o{ core_rto : governs
    core_districts ||--o{ core_rto : maps_to
    core_rto ||--o{ core_ev_registrations_yearly : reports
    core_rto ||--o{ core_ev_registrations_by_category : reports
    core_states ||--o{ core_ev_registrations_state_class : reports
    core_vehicle_class_map ||--o{ core_ev_registrations_state_class : classifies
    core_states ||--o{ core_forecast_state : forecasts

    core_operators ||--o{ core_stations : operates
    core_states ||--o{ core_stations : locates
    core_districts ||--o{ core_stations : locates
    core_stations ||--o{ core_charger_units : hosts
    core_stations ||--o{ core_station_source_links : links

    core_states ||--o{ core_candidate_sites : locates
    core_districts ||--o{ core_candidate_sites : locates
    core_toll_plazas ||--o{ core_toll_traffic_monthly : records

    core_states ||--o{ app_users : scopes
    core_states ||--o{ app_proposals : submits
    app_users ||--o{ app_proposals : creates
    app_users ||--o{ app_budget_pools : enters
    app_budget_pools ||--o{ app_allocations : funds
    app_proposals ||--o{ app_allocations : fulfills
    core_states ||--o{ app_allocations : receives
    app_allocations ||--o{ app_sites : authorizes
    core_candidate_sites ||--o{ app_sites : promotes
    core_stations ||--o{ app_sites : realizes
    app_sites ||--o{ app_dprs : generates
    app_users ||--o{ app_audit_log : records
```

## Table Inventory (One-Line Purpose per Table)

### `raw.*` (`0002_raw_layer`)
| Table | Purpose |
|---|---|
| `raw.ingest_batches` | Tracks every ingested source file with `(source_name, file_hash)` uniqueness so files are never loaded twice. |
| `raw.chargers_csv` | Immutable raw rows from `EV-Charger/india_ev_charging_raw.csv` (all 12 source columns stored as `TEXT`). |
| `raw.vahan_rto_yearly` | Immutable raw rows from VAHAN `ev_rto_bov_yearly.csv` (`y2014`–`y2026` as `TEXT`). |
| `raw.vahan_rto_master` | Immutable raw rows from VAHAN `ev_rto_bov_master.csv` (`two_wheeler`..`others` as `TEXT`). |
| `raw.vahan_state_class` | Immutable raw rows from VAHAN `ev_state_totals.csv` (19 `cls_*` class columns as `TEXT`). |
| `raw.vahan_rto_district_map` | Immutable raw rows from VAHAN `rto_district_mapping.csv`. |
| `raw.ihmcl_traffic` | Immutable raw rows from IHMCL FASTag toll traffic CSVs (`data_scope` tagged). |
| `raw.fuel_pumps` | Immutable raw rows from `Electricity-Data/fuel-pumps/india_fuel_pumps.csv`. |
| `raw.electricity_points` | Derived substation/transformer/plant rows extracted from on-disk electricity data. |
| `raw.forecast_state` | Immutable raw rows from `forecast_engine/artifacts/forecasts_state.parquet`. |

### `staging.*` (`0003_staging_layer`)
| Table | Purpose |
|---|---|
| `staging.quarantine` | Stores invalid/rejected rows from any source with `reason_code`, `reason_detail`, and raw `JSONB` payload. |
| `staging.chargers` | Cleaned charger rows with parsed coordinates, `Point(4326)` geometry (GIST), and validation status. |
| `staging.vahan_rto_yearly` | Unpivoted, typed `(state_norm, rto_code, year, bov_count)` rows awaiting core upsert. |
| `staging.vahan_rto_master` | Unpivoted, typed `(state_norm, rto_code, category, bov_count)` rows awaiting core upsert. |
| `staging.vahan_state_class` | Unpivoted, typed `(state_norm, vehicle_class_code, bov_count)` rows awaiting core upsert. |
| `staging.vahan_rto_district_map` | Normalised RTO-to-district mapping rows with confidence and validation status. |
| `staging.ihmcl_traffic` | Cleaned toll plaza traffic rows with typed `Point(4326)` geometry (GIST) and `data_scope`. |
| `staging.fuel_pumps` | Cleaned retail fuel outlet locations with `Point(4326)` geometry (GIST) and validation status. |
| `staging.grid_assets` | Cleaned power substation/transformer points with typed voltage and `Point(4326)` geometry (GIST). |
| `staging.forecast_state` | Cleaned state-level EV forecast trajectories (`year`, `scenario`, quantiles) with validation status. |
| `staging.stations_clean` | Phase 3 normalised charger records with parsed coordinates, `Point(4326)` GIST geom, parsed kW ratings, H3-8 block, and validation status. |
| `staging.dedupe_audit` | Merge audit log recording `cluster_id`, `representative_ref`, `member_row_refs`, and pairwise similarity/distance scores. |

### `core.*` (`0004_core_layer`)
| Table | Purpose |
|---|---|
| `core.states` | Canonical 36 Indian States/UTs with `MultiPolygon(4326)` boundary geometry (GIST). |
| `core.districts` | Canonical ADM2 districts linked to `core.states` with `MultiPolygon(4326)` geometry (GIST). |
| `core.name_aliases` | Lookup mapping inconsistent CSV state/district spellings to canonical `core.states` / `core.districts` IDs. |
| `core.operators` | Deduplicated charging network operators (`govt`/`private`/`unknown`) with GIN trigram index on `name_canonical`. |
| `core.stations` | Verified physical stations keyed by deterministic hash ID, `GEOGRAPHY(Point,4326)` (GIST), lifecycle status, and GIN trigram index on `name_normalised`. |
| `core.charger_units` | Individual charger unit configurations per station preserving raw charger type and rating text. |
| `core.station_source_links` | Provenance links connecting deduplicated `core.stations` back to upstream source record IDs. |
| `core.rto` | Regional Transport Offices linked to state and (optionally nullable) district with mapping confidence. |
| `core.ev_registrations_yearly` | Verified annual BOV registration counts per RTO (`2014–2026`). |
| `core.ev_registrations_by_category` | Verified cumulative BOV counts per RTO grouped into `2W`, `3W`, `4W`, `BUS`, `OTHER`. |
| `core.vehicle_class_map` | Lookup mapping raw VAHAN class codes (`2WN`, `3WT`, `HPV`, etc.) to planning categories (`verified=false` until reviewed). |
| `core.ev_registrations_state_class` | Verified state-level BOV counts broken down by VAHAN `vehicle_class_code`. |
| `core.candidate_sites` | Enriched candidate POI sites (`Point(4326)` GIST) with grid distance, spare kW, WorldPop, VIIRS, and toll traffic attributes. |
| `core.grid_assets` | Verified power grid point assets (substations, transformers, plants) with `Point(4326)` geometry (GIST) and optional voltage. |
| `core.toll_plazas` | Canonical IHMCL FASTag highway toll plazas with `Point(4326)` geometry (GIST). |
| `core.toll_traffic_monthly` | Monthly vehicle/PCU traffic counts per toll plaza. |
| `core.forecast_state` | State-level annual EV stock forecasts by year and scenario (`conservative`/`base`/`optimistic`) with `80%` and `95%` prediction intervals. |
| `core.forecast_state_monthly` | Monthly state + All-India EV flow and cumulative stock forecasts (`2026-06`–`2035-12`) with cumulative `80%`/`95%` intervals (`0010`). |
| `core.forecast_history` | Historical monthly EV registrations (`2014-01`–`2026-05`) by category and stock across 36 states + All India (`0010`). |
| `core.data_quality_runs` | Audit history of pipeline data-quality validation reports stored as `JSONB` plus `report_path` (`0011`). |
| `core.pipeline_runs` | Phase 3+ ETL execution summaries (`raw_rows_in`, `quarantined_rows`, `merges_count`, `charger_units_total`, `dry_run`, `since_date`, `counts`, `error`, reason breakdowns). |
| `core.v_ev_by_district` | View aggregating `core.ev_registrations_by_category` to confident districts (`high`/`medium`) plus an `unmapped` remainder row per state. |
| `core.mv_station_capacity_by_district` | Materialized view (`0010`) summarizing active station counts (govt/private), unit counts, connector totals, and total kW per district/state. |
| `core.mv_ev_per_charger_by_district` | Materialized view (`0010`) joining `core.v_ev_by_district` and `core.mv_station_capacity_by_district` to compute EVs per station/unit/connector. |
| `core.state_benefit_curves` | Cached state-level EV supply/demand benefit curves rebuilt on site completion (`0013`). |

### `app.*` (`0005_app_layer` + `0012_phase7_rls_and_auth` + `0013_phase8_workflow_and_dprs`)
| Table | Purpose |
|---|---|
| `app.users` | Authenticated platform users (`full_name`, `is_active`, `created_at` via `0012`) scoped by role (`state`, `mhi`, `admin`) and optional `state_id`. |
| `app.proposals` | State funding proposals (`RLS` enforced for `urjax_app` via `0012`) submitted per fiscal year with workflow status and `JSONB` payload. |
| `app.budget_pools` | Central/MHI fiscal-year EV charging budget pools entered by authorised officers. |
| `app.allocations` | Approved state budget allocations (`RLS` enforced via `0012`) linking a `budget_pool` and `proposal` to a state. |
| `app.sites` | Selected deployment sites (`Point(4326)` GIST, `RLS` enforced, `planned_config`, `reasoning_scores`, `estimated_cost_inr` via `0013`) tracked through completion into `core.stations`. |
| `app.dprs` | Generated Detailed Project Report (DPR) PDF references (`data_lake/dprs/`, linked to `app.sites` and `app.allocations` via `0013`). |
| `app.jobs` | Asynchronous background job queue and execution status for optimization/pipeline tasks. |
| `app.audit_log` | Immutable audit trail of user actions across workflow entities. |

### Performance Indexes & Map Simplification (`0014_phase9_performance_indexes`)
- Added `geom_map geometry(Geometry, 4326)` pre-simplified columns on `core.states` (`ST_SimplifyPreserveTopology(geom, 0.005)`) and `core.districts` (`ST_SimplifyPreserveTopology(geom, 0.003)`) plus GIST indexes (`ix_core_states_geom_map_gist`, `ix_core_districts_geom_map_gist`) so map GeoJSON queries run in `< 5 ms`.
- Added GIST functional index `ix_core_stations_geom_geometry` (`(geom::geometry)`), composite `(status, state_id, station_id)` btree index on `core.stations`, expression indexes on `lower(name)` / `lower(code)` / `lower(state_name)` / `lower(district_name)`, `(plaza_id, data_scope, month DESC)` btree on `core.toll_traffic_monthly`, and partial indexes on `raw.ihmcl_traffic` (`plaza_name_source`, `plaza_name_report` where `data_scope = 'FULL_TRAFFIC'`) for fast LATERAL lookups.

### Candidate Universe v2 (`0015_core_candidate_sites_v2`)
- `core.candidate_sites_v2`: Deduplicated (`<= 75 m` union-find preserving highest-priority `poi_type`), corridor-tagged (`corridor_ref`, `road_side`, `chainage_km`), PostGIS KNN & GeoTIFF-enriched (`grid_dist_m`, `spare_kw`, `nearest_toll_km`, `traffic_proxy`, `pop_density`, `nightlights`, `road_class`, `dist_to_road_m`, `dist_to_existing_station_m`), hard-filter-flagged (`is_in_india`, `is_near_road`, `is_not_duplicate_of_station`, `grid_reachable`, `land_type_ok`) nationwide candidate universe (`245,051` rows across `36` states and `735` districts; GIST + btree indexes; `core.candidate_sites` preserved unchanged).

### Demand Surface (`0016_core_demand_surface`)
- `core.demand_hex`: Dasymetric H3 res-8 urban demand cells (`541,788` rows across `2026`, `2027`, `2030`; `180,596` unique hexes, GIST + btree indexes) conserving exact mapped VAHAN district EV totals (`2W`, `3W`, `4W`, `BUS`/`OTHER` -> `ev_demand_bus_truck`) with `demand_kwh_day` and `conservative`/`optimistic` bounds (`uncertainty_low`, `uncertainty_high`).
- `core.demand_corridor_seg`: `5 km` binned highway corridor demand segments (`252,678` rows across `6,023` corridors × `3` horizon years, GIST `LineString(4326)` + btree indexes) with IDW-interpolated `FULL_TRAFFIC` toll PCU, state EV traffic share, `ev_trips`, `kwh_day`, and scenario uncertainty bounds.

### Supply, E2SFCA Accessibility & Policy Compliance (`0017_core_supply_compliance`)
- `core.gap_hex`: E2SFCA accessibility (`urban_2w_3w` `3 km`, `urban_4w` `5 km`, `highway` `25 km` catchments with `1.3` road circuity factor), weighted combined `accessibility`, monotonic `gap_score`, and `rank_in_district` across `541,788` rows (`2026`, `2027`, `2030`, GIST + lookup/rank indexes).
- `core.policy_gaps`: Uncovered `urban_grid` (`3 km × 3 km` cells = `15,950`), `highway_spacing` (`> 25 km` side gaps = `4,287`), and `hdv_spacing` (`> 100 km` side gaps = `770`) geometries (`GIST`) and severity scores (`21,007` total rows).
- `core.policy_compliance_scorecard`: 36-state compliance summary tracking urban grid % covered, 2-side highway km, and non-compliant highway/HDV km.

### Site Scoring v2 (`0018_core_site_scores`)
- `core.site_scores`: Regional `[p2, p98]` percentile-scaled site scores across `7` deterministic components + optional spatial-block CV LightGBM `operator_prior` (`<= 0.10` weight, revealed preference only), weighted via AHP + Shannon entropy (`metro`, `urban`, `rural`, `highway`), retaining all `490,102` rows (`2027` & `2030`) with top-3 plain-English `reason_codes`, `grid_tier`, `grid_upgrade_cost_inr`, `score_rank_in_state`, and Phase 1 `exclusion_reason` flags.

### Recommendations v2 (`0019_core_recommendations`)
- `core.recommendation_runs`: Execution metadata per v2 optimization run (`run_id`, `state_id`, `horizon_year`, `scenario`, `budget_inr`, `seed`, `total_spend_inr`, `stage_a_sites`, `stage_b_sites`, uncovered urban/highway/HDV gap remainders, pilot HiGHS MILP `greedy_o1`/`milp_o1`/`optimality_gap_pct`, `runtime_seconds`, `summary` JSONB).
- `core.recommendations`: Recommended sites persisted idempotently by `(run_id, site_id)` with `stage` (`compliance`/`efficiency`), `geom geometry(Point,4326)` (`GIST`), ranked `score`, `score_components`, `reason_codes`, `charger_mix` (`AC_7_4`/`DC_30`/`DC_60`/`HD_DC_240`), `kw_total`, `grid_tier`, `grid_upgrade_cost_inr`, `total_cost_inr`, `demand_served`, `policy_gap_closed`, `nearest_existing_m`, `confidence` (`A`/`B`/`C`), and `needs_manual_check`.
