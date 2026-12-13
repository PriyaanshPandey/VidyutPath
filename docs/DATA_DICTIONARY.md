# DATA_DICTIONARY.md — Datasets, schemas, validation

Conventions: CRS storage EPSG:4326, metric work in EPSG:32643/32644/… (per-UTM-zone) or EPSG:7755 (India LCC) via `evplan.spatial.crs`. IDs are strings. Money in ₹ (float64 internally ₹ lakh via `Decimal` in ledger). Every table carries `provenance` ∈ {OBS,FCST,ASSUM,MODEL,SYNTH}, `source`, `snapshot_date`. If real data is unavailable, `evplan.synth` generates the same schema (SYNTH).

| # | Dataset | Resolution | Source (illustrative) | Used by |
|---|---|---|---|---|
| D1 | `ev_registrations` | state/district/RTO × category × month | VAHAN | demand, gap |
| D2 | `ev_forecast` | state × category × year (to 2030+) × scenario | supplied | demand |
| D3 | `charging_stations`, `charger_units` | point | BEE EV-Yatra, OCM, CPO apps | gap, map |
| D4 | `admin_boundaries` | state/district/city polygons | GIS | all |
| D5 | `road_edges`, `road_nodes` | OSM graph | OSM/Geofabrik | travel time |
| D6 | `population_grid` | ~100 m–1 km raster→H3 | WorldPop/Census | cell demand |
| D7 | `night_lights` | ~500 m raster→H3 | VIIRS | activity proxy |
| D8 | `pois` | point | OSM | candidates, dwell |
| D9 | `grid_assets` | point/line | OSM power, CEA, DISCOM | grid cost |
| D10 | `land_parcels` | polygon | municipal/open | candidates |
| D11 | `traffic_aadt` | road segment | IHMCL/NHAI | corridors (P2) |
| D12 | `cost_catalog`, `grid_cost_params` | type/tier | procurement, schedule of rates | costs |
| D13 | `vehicle_params`, `charger_types` | category/type | ARAI/BEE/ICAT/manufacturer | demand, capacity |
| D14 | `scenarios` | scenario id | config | uncertainty |
| D15 | `urbanisation_housing` | region | Census | home-charging share H |

## D1 `ev_registrations`
| field | type | unit | rule |
|---|---|---|---|
| state_code | str | — | in D4 |
| district_code / rto_code | str | — | mapped to planning region; unmapped → quarantine table |
| category | enum | 2W,3W,4W,BUS,LCV | required |
| fuel_class | enum | BEV,PHEV,… | only BEV for charging demand |
| month | date | YYYY-MM | ≥ 2015 |
| registrations | int | vehicles | ≥0; monthly totals reconcile to state totals ±tolerance |

## D2 `ev_forecast`
`state_code, category, year(int, ≥t0), scenario(enum low/base/high), registrations_cumulative (int≥0, non-decreasing in year)`, `provenance=FCST`.

## D3 `charging_stations` / `charger_units`
| field | type | unit | rule |
|---|---|---|---|
| station_id | str | — | unique after dedup; `source_ids` list retained |
| lat, lon | float | deg | inside India bbox and inside D4 polygon |
| operator | str | — | normalised |
| access | enum | public/semi/private | only public/semi used |
| status | enum | operational/planned/unknown | unknown ⇒ uptime prior |
| uptime | float | – | 0–1, OBS or ASSUM |
| unit_id | str | — | in `charger_units` |
| charger_type | str | — | in D13 |
| power_kw | float | kW | >0 |
| connector | str | — | CCS2/CHAdeMO/Type2/GB-T/LEV |
| count | int | units | ≥1 |
Dedup: geohash-8 blocking + fuzzy name + operator match + distance <50 m; conflicts logged.

## D4 `admin_boundaries`
`level` (state/district/city), `code`, `name`, `parent_code`, `geometry` (valid, non-overlapping within level), `area_km2`, `region_type` (urban/peri-urban/rural/village).

## D5 Road graph
`road_edges`: `u,v,key,highway,length_m,speed_kph,oneway,geometry`; `road_nodes`: `node_id,lat,lon`. Validation: strongly connected component share reported; isolated components flagged; speeds from config by `highway`.

## D6–D7 Raster→H3
`h3_cells`: `h3_id (res 8), region_code, pop, ntl, ntl_resid (after pop), road_len_km, poi_count, centroid_node`.

## D8 `pois`
`poi_id, category (fuel,mall,market,office,parking,hospital,…), lat, lon, dwell_minutes_prior`.

## D9 `grid_assets`
`asset_id, type (substation/line), voltage_kv, lat/lon or geometry, capacity_kva (nullable), completeness_flag`. Missing ⇒ `grid_known=False` (never "far").

## D10 `land_parcels` / candidate sites
`site_id, source (poi/parcel/substation/demand_seed), lat, lon, parcel_type, area_m2, bays_max, available (bool|prob q_i), road_access (bool), grid_known (bool), grid_dist_m, p_grid, spare_kw, flags[]`.

## D12 Costs
`cost_catalog`: `charger_type, unit_cost_inr, unit_cost_sigma, install_inr`. `grid_cost_params`: `tier m, kva_cap, kw_cap, fixed_inr, per_km_inr, transformer_inr`. `site_cost_params`: `parcel_type, civil_inr, region_multiplier`. Provenance must be ASSUM/SYNTH until sourced.

## D13 Parameters
`vehicle_params`: `category, daily_km (dist family, params), kwh_per_km (dist), charge_eff, group, session_energy_kwh, home_share_prior`.
`charger_types`: `charger_type, power_kw, eta, connector, compatible_groups, max_units_per_site`.
`demand_params`: `kappa_day, phi_pk, eps_wait, n_ref, tau0, tau1 by region_type`.

## Outputs (stable API schemas)
`state_allocation`, `city_allocation`, `site_recommendation` (see `API_DESIGN.md`), `ledger`: `run_id, level, entity_id, line_item, amount_inr, provenance`.

## Validation framework
Pandera schemas per table in `evplan/data/schemas.py`; rules severity `error` (blocks pipeline) / `warn` (flag, continue). Reports saved to `data/quality/<snapshot>/report.json` and surfaced in UI.
