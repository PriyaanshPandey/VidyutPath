# Urja-X / `evplan` System & Methodology Audit (`AUDIT.md`)

**Date:** 2026-12-12  
**Scope:** Full-India **36 States/UTs** (`1,372` RTOs, `26,703` physical existing stations from `39,524` valid charger units) on **Present Data** (`2026`; future `2030` forecast `D2`/`NB03` deferred per user instruction).

---

## 1. System Invariants Audit (`METHODOLOGY §14`, Verified by `pytest`)

| Invariant | Verification Mechanism | Status |
|---|---|---|
| **I1 Budget Conservation** | `total_spend <= requested_budget`, `sum(city_budgets) <= sum(state_budgets) <= budget` verified by `verify_plan_invariants` + `test_b01`, `test_b03`, `test_b04` (200 Hypothesis draws + 36-state Real India run) | **PASS** |
| **I2 Non-Negativity** | All allocations, flows, capacities, and spends `>= 0` enforced in CVXPY/HiGHS models & `verify_plan_invariants` | **PASS** |
| **I3 Placement Feasibility** | `C4` (site bay cap + grid tier kW cap), `C5` (budget), `C9` (units per type cap) enforced in `evaluate()`, `LazyGreedyPlacer` (`safe_budget`), `MILPPlacer` | **PASS** |
| **I4 Decimal Ledger Roll-Up** | `Ledger` stores `Decimal(.2f)` entries and asserts `site -> city -> state -> national` equality (`<= INR 0.05`) in `verify_rollup` (`test_b03`, `test_b04`, `test_x01_x02`) | **PASS** |
| **I5–I6 Anti-Hardcoding & Schema Contracts** | Zero Indian state names, hardcoded weight vectors, or numeric constants `>= 10000` inside `evplan/` (`test_no_hardcoding.py`); Pandera `D1–D15` validation & quarantine reports | **PASS** |
| **I7 Deterministic Seed Reproducibility** | Identical `run_id`, `spend_inr`, and `O1_sigma` verified against `fixtures/golden_small/expected_plan.json` (`test_r01`) | **PASS** |

---

## 2. Real-Data Provenance & Deferred Scope Transparency

| Component | Source / Treatment | Provenance |
|---|---|---|
| **EV Fleet (`6,429,726` BOVs across `36` States/UTs, `1,372` RTOs)** | `EV-Population/vahan/ev_rto_bov_master.csv`, `rto_district_mapping.csv` (`3` blank `rto_code` strings cleanly handled; `8` low-confidence RTOs flagged) | `OBS` |
| **Existing EV Chargers (`39,641` raw -> `39,524` valid -> `26,703` stations)** | `EV-Charger/india_ev_charging_raw.csv` (`117` corrupted coordinates quarantined, `0.295%`) | `OBS` |
| **Admin Boundaries (`36` States + `735` Districts)** | `data/boundaries/india_states.geojson` & `india_districts.geojson` | `OBS` |
| **Population, Nightlights, OSM Highways, POIs, FASTag** | `EV-Population/data/ind_pd_2020_1km.tif`, `EV-NightLights/data/india_viirs_ntl_500m.tif`, `EV-Roads/india_highways.gpkg`, `india_pois.gpkg`, `Trafic data/ihmcl_jan_2026_matched_traffic.csv` | `OBS` |
| **Vehicle Energy Parameters & Site/Grid Costs** | `config/params.yaml`, `config/costs.yaml`, `config/charger_types.yaml`, `config/policy.yaml` | `ASSUM` / `MODEL` |
| **District-Hub Spatial Synthetic Refinement Inside `plan()`** | Compact per-hub spatial grids anchored to ADM1 state/district centroids & real station coordinates for fast 36-state interactive runs (`< 30 s`) | `MODEL` / `SYNTH` |
| **2030 Fleet Growth Forecast (`D2`, `NB03`)** | Explicitly deferred per user scope constraint (present-data only) | `DEFERRED` |

---

## 3. Honest Empirical Findings & Open Hypothesis Notes

1. **`D-027` (`NB05`, OPEN):** `gbm` / `pop_proportional` outperformed `log_linear` (`RMSE 0.5` vs `0.6`) on spatial downscaling; logged honestly in `DECISION_LOG.md` without altering pre-registered criteria.
2. **`A2` in `NB06` (`ScoreAndRankPlacer` vs `MILPPlacer`):** Weighted linear MCDA (`A0c`) showed a `79.66%` optimality gap against `A2_milp` (`a2_gap_pct > 10%`), empirically confirming why flow-coupled combinatorial optimization (`MILP` / amortized `LazyGreedy`) cannot be replaced by weighted score-and-rank alone.
3. **`NB15` / `NB16` Budget Saturation Finding:** At `₹250 Cr` with `max_cities_per_state=2`, candidate capacity saturates around `₹248 Cr` across all `36/36` States/UTs (`Gini ≈ 0.553`), whereas lower budgets (`₹150 Cr`, `NB21`) actively discriminate (`28–30/36` funded states).
4. **Live Chrome UI Verification (`browser` subagent):** Production `web/` Vite bundle built cleanly (`tsc -b && vite build`) and all 16 FastAPI endpoints passed `A-01 / A-02 / X-01 / X-02`; live `browser` visual DOM inspection was blocked by Chrome remote debugging (`DevToolsActivePort` not active in host environment — see `DEMO.md`).
