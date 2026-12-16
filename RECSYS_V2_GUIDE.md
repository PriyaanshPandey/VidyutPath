# URJA-X Recommendation Engine v2 — Non-Technical & Complete File Guide

Welcome! This guide explains **how India's EV Charger Site Recommendation Engine (v2)** works from start to finish in plain everyday language — no advanced math or coding background needed — followed by a visual flowchart, the open-source tools powering it, and a complete map of every file created during Phases 0–8.

---

## 1. What Does Recommendation Engine v2 Do? (In Plain English)

Imagine you are planning where to install new electric-vehicle chargers across a state like Maharashtra or Karnataka on a fixed government budget:
- If you only place chargers in rich metro neighborhoods, **highways and rural towns stay unserved** and fail official government spacing rules.
- If you only guess evenly across a map grid, you might recommend a point **deep in a forest or 15 km away from any power line**, or right next door to an existing charger.

**RecSys v2 solves this step by step across the whole country (`245,051` real candidate locations across all `36` States/UTs):**
1. **Collects Real Places (`Phase 1`):** Gathers fuel pumps, parking lots, malls, bus depots, metro/railway stations, highway rest areas, and corridor stops (`core.candidate_sites_v2`), removes duplicates within 75 metres, checks satellite population/nightlights/grid distance, and flags places too far from roads or electricity substations instead of silently deleting them.
2. **Measures Real Local Demand (`Phase 2`):** Takes actual EV registrations from government VAHAN data (`2W`, `3W`, `4W`, `Buses/Commercial`) and spreads them realistically across hexagon neighbourhoods (`H3` ~0.46 km hexagons) using population density, nightlights, road length, and shops (`core.demand_hex`) plus 5 km highway slices using FASTag toll traffic (`core.demand_corridor_seg`).
3. **Finds Who Already Has Chargers & Checks Government Rules (`Phase 3`):** Evaluates how easily EV drivers can reach the `26,529` existing active stations (`E2SFCA` spatial accessibility -> `core.gap_hex`), and highlights exact **red policy gaps** (`core.policy_gaps`) where cities lack a station per grid cell or highways miss a fast charger within 25 km (or 100 km for heavy-duty trucks/buses).
4. **Scores Every Candidate Transparently (`Phase 4`):** Gives each eligible place a 0–100% score (`core.site_scores`) tailored to whether it sits in a Metro, Urban town, Rural block, or Highway — and generates **3 plain-English reasons** (for example: *"Closes 25 km highway gap"* or *"High unmet demand"*).
5. **Picks the Best Mix Within Budget (`Phase 5`):** Uses a **"Compliance-First, Then Efficiency"** two-step optimizer (`evplan/recsys/optimizer_v2.py`):
   - **Stage A (Policy Rules First):** Closes as many uncovered city grid squares and highway stretches as affordably possible.
   - **Stage B (Maximum EV Demand per Rupee):** Spends the rest of the budget picking sites that serve the most leftover EV demand per rupee spent, choosing the right charger mix (`AC 7.4 kW` / `DC 30 kW` / `DC 60 kW` / `Heavy-Duty 240 kW`), estimating electricity grid hookup costs, and spacing sites at least 500 m apart so they never crowd one block.
6. **Proves It Works (`Phase 6`):** Hides 20% of real existing stations across regions, asks v2 to rediscover them blindly from the remaining data, and benchmarks v2 against older heuristics, exact mathematical optimization (`HiGHS MILP`), and 200 sensitivity stress tests.
7. **Powers Live Dashboards, Reports & Automatic Map Updates (`Phase 7`):** Connects to the web map (showing demand, gap hexes, red policy gaps, and clickable green site pins with scores & reasons), exports ready-to-tender project reports (`DPRs` / `CSV` / `GeoJSON`), and automatically updates & excludes areas the moment an officer marks a charger built!

---

## 2. How the Recommendation Pipeline Works (Visual Flowchart)

