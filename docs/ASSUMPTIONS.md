# ASSUMPTIONS.md — register (every item has status; all numeric values live in `config/`)

Status: `PLACEHOLDER` (unsourced; replace), `SOURCED` (cite), `TESTED` (sensitivity run), `SYNTH-ONLY`.

| ID | Assumption | Where used | Status | Test |
|---|---|---|---|---|
| A-01 | Vehicle daily km, kWh/km (2W 30/0.035, 3W 80/0.08, 4W 40/0.13, bus 180/0.9 from plandraft illustration) | §3.1 | PLACEHOLDER | NB02, NB20 Sobol |
| A-02 | Public-charging share via home-access $H$ and $\phi_v$ (plandraft ranges 10–20 % 2W etc.) | §3.1 | PLACEHOLDER | NB20 |
| A-03 | Peak-hour energy share $\varphi_{pk}$≈0.10, wait-probability target $\epsilon_w$, $n_{ref}=2$ | §3.2 | PLACEHOLDER | NB16 |
| A-04 | Decay thresholds urban 3/10 min, village 10/25 min | §4.1 | PLACEHOLDER (draft: "check vs guidelines") | NB09 |
| A-05 | Road speeds by class and congestion multiplier | §5 | PLACEHOLDER | NB09 |
| A-06 | Forecast error growth $\sigma_f$ | §3.3 | PLACEHOLDER unless backtested | NB03, NB20 |
| A-07 | Design-year blend $\lambda_f$ | §7.1 | PLACEHOLDER (policy) | NB18 |
| A-08 | Charger/site/grid cost catalogue | §11 | PLACEHOLDER/SYNTH | NB16, NB20 |
| A-09 | Existing charger uptime prior | §3.2 | PLACEHOLDER unless observed | NB20 |
| A-10 | Missing grid data ⇒ unknown, not far | §5 | DESIGN RULE | E-02 |
| A-11 | Cell demand shares from covariates are estimates (no sub-city EV truth) | §3.4 | MODEL | NB05 |
| A-12 | Linear $Q_k$ (conservative pooling) in MILP | §3.2 | TESTED NB16 | NB16 |
| A-13 | No operational utilisation data; effective capacity is a design capacity | §3 | LIMITATION | future data |
| A-14 | Single design-year planning (no phasing) | §7.1 | SCOPE (P2) | — |
| A-15 | Opex excluded | §11 | SCOPE (P2) | — |
| A-16 | Charging behaviour: compatible-type routing only; no price/choice elasticity | §7 | LIMITATION | — |
| A-17 | Registrations by RTO/district map to planning regions without leakage across region boundaries (commuter spillover ignored) | §3.3 | LIMITATION | NB05 sensitivity |
| A-18 | Research criterion ranking and range half-width δ_j for H4 (draft example weights 28/20/12/12/10/10/8 % are illustrative only) | §10.1 | PLACEHOLDER | NB06, NB07 |

---

## 2. v2 Charger Site Recommendation Engine Benchmarks & Assumptions

> **Verification Policy:** Verified regulatory & cost benchmarks cite their primary official source (`VERIFIED`). All operational heuristics, weights, and unconfirmed splits remain tagged **`UNVERIFIED`** until validated.

### 2.1 Policy & Spacing Benchmarks (`config/policy.yaml`)

