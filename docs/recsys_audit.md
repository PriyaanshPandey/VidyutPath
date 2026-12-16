# v2 Charger Site Recommendation Engine — Baseline System & DB Audit

Audit performed against live PostgreSQL 16 + PostGIS 3.4 database (`urjax`) and workspace modules on `2026-12-16`.

---

## 1. Existing Placement / Recommendation Paths (Preserved Unchanged)

| Module | Role Today | Key Interface |
|---|---|---|
| [`evplan/sites/real_candidates.py`](../evplan/sites/real_candidates.py) | Extracts up to `18` OSM POIs/district into `data/snapshots/real_india_candidates.parquet` enriched with grid, toll, WorldPop & VIIRS features | `build_or_load_real_candidates(cfg, root_dir)` |
| [`pipeline/enrich_candidates.py`](../pipeline/enrich_candidates.py) | Re-computes `state_id`, `district_id`, `grid_dist_m`, `spare_kw`, `nearest_toll_km`, `traffic_proxy`, `pop_density_km2`, `ntl_radiance` in PostGIS + on-disk GeoTIFFs | `enrich_candidates(candidate_ids, engine)` |
| [`api/planner_engine.py`](../api/planner_engine.py) | Loads state inputs from DB, splits budget across top districts (`evplan/alloc_city/splitter.py`), places chargers via `LazyGreedyPlacer` | `run_state_placement(state_id, budget_inr)` |
| [`evplan/placement/`](../evplan/placement/router.py) | Exact MILP (`A2_milp` via `highspy`/OR-Tools), LP relaxation (`A2b`), Lazy Greedy (`A1`), 1-Swap (`A1b`), SA (`A3`), GA (`A4`), P-Median (`A5`) | `LazyGreedyPlacer.solve()`, `MILPPlacer.solve()`, `route()` |
| [`ux_service/analytics.py`](../ux_service/analytics.py) | UX Control Room heuristic ranking candidates with fixed `0.35 toll + 0.35 log(pop) + 0.15 NTL + 0.15 grid` weights + Central budget cutoff | `UXAnalyticsAdapter.state_ranked_plan_options()` |

---

## 2. Database Table Schemas, Row Counts & Null Rates

### 2.1 `core.candidate_sites` — **7,278 rows**
| Column | PostgreSQL Type | Nulls | Null Rate |
|---|---|---:|---:|
| `candidate_id` | `text` | 0 | 0.00% |
| `geom` | `geometry(Point,4326)` | 0 | 0.00% |
| `poi_type` | `text` | 0 | 0.00% |
| `state_id` | `text` | 0 | 0.00% |
| `district_id` | `text` | 0 | 0.00% |
| `grid_dist_m` | `double precision` | 0 | 0.00% |
| `spare_kw` | `double precision` | 0 | 0.00% |
| `pop_density_km2` | `double precision` | 0 | 0.00% |
| `ntl_radiance` | `double precision` | 0 | 0.00% |
| `nearest_toll_km` | `double precision` | 0 | 0.00% |
| `traffic_proxy` | `double precision` | 0 | 0.00% |
| `region_multiplier` | `double precision` | 0 | 0.00% |
| `site_name` | `text` | 0 | 0.00% |
| `osm_id` | `text` | 0 | 0.00% |
| `bays_max` | `integer` | 0 | 0.00% |

### 2.2 `core.stations` — **26,529 rows**
| Column | PostgreSQL Type | Nulls | Null Rate |
|---|---|---:|---:|
| `station_id` | `text` | 0 | 0.00% |
| `operator_id` | `text` | 0 | 0.00% |
| `name` | `text` | 0 | 0.00% |
| `name_normalised` | `text` | 0 | 0.00% |
| `address_text` | `text` | 0 | 0.00% |
| `city_village` | `text` | 0 | 0.00% |
| `state_id` | `text` | 0 | 0.00% |
| `district_id` | `text` | 1,318 | **4.97%** |
| `geom` | `geography(Point,4326)` | 0 | 0.00% |
| `source` | `text` | 0 | 0.00% |
| `status` | `text` | 0 | 0.00% |
| `first_seen` | `timestamp with time zone` | 0 | 0.00% |
| `last_seen` | `timestamp with time zone` | 0 | 0.00% |
| `missed_refreshes` | `integer` | 0 | 0.00% |
| `geocode_quality` | `text` | 0 | 0.00% |