```mermaid
flowchart TD
    IN["1. Open Data on Disk (VAHAN EVs, Fuel Pumps, OSM Roads & POIs, Substations, WorldPop, VIIRS Nightlights, Toll Traffic)"] --> P1

    P1["Phase 1: Candidate Universe (245,051 Sites) -> core.candidate_sites_v2"]
    P2["Phase 2: Demand Surface (541,788 Urban Hexes + 252,678 Highway Segments) -> core.demand_hex"]
    P1 --> P3
    P2 --> P3

    P3["Phase 3: Supply, E2SFCA Accessibility & Policy Gaps (21,007 Red Policy Gaps) -> core.gap_hex & core.policy_gaps"]
    P3 --> P4

    P4["Phase 4: Transparent Scoring (AHP + Entropy + H3-4 Revealed Preference) -> core.site_scores"]
    P4 --> P5A

    subgraph OPT["Phase 5: Two-Stage Budget Optimizer (core.recommendations)"]
        P5A["Stage A: Compliance First (Urban Grid Set Cover + Highway Chainage DP)"] --> P5B["Stage B: Efficiency Next (LazyGreedy Demand/Rupee + Charger Mix + 500 m Spacing)"]
        P5B --> P5M["HiGHS Exact MILP Pilot Check (Reports Optimality Gap %)"]
    end

    OPT --> UI["Phase 7: UX Control Room Map, Popups & Offline DPR / CSV / GeoJSON Export"]
    UI -->|"Nodal Officer marks site Completed"| STN["Updates core.stations & Clears Supply Cache (300 m area excluded on next run)"]
    STN --> P3
```

### How the Government Workflow Runs in the Web App

```mermaid
flowchart LR
    S["State Nodal Officer opens Map & Checks Gaps"] --> PROP["Submits Budget Proposal"]
    PROP --> MHI["Ministry (MHI) Allocates State Budget"]
    MHI --> WRK["Worker Runs RecSys v2 & Generates DPR PDFs"]
    WRK --> DASH["Green Recommended Sites Appear on State Map"]
    DASH -->|"Officer Clicks Pin"| POP["Sees Score, Reasons, Charger Mix, Cost, Grid Tier, Manual Check Flag"]
    DASH -->|"Marks Built"| DONE["Updates Live Station Map & Refreshes Capacity"]
```

---

## 3. Tech Stack Used (In Simple Terms)

All tools are **100% free and open-source**, running locally without cloud subscriptions or paid APIs.

| Tool / Library | Category | Plain-English Role |
|---|---|---|
| **PostgreSQL 16 + PostGIS 3.4** | Spatial Database | Stores all stations, roads, boundaries, hexes, and recommendations and calculates exact geographic distances cleanly. |
| **Alembic + SQLAlchemy** | Database Versioning | Tracks database table changes safely step-by-step (`0015` to `0019`) without ever corrupting existing data. |
| **Uber H3 (`h3`)** | Spatial Grid | Divides India into equal ~0.46 km wide hexagons (`res 8`) for demand modeling and ~22 km blocks (`res 4`) for fair testing. |
| **GeoPandas, Shapely, Pyogrio, Rasterio** | Map & Satellite Math | Reads highway maps and samples 1 km population & 500 m nightlights GeoTIFF imagery directly off disk. |
| **SciPy (`cKDTree`) & NumPy / Pandas** | Fast Neighbor Search | Computes nearest distances between thousands of hexes and stations in milliseconds rather than hours. |
| **AHP + Shannon Entropy** | Fair Weighting | Combines structured policy judgment (`60%`) with real data variation (`40%`) across Metro, Urban, Rural, and Highway regions. |
| **LightGBM** | Machine Learning (Optional Prior) | Learns where historical charger operators chose sites (strictly capped at `10%` weight and trained with spatial holdouts). |
| **HiGHS (`highspy`) & `LazyGreedyPlacer`** | Mathematical Optimization | Picks the highest-value charger mix per rupee under strict budgets and proves how close fast heuristics are to exact mathematical optimality. |
| **FastAPI + Pydantic + Uvicorn** | Backend Web API | Exposes clean, documented REST endpoints (`/recommend/run`, `/gaps`, `/compliance`, `/export`) and checks every output format automatically. |
| **React + TypeScript + MapLibre GL + Tailwind** | Frontend Control Room | Renders the interactive all-India map, red policy gaps, demand hexes, and green site recommendation popups in the browser. |
| **ReportLab & Matplotlib** | Reports & Charts | Builds offline printable DPR PDFs per site and generates validation comparison charts. |
| **Pytest, Ruff & Mypy** | Automated Quality Checks | Automatically checks code logic, formatting, database integrity, and end-to-end API flows before every milestone. |