| ID | Parameter / Rule | Value | Status & Source | Notes |
|---|---|---|---|---|
| R-01 | MoP EVCI Guidelines Reference | `No. 12/2/2018-EV (Comp No. 241852)`, `2024-09-17` | **VERIFIED** (M1 — issued 17 Sep 2024) | Core national spacing mandate reference. |
| R-02 | PM E-DRIVE EVPCS Notification | Gazette `S.O. 4259(E)`, `2024-09-29`; Operational Guidelines `2025-09-26` | **VERIFIED** (M1) | National `72,300` EVPCS charger deployment scheme. |
| R-03 | Urban PCS Grid Target | `3.0 km` (baseline default) / `1.0 km × 1.0 km` (by FY 2030) | `1.0 km` **VERIFIED** (M1, MoP 2024-09-17); `3.0 km` **UNVERIFIED** near-term default | At least 1 PCS per `1 km × 1 km` urban grid by FY 2030. |
| R-04 | Highway / Expressway PCS Spacing | `25.0 km` (baseline default) / `20.0 km` (both sides) | `20.0 km` **VERIFIED** (M1, MoP 2024-09-17); `25.0 km` **UNVERIFIED** draft default | Every `20 km` on both sides of highways/expressways. |
| R-05 | Heavy-Duty (e-Bus / e-Truck) Spacing | `100.0 km` (each side) | **VERIFIED** (M1, MoP 2024-09-17) | Minimum `2 × 240 kW` station configuration along corridors. |
| R-06 | Minimum Charger Power Ratings | e-2W/e-3W: `12 kW`; e-4W: `50 kW` CCS-II; Heavy-Duty: `240 kW` (`>= 120 kW/gun`, `250–500 kW` station) | **VERIFIED** (M1, PM E-DRIVE EVPCS Guidelines `2025-09-26`) | Earlier draft cited `60 kW` for e-4W; final EVPCS sets `>= 50 kW` CCS-II. |
| R-07 | Minimum Gap to Existing Station (`min_gap_to_existing_m`) | `300.0 m` | **UNVERIFIED** | Heuristic buffer to avoid colocated cannibalisation on distinct parcels. |
| R-08 | Spatial Aggregation Hex Resolution (`hex_resolution`) | `H3` resolution `8` (~`0.46 km` edge) | **UNVERIFIED** for v2 RecSys (`DECISION_LOG D-009`) | Finer `res 9` may be needed for strict `1 km` 2030 urban grid checks. |
| R-09 | Per-Charger-Type Spatial Decay (`tau0_km`, `tau1_km`, `family`) | `LEV_AC_3_3` (`0.8/2.5 km`), `AC_7_4` (`1.2/4.0 km`), `DC_30` (`2.0/8.0 km`), `DC_60` (`3.0/12.0 km`), `DC_120` (`5.0/20.0 km`), `HD_DC_240` (`10.0/50.0 km`) | **UNVERIFIED** | Catchment decay radii per charger tier; needs empirical calibration from session OD data. |

### 2.2 Hardware & Grid Cost Benchmarks (`config/policy.yaml`, M2)

| ID | Cost Item | Benchmark Figure | Status & Source | Notes |
|---|---|---|---|---|
| C-01 | BEE Benchmark EVSE Cost — `12 kW` (LEVDC / LE AC-DC) | `₹1.60 lakh` (`₹13,333 / kW`) | **VERIFIED** (M2 — BEE Oct 2025 / MHI FAQ) | Official PM E-DRIVE hardware subsidy benchmark cap. |
| C-02 | BEE Benchmark EVSE Cost — `50 kW` (CCS-II) | `₹7.25 lakh` (`₹14,500 / kW`) | **VERIFIED** (M2 — BEE Aug 2022 cited in MHI Sept 2025 Guidelines) | Applies to `>= 50 kW` minimum EVPCS spec. |
| C-03 | BEE Benchmark EVSE Cost — `60 kW` (CCS-II) | `₹3.40 lakh` (`₹5,667 / kW`) | **VERIFIED** (M2 — BEE Oct 2025 Benchmark, incl. GST) | Commercial market turnkey `30–120 kW` DC hardware ranges `₹8,000–₹15,000 / kW` (**VERIFIED** M2). |
| C-04 | BEE Benchmark EVSE Cost — `100 kW` (CCS-II) | `₹11.68 lakh` (`₹11,680 / kW`) | **VERIFIED** (M2 — BEE Aug 2022 Benchmark) | High-power DC benchmark prior to Oct 2025 revision. |
| C-05 | BEE Benchmark EVSE Cost — `120 kW` (CCS-II) | `₹5.00 lakh` (`₹4,167 / kW`) | **VERIFIED** (M2 — BEE Oct 2025 Benchmark, incl. GST) | Tight subsidy cap vs commercial turnkey quotes. |
| C-06 | BEE Benchmark EVSE Cost — `240 kW` (CCS-II) | `₹8.00 lakh` (`₹3,333 / kW`) | **VERIFIED** (M2 — BEE Oct 2025 Benchmark, incl. GST) | Heavy-duty fast charging unit benchmark. |
| C-07 | Site Upstream Grid Upgrade Cap (by Station Capacity) | `<=50 kW`: `₹6.04L`; `<=100 kW`: `₹14.80L`; `<=150 kW`: `₹19.00L`; `>150 kW`: `₹24.00L` | **VERIFIED** (M2 — BEE / PM E-DRIVE Section 7 & Oct 2025 FAQs) | Covers DT, HT/LT cabling, switchgear, civil/fencing per station tier. |
| C-08 | `11 kV` HT Line Extension Cost per km | Overhead: `₹3.5L–₹6.5L / km` (default mid `₹5.0L`); Underground XLPE: `₹15L–₹30L+ / km` (default mid `₹22.5L`) | Range **VERIFIED** (M2 — SERC / State DISCOM Standard Cost Data); default midpoint & urban/rural split **UNVERIFIED** | Placeholder `config/costs.yaml` (`A-08`) still uses `₹9L–₹22L/km` until legacy cost catalogue is migrated or state SERC mode is chosen. |