### 2.3 `core.charger_units` — **28,485 rows**
| Column | PostgreSQL Type | Nulls | Null Rate |
|---|---|---:|---:|
| `unit_id` | `text` | 0 | 0.00% |
| `station_id` | `text` | 0 | 0.00% |
| `connector_type` | `text` | 0 | 0.00% |
| `charger_rating_kw` | `double precision` | 0 | 0.00% |
| `connector_rating_kw` | `double precision` | 182 | **0.64%** |
| `connector_count` | `integer` | 0 | 0.00% |
| `raw_text_charger_type` | `text` | 0 | 0.00% |
| `raw_text_rating` | `text` | 0 | 0.00% |
| `source` | `text` | 0 | 0.00% |
| `batch_id` | `uuid` | 0 | 0.00% |

### 2.4 VAHAN Demand Tables & Planner Views

| Relation | Rows | Columns (`type`, null count / %) |
|---|---:|---|
| `core.rto` | 1,372 | `rto_id` (`text`, 0), `state_id` (`text`, 0), `rto_code` (`text`, 0), `rto_name` (`text`, 0), `district_id` (`text`, **126 / 9.18%**), `mapping_confidence` (`text`, 0) |
| `core.ev_registrations_yearly` | 17,836 | `rto_id` (`text`, 0), `year` (`integer`, 0), `bov_count` (`integer`, 0), `as_of_date` (`date`, 0), `is_partial` (`boolean`, 0) |
| `core.ev_registrations_by_category` | 6,860 | `rto_id` (`text`, 0), `category` (`text`, 0), `count` (`integer`, 0), `as_of_date` (`date`, 0) |
| `core.ev_registrations_state_class` | 684 | `state_id` (`text`, 0), `vehicle_class_code` (`text`, 0), `count` (`integer`, 0), `as_of_date` (`date`, 0) |
| `core.vehicle_class_map` | 19 | `vehicle_class_code` (`text`, 0), `category` (`text`, 0), `description` (`text`, 0), `verified` (`boolean`, 0 — all `false`) |
| `core.v_ev_by_district` *(view)* | 3,435 | Confident RTOs (`high`/`medium`) aggregated by `(state_id, district_id, category)` + per-state unmapped remainder row (`is_unmapped = true`) |
| `core.mv_station_capacity_by_district` | 681 | `state_id`, `state_name`, `district_id` (**20 nulls / 2.94%**), `district_key`, `district_name`, `station_count`, `govt_stations`, `private_stations`, `unit_count`, `connector_count_total`, `total_kw` |
| `core.mv_ev_per_charger_by_district` | 3,435 | Joins `v_ev_by_district` with capacity MV (`district_id`: **100 nulls / 2.91%**; `evs_per_station` / `evs_per_unit` / `evs_per_connector`: **130 nulls / 3.78%** where `station_count = 0`) |

### 2.5 Forecast Engine Tables & Artifacts

| Source / Table | Rows | Columns & Null Notes |
|---|---:|---|
| `core.forecast_state` | 1,080 | `state_id` (`text`, 0), `year` (`integer`, 0), `scenario` (`text`, 0), `value`, `lo80`, `hi80`, `lo95`, `hi95` (`double precision`, 0 nulls). Annual `Dec` stock `2026–2035` × 3 scenarios × 36 states. |
| `core.forecast_state_monthly` | 12,765 | `state_id` (`text`, **345 nulls / 2.70%** = `All India`), `state_name`, `month`, `scenario`, `flow_value`, `stock_value`, `lo80`, `hi80`, `lo95`, `hi95`, `model`, `tier`, `confidence` (0 nulls). |
| `core.forecast_history` | 4,936 | `state_id` (`text`, **149 nulls / 3.02%** = `All India`), `state_name`, `month`, `flow`, `stock`, `ev_2w`, `ev_3w`, `ev_4w`, `ev_bus`, `total_vehicles` (0 nulls). |
| `forecast_engine/artifacts/forecasts_state.parquet` | 4,255 | `state`, `month`, `flow_p50`, `p10`, `p90`, `p2_5`, `p97_5`, `stock_p50`, `flow_{conservative,base,optimistic}`, `stock_{conservative,base,optimistic}`, `model`, `tier`, `confidence`. |
| `forecast_engine/artifacts/history_state.parquet` | 4,936 | `state`, `month`, `flow`, `stock`, `ev_2w`, `ev_3w`, `ev_4w`, `ev_bus`, `total_vehicles`. |
| `forecast_engine/artifacts/district_shares.parquet` | 725 | `state`, `district`, `y2014`..`y2026`, `recent_3y`, `state_recent_sum`, `district_share`. |

---

## 3. How to Get District-Level EV Demand for **2027** and **2030**