---

## 4. Every File Created or Updated & Its Role

### A. Core Recommendation Engine Modules (`evplan/recsys/`)
| File | What It Does |
|---|---|
| `evplan/recsys/__init__.py` | Package entry exposing RecSys v2 contracts and helpers. |
| `evplan/recsys/schemas.py` | Freezes the exact output shape (`RecommendedSite`) and validates `config/policy.yaml` & `config/weights.yaml` rules (sum-to-1 checks, bounds). |
| `evplan/recsys/candidates_v2.py` | Phase 1 builder: extracts fuel pumps, OSM POIs, 5 km corridor stops, and urban fill points; clusters within 75 m; enriches from PostGIS/rasters; sets 5 hard-filter flags (`core.candidate_sites_v2`). |
| `evplan/recsys/demand_surface.py` | Phase 2 builder: spreads VAHAN district EVs onto H3 res-8 hexes (`core.demand_hex`) and highway corridors (`core.demand_corridor_seg`) across `2026`, `2027`, `2030`, with `get_demand()`. |
| `evplan/recsys/access.py` | Phase 3 builder: calculates real station power (dual-gun rule), runs fast vectorized E2SFCA accessibility (`core.gap_hex`), detects MoP grid/highway/HDV compliance gaps (`core.policy_gaps`), and builds the 36-state scorecard. |
| `evplan/recsys/scoring.py` | Phase 4 scorer: calculates 7 percentile-scaled criteria, AHP + Entropy weights per region, leakage-free H3-4 LightGBM `operator_prior`, exclusion tags, and top-3 English `reason_codes` (`core.site_scores`). |
| `evplan/recsys/optimizer_v2.py` | Phase 5 planner (`run_state_placement_v2`): Stage A urban set cover + 1D highway/HDV Dynamic Programming, Stage B `LazyGreedyPlacer` + segment charger mix + BEE/SERC `spare_kw`-first cost + `500 m` spacing + HiGHS MILP pilot optimality check (`core.recommendations`). |
| `evplan/recsys/backtest.py` | Phase 6 validation suite (`--states MH,KA,UP`): 20% H3 res-4 spatial holdout backtest, `ux_service`/population/random baselines, v2 vs v1 compliance/₹ Cr, 3-district MILP check, 200-draw sensitivity, ablations, charts & report writer. |
| `evplan/recsys/service_helpers.py` | Thread-safe station supply cache & invalidation, DB read queries for API endpoints, offline reverse geocoding (`core.stations` + admin boundaries), and DPR/CSV/GeoJSON serialization. |
| `evplan/recsys/ux_hooks.py` | Non-intrusive bridge syncing MHI UX allocations and nodal officer completions between `ux_service` and PostgreSQL `core.stations` + supply cache. |