### 2.3 Scoring Weights (`config/weights.yaml`)

| ID | Weight Key | Value | Status | Justification / Review Note |
|---|---|---|---|---|
| W-01 | `recsys_component_weights` (`demand_gap: 0.30`, `policy_spacing_gap: 0.25`, `traffic_corridor: 0.15`, `grid_readiness: 0.15`, `population_nightlights: 0.10`, `poi_suitability: 0.05`) | Sum = `1.00` | **UNVERIFIED** | Initial domain-balanced prior awaiting backtest / stakeholder calibration against utilization data. |

### 2.4 Candidate Universe v2 Thresholds (`config/policy.yaml` -> `candidate_v2`)

| ID | Parameter | Value | Status | Justification / Review Note |
|---|---|---|---|---|
| V2-01 | `cluster_dedupe_radius_m` | `75.0 m` | **UNVERIFIED** | Cross-source proximity merge radius preserving highest-priority `poi_type`. |
| V2-02 | `poi_type_priority` | `fuel_pump > parking > mall > bus_depot > transit_station > rest_area_food > hospital > urban_fill_poi > corridor_virtual` | **UNVERIFIED** | Operational suitability ranking when two candidate sources overlap within 75 m. |
| V2-03 | `corridor_step_km` / `corridor_snap_poi_m` | `5.0 km` / `500.0 m` | **UNVERIFIED** | Highway corridor sampling interval and eligible POI snap radius (`corridor_virtual` created when no POI within 500 m). |
| V2-04 | `near_road_max_m` & `corridor_adjacency_m` | `300.0 m` | **UNVERIFIED** | Road accessibility hard-filter threshold (`is_near_road`) and carriageway-side tagging window. |
| V2-05 | `grid_reachable_max_m` | `5,000.0 m` | **UNVERIFIED** | Upper distance bound to nearest OSM substation/transformer/plant for `grid_reachable = true`. |
| V2-06 | `urban_fill_min_pop_km2` | `1,500.0 / km²` | **UNVERIFIED** | WorldPop density cutoff defining populated H3 res-8 demand hexes checked for unserved POI fill. |

### 2.5 Phase 2 Demand Surface Assumptions (`config/policy.yaml` -> `demand_surface` & `config/weights.yaml` -> `demand_disaggregation_weights`)

