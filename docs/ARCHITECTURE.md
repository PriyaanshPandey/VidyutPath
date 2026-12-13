# ARCHITECTURE.md

Module responsibilities: `IMPLEMENTATION_GUIDELINES.md §2`. Math: `METHODOLOGY.md`.

## 1. Data flow
```
raw sources ──► data (ingest/validate/dedup) ──► snapshot (Parquet/DuckDB, PostGIS optional)
        │
        ├─► spatial (H3 cells, road graph, tau matrices)
        ├─► demand (D, Q, cell demand, scenarios)
        └─► gap (coverage, E2SFCA, flow LP, gap vector)           ──► national map layers
                          │
                          ▼
   sites (candidates, filters, pruning) ─► costs ─► placement (A1..A5, shared evaluator)
                          │                                   │
                          ▼                                   ▼
               alloc_city (benefit curves) ◄─────── increments + ledger
                          │
                          ▼
               alloc_state (α-fair national split) ──► caps back down ──► placement at B_c
                          │                                   │
                          └────────── reconciliation ◄────────┘
                          ▼
                  evaluate (metrics, fairness, explanation) ─► api ─► web (MapLibre dashboard)
```
## 2. Execution of a plan request
1. Validate request (budget ₹, scenario id, policy: α, ε_cov, ε_eq, floors).
2. Load snapshot + config → compute/lookup cached gap vectors (state, city, year).
3. Build/lookup city benefit curves (greedy trace per city; cached by content hash).
4. L1 split → L2 split → city placement (router chooses greedy / greedy+swap / MILP by instance size) → ledger.
5. Reconciliation loop (≤3 rounds).
6. Evaluate, explain, persist (`run_id`), return summary; heavy steps run as background job with progress events.

## 3. Storage
Parquet + DuckDB for analytics and caching (default, zero-ops); PostGIS optional for spatial serving at scale; object store for result bundles. Travel-time matrices as sparse `.npz` per city. Vector tiles / GeoJSON for map layers.

## 4. Technology choices (candidates → chosen by need)
Python 3.11; pandas/NumPy/SciPy sparse; GeoPandas/Shapely/pyproj; OSMnx (graph acquisition) + SciPy `csgraph` for travel times (NetworkX only for validation); `h3`; optimisation: HiGHS (`highspy`) primary, PuLP/Pyomo modelling layer, OR-Tools CP-SAT cross-check, `cvxpy` for L1, `pymoo` for NSGA-II, `optuna` for tuning; `pandera`/pydantic; FastAPI + uvicorn; React + TypeScript + Vite + MapLibre GL + a chart library; `pytest`, `hypothesis`; `structlog`; `jupytext`, `nbmake`. Each is replaceable behind the module interfaces.

## 5. Non-functional
Latency: cached gap/map layers <1 s; city plan (M) <60 s; national plan <~2 min with cached curves. Determinism via seeds + hashes. Observability via structured logs + run manifests. Security: read-only data API, no user PII, input validation.

## 6. UI information architecture
National map (chargers, accessibility, gaps) → budget panel → state table (allocation, units by type, indicators) → city table → city map with recommended sites → site card (explanation, cost breakdown, alternatives, robustness) → scenario compare, fairness panel, data-quality panel. Provenance badges (OBS/FCST/ASSUM/MODEL/SYNTH) on every number.

## 7. Failure modes handled
Missing grid data (flag), no road path (credit 0), infeasible coverage floor (slack), solver timeout (best incumbent + gap), unmapped RTO (quarantine), budget below cheapest increment (explicit 409 with minimum feasible).

## 8. Scalability roadmap
Nationwide: precompute city curves nightly; shard by state; PostGIS + tiles; incremental data refresh; add corridors (range-based coverage), villages, multi-period phasing, opex/NPV, real utilisation data calibration, DISCOM feeder-level capacity.