### B. Configuration, Benchmarks & Memory (`config/`, Root, `docs/`)
| File | What It Does |
|---|---|
| `config/policy.yaml` | Single source of truth for MoP/PM E-DRIVE spacing, BEE Oct 2025/Aug 2022 hardware/grid cost tiers, decay curves, E2SFCA catchments, optimizer bounds, and backtest parameters. |
| `config/weights.yaml` | Regional AHP pairwise matrices (`metro`, `urban`, `rural`, `highway`), `60/40` AHP-Entropy blend settings, demand disaggregation weights, and computed regional weights. |
| `docs/ASSUMPTIONS.md` | Master register explicitly separating verified MoP/BEE rules (`VERIFIED`) from unconfirmed heuristics (`UNVERIFIED`: `R-*`, `V2-*`, `D-*`, `S-*`, `SC-*`, `O-*`, `B-*`). |
| `context.md` | Living engineering log updated at the end of every phase (tables, scripts, runtimes, open issues). |
| `RECSYS_V2_GUIDE.md` *(this file)* | Plain-English guide, visual flowcharts, tech stack, and full file directory for Recommendation Engine v2. |

### C. Database Migrations (`db/migrations/versions/`)
| File | Tables Created (with Spatial `GIST` & Lookup Indexes) |
|---|---|
| `0015_core_candidate_sites_v2.py` | `core.candidate_sites_v2` (`245,051` enriched nationwide candidates). |
| `0016_core_demand_surface.py` | `core.demand_hex` (`541,788` H3-8 demand cells) and `core.demand_corridor_seg` (`252,678` 5 km corridor segments). |
| `0017_core_supply_gaps_and_compliance.py` | `core.gap_hex` (`541,788` E2SFCA gap rows), `core.policy_gaps` (`21,007` uncovered urban/highway/HDV gaps), `core.policy_compliance_scorecard` (`36` States/UTs). |
| `0018_core_site_scores.py` | `core.site_scores` (`490,102` regionalized scored & flagged candidate-horizon rows). |
| `0019_core_recommendations.py` | `core.recommendation_runs` (run summaries & MILP gap metadata) and `core.recommendations` (ranked `RecommendedSite` rows per run). |

### D. Backend API, Worker & Frontend Integration (`api/`, `pipeline/`, `ux_service/`, `web/`)
| File | Role in Phase 7 Integration |
|---|---|
| `api/planner_engine.py` | Keeps legacy `run_state_placement` (v1) working and adds `run_state_placement_v2(...)`. |
| `api/schemas.py`, `api/services.py`, `api/routers.py` | Exposes `POST /recommend/run`, `GET /recommend/{run_id}`, `GET /recommend/{run_id}/export?fmt=csv\|geojson\|dpr`, `GET /gaps/{state}`, `GET /compliance/{state}`, and triggers `invalidate_supply_cache` on station completion. |
| `pipeline/worker.py` | Executes `run_state_placement_v2` automatically when MHI approves a state budget, pushes `RecommendedSite` shortlists to `app.sites`, queues DPR PDFs, and clears cache on recompute. |
| `pipeline/dpr.py` | Generates per-site tender PDFs joining `core.candidate_sites_v2` with offline reverse-geocoded address text, expected demand, and policy justification lines. |
| `ux_service/app.py` | Triggers background RecSys v2 shortlists when central allocations confirm and syncs UX completed sites into `core.stations` + cache invalidation. |
| `web/src/ux/api.ts` & `web/vite.config.ts` | Adds typed frontend fetchers and Vite dev proxies for `/recommend`, `/gaps`, and `/compliance`. |
| `web/src/ux/pages/ControlRoom.tsx` & `web/src/ux/components/ControlRoomMap.tsx` | Adds toggleable map layers (`Demand Hexes`, `Gap Hexes`, red `Policy Gaps`, `Recommended Sites v2`) and interactive site click popups showing score, reason codes, charger mix, cost, grid tier, and `needs_manual_check` flag. |

