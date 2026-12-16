# Phase 2 Demand Surface (`core.demand_hex` & `core.demand_corridor_seg`) — Build & Limitations

- **Runtime:** `162.12 s`
- **Horizon years materialized:** `[2026, 2027, 2030]`
- **`core.demand_hex` rows:** `541,788` (`180,596` unique H3 res-8 hexes across `667` mapped VAHAN districts + all districts)
- **`core.demand_corridor_seg` rows:** `252,678` (`6,023` named highway/road corridors, 5 km bins)
- **Max District EV Conservation Error:** `0.000000%` (`< 0.1%` SLA)

## Limitations & Open Assumptions
1. **Unmapped RTOs (`126 / 1,372` RTOs, `306,853` EVs):** `core.v_ev_by_district` preserves unmapped/statewide EVs cleanly under `is_unmapped = true`; mapped districts (`667`) conserve exact VAHAN mapped totals rather than inventing synthetic district allocations for those `306,853` EVs.
2. **Uniform Intra-State Growth Multipliers:** Future horizon years (`2027`, `2030`) apply state-level `forecast_engine` multipliers equally across districts within each state.
3. **Unverified Proxy Weights & Energy Priors (`docs/ASSUMPTIONS.md`):** Dasymetric weights (`0.40 pop + 0.25 NTL + 0.20 road + 0.15 POI`), `daily_km`, `kwh_per_km`, `public_share` (`config/params.yaml`), `OTHER` -> `ev_demand_bus_truck` energy parameters, and corridor `public_charging_need_factor = 0.45` / `18.0 kWh/charge` remain marked `UNVERIFIED`.
4. **Toll Interpolation Sparsity:** Corridor segments beyond `80 km` from any `FULL_TRAFFIC` toll plaza fall back to unverified road-class daily PCU averages (`motorway=12,000`, `trunk=7,500`, `primary=4,000`, `secondary=1,800`).