| ID | Parameter / Rule | Value | Status & Source | Notes |
|---|---|---|---|---|
| D-01 | `demand_disaggregation_weights` (`a*pop + b*ntl + c*road + d*poi`) | `0.40 / 0.25 / 0.20 / 0.15` (sum = `1.00`) | **UNVERIFIED** | Initial spatial proxy weights within each district (min-max normalised `[0,1]` per district so hex shares sum strictly to `1.0`). |
| D-02 | Segment EV Energy Parameters (`2W`, `3W`, `4W`, `BUS`) | `2W`: `30 km * 0.035 kWh/km / 0.90 * 15% public`; `3W`: `80 * 0.08 / 0.90 * 40%`; `4W`: `40 * 0.13 / 0.92 * 35%`; `BUS`: `180 * 0.90 / 0.92 * 10%` | **UNVERIFIED** (`config/params.yaml`, `A-01`, `A-02`) | Flagged placeholder parameters from `evplan/demand/energy.py`; VAHAN `OTHER` grouped into `ev_demand_bus_truck` using `75 km * 0.25 kWh/km / 0.90 * 35% public` (**UNVERIFIED**) to conserve total district BOV stock cleanly. |
| D-03 | Mapped vs Unmapped RTO Coverage | `667` mapped districts (`6,122,873` EVs); `306,853` EVs in `is_unmapped=true` RTOs (`68` unmapped districts) | Observed (`core.v_ev_by_district`) | District hexes conserve exact VAHAN mapped totals (`is_unmapped=false`); unmapped statewide EVs (`4.77%` of total) are excluded from mapped district sums rather than guessed. |
| D-04 | Highway Corridor Public-Charging Factor & Session Energy | `public_charging_need_factor = 0.45`, `avg_kwh_per_corridor_charge = 18.0 kWh`, `toll_interpolation_max_km = 80.0 km` | **UNVERIFIED** | IDW toll PCU interpolation across driving corridor 5 km bins; fallback daily PCU by road class (`12,000 / 7,500 / 4,000 / 1,800`) used where no toll plaza sits within `80 km`. |
| D-05 | Corridor EV Traffic Share Progression | State 12-month VAHAN `flow / total_vehicles` (`2025-06`–`2026-05`) scaled by forecast growth over `4%/yr` base market growth (capped at `85%`) | Partially grounded (`core.forecast_history`, `forecast_engine/README.md`) | Fleet growth & `4%/yr` total-market assumption mirror `forecast_engine`; highway EV mix vs urban EV mix split remains **UNVERIFIED**. |

### 2.6 Phase 3 Supply, E2SFCA Accessibility & Compliance Thresholds (`config/policy.yaml` -> `supply_conventions`, `e2sfca`)

| ID | Parameter / Convention | Value | Status & Source | Notes |
|---|---|---|---|---|
| S-01 | Dual-Gun Cabinet Capacity Convention | `S_j_kw = SUM(LEAST(charger_rating_kw, COALESCE(connector_rating_kw, charger_rating_kw) * GREATEST(1, connector_count)))` | **UNVERIFIED** (`core.charger_units` inspection: `3,754` dynamic-sharing rows) | Prevents double-counting `60 kW` dual-gun CCS-II cabinets listed as `2 × 60 kW` connectors (`3,198` rows), while handling Bharat AC `3.3 kW` per gun properly. |
| S-02 | Station Deliverable kWh/day Factor & Uptime | `kwh_per_kw_day_factor = 8.28`, `station_uptime_default = 0.90` | **UNVERIFIED** (`evplan/demand/capacity.py`, `A-09`) | Derived from `eta = 0.92`, `rho* = 0.90`, `phi_pk = 0.10`. |
| S-03 | E2SFCA Road Circuity Factor | `1.3` (`d_road = 1.3 * d_haversine`) | **UNVERIFIED** (standard transport literature proxy) | Applied identically in both Step 1 (`R_j`) and Step 2 (`A_i`). |
| S-04 | E2SFCA Catchments (`radius_km` / `tau0_km` / `family`) | `urban_2w_3w`: `3.0 / 1.0 km`; `urban_4w`: `5.0 / 1.5 km`; `highway`: `25.0 / 5.0 km` (exponential decay) | **UNVERIFIED** | Exponential decay `f(d) = 1.0` for `d <= tau0`, smoothly decaying to `0.0` at `d = radius_km`, preserving strict monotonicity in added stations. |
| S-05 | Policy Compliance Scope (`urban_cluster_min_pop_km2`, `compliance_corridor_classes`) | Urban grid checked on `3 km × 3 km` cells with `WorldPop >= 1,500/km²`; Highway & HDV spacing (`25 km` / `100 km`) evaluated on `motorway` & `trunk` carriageways | **UNVERIFIED** scope; `highway_spacing_km` (`25 km` baseline / `20 km` M1 target) & `heavy_duty_spacing_km` (`100 km` M1) per `MoP 2024-09-17` | `fast_4w_min_kw = 22 kW` (**UNVERIFIED**); `highway_min_kw = 50 kW` & `hdv_station_min_kw = 240 kW / hdv_gun_min_kw = 120 kW` (**VERIFIED M1**). |

### 2.7 Phase 4 Site Scoring v2 & Optional Presence-Only Prior (`config/policy.yaml` -> `scoring_v2`, `config/weights.yaml` -> `ahp_pairwise_matrices` / `region_scoring_weights`)