### E. Validation Reports, Charts, Notebooks & Visual GeoJSONs (`docs/`, `results/`, `notebooks/`, `data/quality/`)
| File | What It Contains |
|---|---|
| `docs/recsys_audit.md` | Phase 0 baseline audit of DB schemas, null rates, coordinate quality, and demand paths. |
| `docs/recsys_candidates_v2_report.md` | Phase 1 national candidate extraction counts by source, state, and hard-filter flags. |
| `docs/recsys_demand_v2_notes.md` | Phase 2 demand surface build stats and RTO/corridor limitations. |
| `docs/recsys_compliance_scorecard.md` | Phase 3 state-by-state baseline compliance table (`urban_grid`, `highway`, `hdv`). |
| `docs/recsys_ahp_and_weights.md` | Phase 4 regional AHP pairwise matrices, Consistency Ratios, Shannon entropy, and blended weights. |
| `docs/validation_report.md` | Phase 6 validation proof report (hit rates, `v2` vs `v1` compliance per ₹ Cr, 3-district MILP gaps, sensitivity, ablations, limitations). |
| `docs/methodology_recsys.md` | Phase 8 complete methodology specification, verified citations, nodal-officer SOP, 3-minute demo script, and full `UNVERIFIED` register. |
| `results/backtest_summary.json` & `results/*.csv` | Reproducible machine-readable CSV/JSON tables (`backtest_metrics.csv`, `policy_compliance_v2_vs_v1.csv`, `milp_pilot_gaps.csv`, `sensitivity_summary.csv`, `sensitivity_draws.csv`, `ablation_metrics.csv`). |
| `results/chart1_hit_rate_bars.png`, `chart2_compliance_per_rupee.png`, `chart3_rank_stability.png` | Three judge-ready charts visualizing backtest hit rates, `v2` vs `v1` policy efficiency per rupee, and Top-20 Monte Carlo stability. |
| `notebooks/recsys_v2_top50_state_plot.ipynb` | Executed Jupyter notebook plotting the Top-50 scored 2030 sites across Maharashtra. |
| `data/quality/demand_map_{metro_bangalore,rural_barmer}_2030.geojson` | Sample exported H3-8 demand & corridor GeoJSON maps for visual GIS verification. |

### F. Automated Tests (`tests/`)
| Test File | What It Verifies |
|---|---|
| `tests/unit/test_recsys_schemas.py` | Config validation, weights summing to `1.0`, decay bounds, `RecommendedSite` contract guards. |
| `tests/db/test_recsys_phase1_candidates_v2.py` | Nationwide `>= 50,000` candidates (`245,051`), 0 outside-India rows, `<5%` nulls, 3-district checks (`Pune`, `Bangalore`, `Varanasi`). |
| `tests/db/test_recsys_phase2_demand_surface.py` | Exact `<0.1%` district EV demand conservation and `get_demand()` scenario outputs. |
| `tests/db/test_recsys_phase3_access_and_compliance.py` | E2SFCA monotonicity (adding stations never increases gap score), synthetic gap detection, 36-state scorecard. |
| `tests/db/test_recsys_phase4_scoring.py` | Deterministic & monotonic scoring, regional AHP `CR < 0.10`, leakage-free prior, all `490,102` scored rows. |
| `tests/db/test_recsys_phase5_optimizer_v2.py` | Exact known-optimum urban set cover & corridor DP tests, HiGHS MILP gap check, budget invariant, `<60 s` DB run, idempotency. |
| `tests/db/test_recsys_phase6_backtest.py` | Zero-overlap H3 res-4 splits, exact hit-rate & `ux_service` math, 200-draw sensitivity, end-to-end Goa charts/report test. |
| `tests/db/test_recsys_phase7_api_and_e2e.py` | `<90 s` API + E2E workflow (`POST /recommend/run`, `/export?fmt=csv|geojson|dpr`, `/gaps`, `/compliance`, worker v2 shortlist, DPR PDF, completed station 300 m exclusion). |

---

## 5. Handy Commands (Quick Reference)

```bash
# Run recommendation engine for a state (e.g., Maharashtra, ₹25 Cr, FY 2030 base)
python -m evplan.recsys.optimizer_v2 --state Maharashtra --budget-inr 250000000 --horizon-year 2030 --scenario base

# Reproduce full Phase 6 validation proof & charts across MH, KA, UP
python -m evplan.recsys.backtest --states MH,KA,UP

# Run all Recommendation Engine v2 automated tests
pytest -q tests/unit/test_recsys_schemas.py tests/db/test_recsys_*.py
```