1. **Load forecast bundle from PostgreSQL:**
   Call `api.v1_db.load_forecast_bundle_from_db(cfg, root_dir=ROOT)`:
   - Reads `core.forecast_state_monthly` + `core.forecast_history` (returns `forecasts_state` & `history_state`).
   - Computes live `district_shares` from `core.ev_registrations_yearly` (`year >= 2024`, confident mapped RTOs where `d.district_id IS NOT NULL`).
2. **Compute state growth multipliers for horizon year (`2027` or `2030`):**
   Call `evplan.forecast.engine.state_growth_multipliers(fc_bundle, boundaries, target_year=2027|2030, pathway="base", present_evs_by_state=...)`:
   - Evaluates `t_val / max(b_val, present_evs)` using December stock of `target_year` from `core.forecast_state_monthly` (`scenario = pathway`).
3. **Convert to district energy demand (kWh/day) & charger categories (`LEV` / `LMV` / `HD`):**
   - Option A (per-district baseline scaled by state multiplier, used in `api/planner_engine.py`): query `core.ev_registrations_by_category` joined to `core.rto` (`WHERE r.district_id IS NOT NULL`), compute baseline `evplan.demand.public_energy_demand(ev_df, cfg, region_col="district_id")`, and multiply by the state's 2027/2030 growth factor.
   - Option B (state projected total × recent 3y district share, `state_forecast_series`): multiply `core.forecast_state(year=2027|2030, scenario='base').value` by `district_share` (`api/v1_db.py`), then split by the district's `2W/3W/4W/BUS` mix.
   - **Caveats:** `126` of `1,372` RTOs (`9.18%`) have `district_id IS NULL` (tracked under `'UNMAPPED'` rows in `core.v_ev_by_district`); district share assumes uniform intra-state EV growth rates.

---

## 4. Coordinate Quality Audit

| Check | `core.candidate_sites` | `core.stations` | Notes |
|---|---:|---:|---|
| Null / Invalid PostGIS geometry | **0** | **0** | All 7,278 candidates and 26,529 stations have valid WGS84 geometry. |
| Zero / `(0, 0)` coordinates | **0** | **0** | Rejected upfront to `staging.quarantine`. |
| Outside India BBox (`lat 6.0–37.5, lon 68.0–97.6`) | **0** | **0** | Rejected upfront to `staging.quarantine`. |
| Outside Stated State Polygon (`> 5 km`) | — | **0** | `0` core stations fall >5 km outside their assigned state polygon. |
| Raw Rows Quarantined (`staging.quarantine`, `chargers_csv`) | — | **224** | `COORDS_LAT_EQUALS_LON`: **104**, `STATE_POLYGON_MISMATCH`: **93**, `COORDS_OUTSIDE_INDIA_POLYGON`: **14**, `COORDS_OUTSIDE_INDIA_BBOX`: **12**, `COORDS_NON_NUMERIC`: **1**. |
| Exact 5-decimal duplicate GPS groups | **7 groups (7 extra rows)** | **158 groups (164 extra rows)** | See details below. |

### Duplicate Coordinate Details
1. **`core.candidate_sites` (`7` exact 5-decimal coordinate duplicate pairs — should be flagged/deduped in v2 RecSys candidate builder):**
   - `(17.01665, 74.25413)`: `58671522_07097` (`Nayara Petrol Pump`) & `58671522_07098` (`Nayra Petrol Pump`)
   - `(17.06110, 79.81955)`: `18908349_01033` & `18908349_01038` (`Bharat Petroleum`)
   - `(17.16740, 79.40374)`: `95882090_06372` & `95882090_06373` (`Bharat Petroleum`)
   - `(18.79205, 78.30791)`: `75523243_03723` (`Perkit Bus Stand`) & `75523243_03724` (`Perkit Bus Station`)
   - `(25.36879, 92.36608)`: `77694103_04720` & `77694103_04721` (`Fuel Pump`)
   - `(26.21643, 92.37464)`: `19348564_00515` (`Fuel Pump`) & `19348564_00519` (`Petrol Station`)
   - `(27.76549, 75.47287)`: `61305702_06132` & `61305702_06133` (`Hindustan Petroleum Corporation Limited`)
2. **`core.stations` (`158` multi-operator 5-decimal co-located groups, `164` extra rows):**
   - Pipeline dedupe merges same/similar operators within `50 m`, leaving distinct CPOs at shared retail/highway plazas intact (e.g., `(12.84439, 77.67228)`: `OLA` + `BPCL` + `REIL`; `(17.36587, 78.42812)`: `OLA` + `BPCL` + `REIL`; `(28.62672, 77.06597)`: `Smart E Trasure` + `Okaya` + `REIL`). Proximity/gap scoring in v2 RecSys should cluster by physical station location (`ST_DWithin`) rather than counting co-located CPO pins as spaced corridors.