| ID | Parameter / Model Element | Value / Rule | Status & Source | Notes |
|---|---|---|---|---|
| SC-01 | Region Type Cutoffs (`metro`, `urban`, `highway`, `rural`) | `metro >= 5,000/km²`, `urban >= 1,500/km²`, `highway` on `motorway`/`trunk` corridors, else `rural` | **UNVERIFIED** | Ensures percentile normalization `[p2, p98]` compares peers fairly within the same settlement/corridor regime. |
| SC-02 | Dwell Suitability by POI & Road Class Scores | `mall=0.95`, `rest_area_food=0.90`, `fuel_pump=0.85`, `parking=0.85`, `transit=0.80`, `bus_depot=0.75`, `hospital=0.70`, `urban_fill=0.60`, `corridor_virtual=0.40` | **UNVERIFIED** | Proxy for parking stay duration & commercial land readiness. |
| SC-03 | Grid Upgrade Cost Formula (BEE + SERC) | Station upstream tier (`₹14.80L` for `<=100 kW` ref; BEE Oct 2025 **VERIFIED** M2) + `11 kV` line extension (`₹5.0L/km` overhead for rural/highway vs `₹22.5L/km` urban/metro XLPE midpoints — **UNVERIFIED** split) | Upstream **VERIFIED** M2; line mode **UNVERIFIED** | Inverted & percentile-scaled to `[0, 1]` as `grid_readiness`. |
| SC-04 | AHP Pairwise Matrices & Entropy Blend (`60% AHP + 40% Entropy`) | Regional 7×7 Saaty matrices (`CR < 0.10`) blended with data Shannon entropy | **UNVERIFIED** expert priors | Full pairwise matrices, Consistency Ratios, and blended weights documented in `docs/recsys_ahp_and_weights.md`. |
| SC-05 | Optional `operator_prior` (LightGBM spatial-block CV) | Weight = `0.10` (`<= 0.10–0.15` cap); trained on `core.stations` vs random district background (`H3 res-4` spatial block CV) | **UNVERIFIED / REVEALED PREFERENCE ONLY** | Represents where historical CPOs clustered (explicitly NOT profitability or utilization success); excludes all station-derived proximity features to prevent target leakage. |

---

## RecSys v2 Optimizer Assumptions (Added Phase 5)

| ID | Parameter / Rule | Assumed Value | Verification Status | Source / Sensitivity Note |
|---|---|---|---|---|
| **O-01** | Stage A compliance default station mixes (`optimizer_v2.*_compliance_mix`) | Urban: `2×AC_7_4 + 1×DC_30` (`44.8 kW`); Highway: `1×DC_60` (`60 kW`); HDV: `2×HD_DC_240` (`480 kW`) | **UNVERIFIED** (urban/highway mix unit counts; `480 kW` HDV matches M1 `>=2×240 kW`) | Determines minimum capex per compliance gap closed in Stage A; fewer/smaller units close more gaps within fixed budget. |
| **O-02** | Stage A corridor gap matching radius (`corridor_candidate_match_radius_m`) | `1,500 m` buffer around `core.policy_gaps` highway/HDV LineStrings / corridor chain | **UNVERIFIED** | Controls which eligible roadside candidates qualify to fill a 25 km highway or 100 km HDV spacing gap. |
| **O-03** | Intra-district diversity minimum spacing (`min_district_separation_m`) | `500 m` between any two selected sites in the same district | **UNVERIFIED** | Prevents optimizer from clustering shortlists at adjacent parcels in dense metros. |
| **O-04** | Stage B per-district candidate & demand-hex pruning (`max_candidates_per_district`, `max_cells_per_district`) | `40` candidates, `120` demand hexes per district (residual district kWh scaled into top-120 hexes so total district demand is conserved) | **UNVERIFIED (computational SLA knob)** | Keeps single-state Stage B runs well below the `<60 s` budget while running `LazyGreedyPlacer` across 30+ districts. |
| **O-05** | Pilot district MILP validation hook bounds (`milp_pilot`) | `max_candidates = 14`, `max_cells = 30`, `time_limit_s = 15.0 s` | **UNVERIFIED (computational SLA knob)** | Keeps HiGHS exact MILP reference solve tractable for real-time optimality gap reporting against `LazyGreedyPlacer`. |
| **O-06** | Recommendation confidence tiers (`A` / `B` / `C`) | `A` = `score >= 0.65`, `grid_reachable`, `not needs_manual_check`, `nearest_existing_m >= min_gap_to_existing_m`; `B` = `score >= 0.40` & `not needs_manual_check`; else `C` | **UNVERIFIED** | Guides nodal officers on which sites need field verification (`B`/`C`) before tender release. |

