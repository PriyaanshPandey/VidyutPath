# API_DESIGN.md (FastAPI, JSON, versioned `/v1`)

| Method & path | Purpose |
|---|---|
| `GET /v1/health` | liveness, data snapshot id, version |
| `GET /v1/data/quality` | validation report summary |
| `GET /v1/map/chargers?bbox=&type=` | deduplicated stations (GeoJSON) |
| `GET /v1/map/accessibility?region=&year=` | H3 cells with Acc, cov, unmet (GeoJSON/tiles) |
| `GET /v1/gaps/states?year=&scenario=` | gap vectors with P10/P50/P90 |
| `GET /v1/gaps/states/{s}/cities` | city gap vectors |
| `POST /v1/plans` | body: `{budget_inr_cr, scenario, design_year, policy:{alpha, eps_cov, eps_eq, floors}, seed}` → `{run_id, status}` (async job) |
| `GET /v1/plans/{run_id}` | status, progress, summary (ledger totals, invariants OK) |
| `GET /v1/plans/{run_id}/states` | ranked states: budget, units by type, ΔΣ, Δcoverage, indicators, rationale |
| `GET /v1/plans/{run_id}/states/{s}/cities` | same for cities |
| `GET /v1/plans/{run_id}/cities/{c}/sites` | sites: coords, type mix, units, cost breakdown, demand served, coverage/access gain, feasibility, priority, explanation id |
| `GET /v1/plans/{run_id}/sites/{id}/explain` | explanation payload (`METHODOLOGY §12`) |
| `GET /v1/plans/{run_id}/ledger` | line-item cost ledger (roll-up verified) |
| `POST /v1/scenarios/compare` | list of plan requests → comparison table |
| `GET /v1/methods/weights?level=` | weighting comparison and stability results (from saved experiments) |
| `GET /v1/experiments/{nb}` | saved notebook results (read-only) |

## Schemas (excerpt)
`PlanRequest`, `StateAllocation{state, budget_inr, units_by_type{}, delta_sigma, delta_cov, gaps{cap,cov,acc,eff}, share_of_budget, rationale[], provenance}`, `SiteRecommendation{site_id, lat, lon, units_by_type{}, cost{site,grid,equipment,total}, served_kwh_day, delta_cov, delta_acc, feasibility{road,grid,land,flags[]}, priority_rank, inclusion_frequency, explain_id}`.
Errors: 422 validation, 404 unknown id, 409 `INFEASIBLE_BUDGET` (includes minimum feasible budget), 500 `SOLVER_ERROR` (includes best incumbent if any). Responsibilities: API validates, delegates, serialises; no modelling logic in routers.