---

## RecSys v2 Backtest & Validation Assumptions (Added Phase 6)

| ID | Parameter / Rule | Assumed Value | Verification Status | Source / Sensitivity Note |
|---|---|---|---|---|
| **B-01** | Spatial block holdout design (`h3_block_resolution`, `held_out_fraction`) | `H3 res-4` (`~22 km` parent cells), `20%` held out deterministically (`sha1(seed\|state_id\|h3_4) % 5 == 0`) | **UNVERIFIED (validation protocol)** | Prevents neighborhood spatial leakage while ensuring held-out station areas remain represented in the candidate pool (`dist_to_train_station_m >= 300 m`). |
| **B-02** | Proxy ground-truth validity (`hit_rate @ 500m / 1km`) | Existing active stations (`core.stations`) treated as spatial revealed siting targets | **UNVERIFIED (plausibility proxy only)** | Measures whether v2 recovers plausible commercial/operator charger locations from train-only supply, NOT true charger kWh utilization, revenue, or profitability. |
| **B-03** | Benchmark state budget for v1 vs v2 compliance comparison | `₹25 Crore` (`250,000,000 INR`) per state | **UNVERIFIED** | Standard fixed funding envelope used to normalize `% policy grids closed per ₹ Cr` and `% corridor km closed per ₹ Cr`. |
| **B-04** | Weight sensitivity draws (`monte_carlo_draws`, `weight_perturbation_frac`) | `200` uniform multiplicative draws of `±20%` (`[0.80, 1.20]`) re-normalized per region | **UNVERIFIED** | Quantifies Top-20 recommendation rank stability against AHP/Entropy weight uncertainty. |

## Optimizer v2 Anti-Clustering & Zero-Disparity Proposal Assumptions (Added 2026-12-16)

| ID | Parameter / Rule | Assumed Value | Verification Status | Source / Sensitivity Note |
|---|---|---|---|---|
| **OPT-01** | `min_district_separation_m` | `1,200 m` (urban/district minimum separation between any two newly recommended stations) | **UNVERIFIED** | Aligns with 1 km × 1 km MoP 2030 urban grid rule so new installations do not stack inside the same neighborhood cell (`1 site per H3 res-8 hex`). |
| **OPT-02** | `min_corridor_separation_m` | `10,000 m` (minimum distance between corridor sites placed along highway gaps) | **UNVERIFIED** | Prevents consecutive highway corridor stations from bunching at adjacent exits within a 20 km compliance span. |
| **OPT-03** | `stage_a_budget_share_cap` | `0.60` (`60%` max compliance share per district budget; balanced with Stage B efficiency) | **UNVERIFIED** | Prevents Stage A compliance-only placements from starving Stage B E2SFCA fast-charging demand hubs in metros. |
| **OPT-04** | District equity bounds (`district_min_budget_share`, `district_max_budget_share`) | `2.5%` floor / `22%` ceiling per active-deficit district (when ≥5 districts have unmet gap) | **UNVERIFIED** | Guarantees statewide spatial fairness instead of collapsing budget into 3–5 highest-ratio districts. |
| **OPT-05** | `proposal_v2.residual_disparity_target` | `2%` residual unmet share for 100%-disparity State Proposal sizing | **UNVERIFIED** | Computes real site-backed zero-disparity proposal builds (`policy gaps + capacity deficit`) before MHI budget constraint is applied. |
| **OPT-06** | `feeder_tap_cap_km` & soft `grid_reachable` | `3.0 km` max billed 11 kV tap-off; `not grid_reachable` sets `needs_manual_check=true` (Tier B/C) rather than excluding rural/eastern sites | **UNVERIFIED** | `india_electricity_final.csv` omits local DISCOM 11 kV village feeders; hard-excluding `>5 km` from OSM HV substations previously wiped out `97,055` valid road-adjacent rural/eastern sites nationwide. |



