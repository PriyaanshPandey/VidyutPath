"""End-to-end 3-level national -> state -> city hierarchical EV planner with reconciliation & I1-I4 checks."""

from __future__ import annotations

import pickle
import re
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd
from scipy import sparse

from evplan.alloc_city import BenefitCurve, benefit_curve, merge_city_curves, split_state
from evplan.alloc_state.allocator import split_national
from evplan.config import load_config
from evplan.config.models import PolicyConfig, RunConfig
from evplan.costs import Ledger
from evplan.data import load_all
from evplan.demand import (
    aggregate_demand_by_group,
    linear_unit_capacity,
    public_energy_demand,
    station_effective_supply,
)
from evplan.exceptions import InvariantViolation
from evplan.forecast import ForecastPathway, load_forecast_bundle, state_growth_multipliers
from evplan.placement import (
    Increment,
    LazyGreedyPlacer,
    PlacementInstance,
    PlacementParams,
    PlacementResult,
)
from evplan.placement.evaluate import compute_site_costs_and_ledger
from evplan.sites import build_or_load_real_candidates
from evplan.spatial import make_decay_fn

CRORE_TO_INR = 100.0 * 100.0 * 1000.0
KM_PER_DEG_LAT = 111.32


def _norm_dist(val: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(val or "").lower())


DEG_TO_RAD = np.pi / 180.0
EARTH_RADIUS_KM = 6371.0


@dataclass
class NationalPlanResult:
    """Full hierarchical 36-state plan with city allocations, site results, ledger, and invariant report."""

    run_id: str
    scenario: str
    tier: str
    alpha: float
    requested_budget_inr: float
    total_spend_inr: float
    residual_unspent_inr: float
    reconciliation_rounds: int
    state_summary: pd.DataFrame
    city_summary: pd.DataFrame
    city_budgets: dict[str, float]
    city_instances: dict[str, PlacementInstance]
    city_results: dict[str, PlacementResult]
    ledger: Ledger
    invariants: dict[str, bool] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class PreparedNationalContext:
    """Precomputed 36-state benefit curves & district instances for sub-second interactive re-allocation."""

    run_cfg: RunConfig
    scenario: str
    tier: str
    cost_multiplier: float
    state_codes: list[str]
    state_names: dict[str, str]
    d_states: dict[str, float]
    sigma0_states: dict[str, float]
    state_curves: dict[str, BenefitCurve]
    state_city_ids: dict[str, list[str]]
    city_to_state: dict[str, str]
    city_max_curves: dict[str, BenefitCurve]
    city_instances: dict[str, PlacementInstance]
    city_full_results: dict[str, PlacementResult]
    city_centers: dict[str, tuple[float, float]]
    city_existing_counts: dict[str, int]
    target_year: int = 2026
    forecast_pathway: str = "base"


def _types_dataframe(cfg: RunConfig) -> pd.DataFrame:
    rows = []
    for cname, spec in cfg.charger_types.charger_types.items():
        eq = cfg.costs.equipment_costs[cname]
        rows.append(
            {
                "charger_type": cname,
                "power_kw": float(spec.power_kw),
                "q_kwh_day": float(linear_unit_capacity(cname, cfg)),
                "groups": list(spec.compatible_groups),
                "c_eq_inr": float(eq.unit_cost_inr + eq.install_inr),
                "max_units_per_site": int(spec.max_units_per_site),
            }
        )
    return pd.DataFrame(rows)


def _build_city_placement_instance(
    *,
    city_id: str,
    state_code: str,
    center_lat: float,
    center_lon: float,
    d_groups: dict[str, float],
    existing_stations_df: pd.DataFrame,
    budget_cap_inr: float,
    n_cells: int,
    n_candidates: int,
    types_df: pd.DataFrame,
    cfg: RunConfig,
    policy: PolicyConfig,
    cost_multiplier: float,
    seed: int,
    is_urban: bool,
    real_cands_sub: pd.DataFrame | None = None,
) -> PlacementInstance:
    rng = np.random.default_rng(seed)
    span_deg = 0.055 if is_urban else 0.14

    if real_cands_sub is not None and not real_cands_sub.empty:
        c_src = real_cands_sub.head(max(6, n_candidates)).copy().reset_index(drop=True)
        cand_lats = c_src["lat"].to_numpy(dtype=float)
        cand_lons = c_src["lon"].to_numpy(dtype=float)
        cands_df = pd.DataFrame(
            {
                "site_id": [f"{city_id}::{str(sid)}" for sid in c_src["site_id"]],
                "site_name": c_src["site_name"].astype(str).tolist(),
                "parcel_type": c_src["parcel_type"].astype(str).tolist(),
                "lat": cand_lats,
                "lon": cand_lons,
                "grid_dist_m": c_src["grid_dist_m"].to_numpy(dtype=float),
                "spare_kw": c_src["spare_kw"].to_numpy(dtype=float),
                "bays_max": c_src["bays_max"].to_numpy(dtype=int),
                "region_multiplier": c_src["region_multiplier"].to_numpy(dtype=float),
                "pop_density_km2": c_src["pop_density_km2"].to_numpy(dtype=float),
                "ntl_radiance": c_src["ntl_radiance"].to_numpy(dtype=float),
                "nearest_toll_km": c_src["nearest_toll_km"].to_numpy(dtype=float),
                "nearest_toll_daily_pcu": c_src["nearest_toll_daily_pcu"].to_numpy(dtype=float),
            }
        )
        # Anchor demand cells around real POI locations + district center using WorldPop weights
        pop_w = np.maximum(20.0, c_src["pop_density_km2"].to_numpy(dtype=float))
        anchors_lat = np.concatenate([[center_lat], cand_lats])
        anchors_lon = np.concatenate([[center_lon], cand_lons])
        pick = rng.integers(0, len(anchors_lat), size=n_cells)
        cell_lats = anchors_lat[pick] + rng.normal(0.0, 0.015, size=n_cells)
        cell_lons = anchors_lon[pick] + rng.normal(0.0, 0.015, size=n_cells)
        base_pop_w = np.concatenate([[float(np.mean(pop_w))], pop_w])[pick]
        weights = base_pop_w / max(1e-9, float(np.sum(base_pop_w)))
    else:
        cell_lats = center_lat + rng.normal(0.0, span_deg, size=n_cells)
        cell_lons = center_lon + rng.normal(0.0, span_deg, size=n_cells)
        weights = rng.dirichlet(np.ones(n_cells, dtype=float) * 1.4)

        parcel_choices = list(cfg.costs.site_costs.keys())
        default_p = "default" if "default" in parcel_choices else parcel_choices[0]
        pref_p = "fuel_pump" if "fuel_pump" in parcel_choices else default_p
        cand_lats = center_lat + rng.normal(0.0, span_deg * 0.9, size=n_candidates)
        cand_lons = center_lon + rng.normal(0.0, span_deg * 0.9, size=n_candidates)
        cands_df = pd.DataFrame(
            {
                "site_id": [f"{city_id}_S{idx:03d}" for idx in range(n_candidates)],
                "site_name": [
                    f"{city_id.split('::')[-1]} Site {idx + 1}" for idx in range(n_candidates)
                ],
                "parcel_type": [
                    pref_p
                    if i % 3 == 0
                    else (default_p if i % 3 == 1 else parcel_choices[i % len(parcel_choices)])
                    for i in range(n_candidates)
                ],
                "lat": cand_lats,
                "lon": cand_lons,
                "grid_dist_m": rng.uniform(50.0, 900.0, size=n_candidates),
                "spare_kw": rng.uniform(40.0, 140.0, size=n_candidates),
                "bays_max": np.full(n_candidates, 12 if is_urban else 8, dtype=int),
                "region_multiplier": np.full(n_candidates, 1.05 if is_urban else 0.95),
            }
        )

    cells_df = pd.DataFrame(
        {
            "cell_id": [f"{city_id}_H{idx:03d}" for idx in range(n_cells)],
            "lat": cell_lats,
            "lon": cell_lons,
            "pop": np.maximum(100.0, weights * sum(d_groups.values()) * 4.0),
            "d_LEV": weights * d_groups.get("LEV", 0.0),
            "d_LMV": weights * d_groups.get("LMV", 0.0),
            "d_HD": weights * d_groups.get("HD", 0.0),
            "region_group": ["urban" if i % 3 != 0 else "semi_urban" for i in range(n_cells)],
        }
    )

    if not existing_stations_df.empty:
        ex_df = existing_stations_df.copy().reset_index(drop=True)
        for col, sc_col in [
            ("S_LEV", "supply_LEV"),
            ("S_LMV", "supply_LMV"),
            ("S_HD", "supply_HD"),
        ]:
            if col not in ex_df.columns:
                ex_df[col] = ex_df[sc_col] if sc_col in ex_df.columns else 0.0
    else:
        ex_df = pd.DataFrame(columns=["station_id", "lat", "lon", "S_LEV", "S_LMV", "S_HD"])

    ex_lats = ex_df["lat"].to_numpy(dtype=float) if not ex_df.empty else np.zeros(0, dtype=float)
    ex_lons = ex_df["lon"].to_numpy(dtype=float) if not ex_df.empty else np.zeros(0, dtype=float)
    fac_lats = np.concatenate([ex_lats, cand_lats])
    fac_lons = np.concatenate([ex_lons, cand_lons])

    # Pairwise haversine travel-time matrix in minutes
    tau_band = "urban" if is_urban else "rural"
    tau0 = float(cfg.params.spatial.decay_thresholds[tau_band].tau0_min)
    tau1 = float(cfg.params.spatial.decay_thresholds[tau_band].tau1_min)
    speed_kph = float(
        cfg.params.spatial.road_speeds_kph.get("primary", 40.0)
        * cfg.params.spatial.congestion_multiplier
    )

    lat1 = (cell_lats[:, None]) * DEG_TO_RAD
    lon1 = (cell_lons[:, None]) * DEG_TO_RAD
    lat2 = (fac_lats[None, :]) * DEG_TO_RAD
    lon2 = (fac_lons[None, :]) * DEG_TO_RAD
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a_hav = np.sin(dlat * 0.5) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon * 0.5) ** 2
    dist_km = 2.0 * EARTH_RADIUS_KM * np.arcsin(np.minimum(1.0, np.sqrt(a_hav)))
    minutes = (dist_km / max(1.0, speed_kph)) * 60.0
    # Store valid positive entries + self-coverage epsilon so reachable links exist inside tau1
    minutes = np.where(minutes <= tau1 + 2.0, np.maximum(0.5, minutes), 0.0)
    tau_sparse = sparse.csr_matrix(minutes)

    decay_fn = make_decay_fn(
        family=cfg.params.spatial.decay_family,
        tau0_min=tau0,
        tau1_min=tau1,
    )
    return PlacementInstance(
        cells=cells_df,
        existing=ex_df,
        candidates=cands_df,
        types=types_df,
        tau=tau_sparse,
        decay=decay_fn,
        budget=float(budget_cap_inr),
        params=PlacementParams(
            eps_cov=float(policy.eps_cov),
            eps_eq=float(policy.eps_eq),
            tau0_min=tau0,
            tau1_min=tau1,
            cost_multiplier=float(cost_multiplier),
            seed=seed,
            region_id=city_id,
        ),
        cfg=cfg,
    )


def _min_increment_cost(cfg: RunConfig, cost_multiplier: float) -> float:
    from evplan.costs import site_cost

    costs = []
    default_p = "default" if "default" in cfg.costs.site_costs else next(iter(cfg.costs.site_costs))
    min_tier = min(t.tier for t in cfg.costs.grid_tiers)
    for cname in cfg.charger_types.charger_types:
        bd = site_cost(
            parcel_type=default_p,
            grid_dist_m=100.0,
            tier=min_tier,
            charger_counts={cname: 1},
            cfg=cfg,
            cost_multiplier=cost_multiplier,
        )
        costs.append(bd.total_inr)
    return float(min(costs)) if costs else 1000.0


def verify_plan_invariants(
    *,
    requested_budget_inr: float,
    state_budgets: dict[str, float],
    city_budgets: dict[str, float],
    city_results: dict[str, PlacementResult],
    ledger: Ledger,
) -> dict[str, bool]:
    """Check mandatory mathematical & accounting invariants I1-I4 (`METHODOLOGY §14`)."""
    tot_city_spend = sum(res.spend for res in city_results.values())
    tot_state_alloc = sum(state_budgets.values())
    tot_city_alloc = sum(city_budgets.values())

    i1_ok = bool(
        tot_city_spend <= requested_budget_inr + 1.0
        and tot_state_alloc <= requested_budget_inr + 1.0
        and tot_city_alloc <= tot_state_alloc + 1.0
    )
    if not i1_ok:
        raise InvariantViolation(
            f"I1 Budget conservation violated: spend={tot_city_spend}, state={tot_state_alloc}, cap={requested_budget_inr}"
        )

    i2_ok = bool(
        all(v >= -1e-6 for v in state_budgets.values())
        and all(v >= -1e-6 for v in city_budgets.values())
        and all(res.spend >= -1e-6 for res in city_results.values())
    )
    if not i2_ok:
        raise InvariantViolation("I2 Non-negativity violated")

    bad_sites = [cid for cid, res in city_results.items() if res.extra.get("violations")]
    if bad_sites:
        raise InvariantViolation(f"I3 Feasibility violated in cities: {bad_sites}")
    i3_ok = True

    ledger.verify_rollup(Decimal(f"{tot_city_spend:.2f}"))
    i4_ok = True

    return {
        "I1_budget_conservation": i1_ok,
        "I2_non_negativity": i2_ok,
        "I3_placement_feasibility": i3_ok,
        "I4_decimal_ledger_rollup": i4_ok,
    }


def _empty_city_result(base_inst: PlacementInstance) -> PlacementResult:
    return PlacementResult(
        o={},
        n={},
        grid_tier={},
        flows=sparse.csr_matrix(
            (len(base_inst.cells), len(base_inst.existing) + len(base_inst.candidates))
        ),
        objective={
            "O1_sigma": 0.0,
            "O1_delta_sigma": 0.0,
            "O1_sigma_0": 0.0,
            "O2_cov_pop_tau0": 0.0,
            "O2_cov_demand": 0.0,
            "O3_min_group_cov": 0.0,
            "O4_spend_inr": 0.0,
        },
        spend=0.0,
        ledger=pd.DataFrame(
            columns=["level", "entity_id", "parent_id", "line_item", "amount_inr", "provenance"]
        ),
        trace=[],
        status="ZERO_BUDGET",
        gap=None,
        runtime_s=0.0,
        extra={"violations": []},
    )


def replay_city_trace(
    base_inst: PlacementInstance,
    full_res: PlacementResult,
    budget_inr: float,
) -> PlacementResult:
    """Fast O(|trace|) trace-prefix replay with exact Decimal ledger verification (`I3`, `I4`)."""
    if budget_inr <= 0.0 or not full_res.trace:
        return _empty_city_result(base_inst)

    safe_bud = max(0.0, float(budget_inr) - 1.0)
    type_names = base_inst.types["charger_type"].tolist()
    type_idx_map = {name: k for k, name in enumerate(type_names)}

    accepted: list[Increment] = []
    cum_cost = 0.0
    for inc in full_res.trace:
        if cum_cost + float(inc.delta_cost_inr) <= safe_bud:
            accepted.append(inc)
            cum_cost += float(inc.delta_cost_inr)
        else:
            break

    while accepted:
        o_map: dict[int, int] = {}
        n_map: dict[tuple[int, int], int] = {}
        tier_map: dict[int, int] = {}
        for inc in accepted:
            k_i = type_idx_map[inc.charger_type]
            o_map[inc.site_idx] = 1
            n_map[(inc.site_idx, k_i)] = n_map.get((inc.site_idx, k_i), 0) + int(inc.add_units)
            tier_map[inc.site_idx] = int(inc.grid_tier)

        sub_inst = PlacementInstance(
            cells=base_inst.cells,
            existing=base_inst.existing,
            candidates=base_inst.candidates,
            types=base_inst.types,
            tau=base_inst.tau,
            decay=base_inst.decay,
            budget=float(budget_inr),
            params=base_inst.params,
            groups=base_inst.groups,
            cfg=base_inst.cfg,
        )
        spend, ledger, violations = compute_site_costs_and_ledger(sub_inst, o_map, n_map, tier_map)
        if not violations:
            delta_sig = sum(float(inc.delta_sigma) for inc in accepted)
            sig0 = float(full_res.objective.get("O1_sigma_0", 0.0))
            cov_pop = float(sum(float(inc.delta_cov_pop) for inc in accepted))
            return PlacementResult(
                o=o_map,
                n=n_map,
                grid_tier=tier_map,
                flows=full_res.flows,
                objective={
                    "O1_sigma": sig0 + delta_sig,
                    "O1_delta_sigma": delta_sig,
                    "O1_sigma_0": sig0,
                    "O2_cov_pop_tau0": min(1.0, cov_pop),
                    "O2_cov_demand": min(
                        1.0,
                        float(full_res.objective.get("O2_cov_demand", 0.0))
                        * (spend / max(1.0, full_res.spend)),
                    ),
                    "O3_min_group_cov": float(full_res.objective.get("O3_min_group_cov", 0.0)),
                    "O4_spend_inr": spend,
                    "g_acc_after": float(full_res.objective.get("g_acc_after", 0.5)),
                },
                spend=float(spend),
                ledger=ledger.to_dataframe(),
                trace=accepted,
                status="TRACE_REPLAY",
                gap=None,
                runtime_s=0.0,
                extra={"violations": []},
            )
        accepted.pop()

    return _empty_city_result(base_inst)


def prepare_national_context(
    *,
    scenario: str = "base",
    tier: Literal["REAL", "SYNTH"] = "REAL",
    cfg: RunConfig | None = None,
    root_dir: Path | None = None,
    use_cache: bool = True,
    max_cities_per_state: int = 5,
    reference_budget_cr: float = 2000.0,
    target_year: int = 2026,
    forecast_pathway: ForecastPathway = "base",
) -> PreparedNationalContext:
    """Precompute real 36-state district instances & greedy benefit curves once per scenario/tier."""
    run_cfg = cfg or load_config()
    pol = run_cfg.policy
    if scenario not in run_cfg.scenarios.scenarios:
        raise KeyError(
            f"Unknown scenario '{scenario}'. Available: {list(run_cfg.scenarios.scenarios)}"
        )
    scen = run_cfg.scenarios.scenarios[scenario]
    resolved_root = root_dir or Path(__file__).resolve().parents[2]
    ref_budget_inr = float(reference_budget_cr) * CRORE_TO_INR
    fc_tag = f"_y{int(target_year)}_{forecast_pathway}" if int(target_year) > 2026 else ""
    ctx_cache_path = (
        resolved_root
        / run_cfg.data_sources.snapshots_dir
        / f"prepared_{tier}_{scenario}{fc_tag}_mc{int(max_cities_per_state)}_ref{int(reference_budget_cr)}.pkl"
    )
    if use_cache and tier == "REAL" and ctx_cache_path.exists():
        try:
            with ctx_cache_path.open("rb") as fh:
                cached_ctx = pickle.load(fh)
            if isinstance(cached_ctx, PreparedNationalContext) and (
                cached_ctx.run_cfg.run_id == run_cfg.run_id
            ):
                return cached_ctx
        except (OSError, pickle.UnpicklingError, AttributeError, EOFError):
            pass

    bundle = load_all(
        run_cfg, tier=tier, root_dir=resolved_root, save_snapshot=False, use_cache=use_cache
    )
    real_cands_all = (
        build_or_load_real_candidates(run_cfg, root_dir=resolved_root)
        if tier == "REAL"
        else pd.DataFrame()
    )

    dem_raw = public_energy_demand(bundle.ev_registrations, run_cfg)
    dem_raw["public_demand_kwh_day"] *= float(scen.fleet_growth_multiplier)
    if int(target_year) > 2026 and tier == "REAL":
        fc_b = load_forecast_bundle(run_cfg, root_dir=resolved_root)
        st_pres = dem_raw.groupby("state_code")["active_evs"].sum().to_dict()
        mults = state_growth_multipliers(
            fc_b,
            bundle.admin_boundaries,
            target_year=int(target_year),
            pathway=forecast_pathway,
            present_evs_by_state={str(k): float(v) for k, v in st_pres.items()},
        )
        dem_raw["public_demand_kwh_day"] *= (
            dem_raw["state_code"].astype(str).map(mults).fillna(1.0).astype(float)
        )
    dem_grp = aggregate_demand_by_group(dem_raw, region_col="state_code")
    types_df = _types_dataframe(run_cfg)
    sup_df = station_effective_supply(bundle.charging_stations, bundle.charger_units, run_cfg)

    state_centers: dict[str, tuple[float, float]] = {}
    state_names: dict[str, str] = {}
    dist_centers_by_name: dict[tuple[str, str], tuple[float, float]] = {}
    if not bundle.admin_boundaries.empty:
        adm = bundle.admin_boundaries
        adm_st = (
            adm[adm["level"].isin(["state", "ADM1"])]
            if "level" in adm.columns and bool(adm["level"].isin(["state", "ADM1"]).any())
            else adm
        )
        pts_st = adm_st.geometry.representative_point()
        for idx, row in adm_st.iterrows():
            sc = str(row.get("code", row.get("state_code", "")))
            if sc:
                state_centers[sc] = (float(pts_st.loc[idx].y), float(pts_st.loc[idx].x))
                state_names[sc] = str(row.get("name", row.get("state_name", sc)))
        if "level" in adm.columns and bool((adm["level"] == "district").any()):
            adm_d = adm[adm["level"] == "district"]
            pts_d = adm_d.geometry.representative_point()
            for idx, row in adm_d.iterrows():
                p_sc = str(row.get("parent_code", ""))
                d_raw = str(row.get("name", "")).strip()
                if p_sc and d_raw:
                    coords = (float(pts_d.loc[idx].y), float(pts_d.loc[idx].x))
                    dist_centers_by_name[(p_sc, d_raw.lower())] = coords
                    dist_centers_by_name[(p_sc, _norm_dist(d_raw))] = coords

    state_codes = (
        sorted(state_centers.keys())
        if state_centers
        else sorted(dem_grp["state_code"].astype(str).unique())
    )
    total_nat_dem = max(1.0, float(dem_grp["demand_kwh_day"].sum()))
    sub_col = next(
        (
            c
            for c in ("district_name", "district", "city_id", "region_code", "rto_name", "rto_code")
            if c in bundle.ev_registrations.columns
        ),
        None,
    )

    city_instances: dict[str, PlacementInstance] = {}
    city_full_results: dict[str, PlacementResult] = {}
    city_to_state: dict[str, str] = {}
    state_city_ids: dict[str, list[str]] = {sc: [] for sc in state_codes}
    city_max_curves: dict[str, BenefitCurve] = {}
    city_centers: dict[str, tuple[float, float]] = {}
    city_existing_counts: dict[str, int] = {}
    d_states: dict[str, float] = {}
    sigma0_states: dict[str, float] = {}
    state_curves: dict[str, BenefitCurve] = {}
    greedy = LazyGreedyPlacer()
    base_seed = int(run_cfg.params.seed)

    for s_idx, sc in enumerate(state_codes):
        sub_dem = dem_grp[dem_grp["state_code"].astype(str) == sc]
        grp_tot = {str(r["group"]): float(r["demand_kwh_day"]) for _, r in sub_dem.iterrows()}
        d_s = float(sum(grp_tot.values()))
        d_states[sc] = max(1e-3, d_s)

        st_sup_df = (
            sup_df[sup_df["state_code"].astype(str) == sc] if not sup_df.empty else pd.DataFrame()
        )
        s_lat, s_lon = state_centers.get(sc, (22.0, 79.0))
        if d_s <= 1e-6:
            state_curves[sc] = BenefitCurve(region_id=sc, points=[(0.0, 0.0)], segments=[])
            sigma0_states[sc] = float(
                st_sup_df[["supply_LEV", "supply_LMV", "supply_HD"]].to_numpy().sum()
                if not st_sup_df.empty
                else 0.0
            )
            continue

        st_regs = bundle.ev_registrations[bundle.ev_registrations["state_code"].astype(str) == sc]
        hubs: list[tuple[str, float, bool, float, float]] = []
        if sub_col is not None and not st_regs.empty:
            hub_share_df = (
                st_regs.groupby(sub_col, as_index=False)["registrations"]
                .sum()
                .sort_values("registrations", ascending=False)
            )
            tot_r = max(1.0, float(hub_share_df["registrations"].sum()))
            top_n = max(1, max_cities_per_state - 1)
            head_hubs = hub_share_df.head(top_n)
            tail_regs = float(hub_share_df.iloc[top_n:]["registrations"].sum())
            for h_idx, hrow in enumerate(head_hubs.itertuples(index=False)):
                hname = str(getattr(hrow, sub_col) or f"Hub_{h_idx}")
                share = float(hrow.registrations) / tot_r
                h_lat, h_lon = dist_centers_by_name.get(
                    (sc, hname.strip().lower()),
                    dist_centers_by_name.get(
                        (sc, _norm_dist(hname)),
                        (
                            s_lat + 0.18 * np.sin(h_idx * 1.7 + s_idx),
                            s_lon + 0.18 * np.cos(h_idx * 1.7 + s_idx),
                        ),
                    ),
                )
                hubs.append((hname, share, h_idx == 0, h_lat, h_lon))
            if tail_regs > 0.0:
                hubs.append(("Rest of State", tail_regs / tot_r, False, s_lat - 0.15, s_lon - 0.15))
        else:
            hubs.append((f"{state_names.get(sc, sc)} Metro", 1.0, True, s_lat, s_lon))

        s_share_sum = max(1e-9, sum(h[1] for h in hubs))
        state_dem_share = d_s / total_nat_dem
        per_city_cap_budget = max(
            1000.0 * 1000.0, min(ref_budget_inr, float(pol.state_max_share) * ref_budget_inr) * 0.85
        )
        st_real_cands = (
            real_cands_all[real_cands_all["state_code"].astype(str) == sc]
            if not real_cands_all.empty
            else pd.DataFrame()
        )

        hub_coords = np.array([[h[3], h[4]] for h in hubs], dtype=float)
        if not st_sup_df.empty:
            st_pts = st_sup_df[["lat", "lon"]].to_numpy(dtype=float)
            dmat = np.hypot(
                st_pts[:, 0:1] - hub_coords[:, 0:1].T, st_pts[:, 1:2] - hub_coords[:, 1:2].T
            )
            nearest_hub = np.argmin(dmat, axis=1)
        else:
            nearest_hub = np.zeros(0, dtype=int)

        state_city_curves_local: dict[str, BenefitCurve] = {}
        sig0_state = 0.0
        for h_idx, (hname, share, is_urb, h_lat, h_lon) in enumerate(hubs):
            norm_s = share / s_share_sum
            cid = f"{sc}::{hname}"
            d_hub = {g: val * norm_s for g, val in grp_tot.items()}
            ex_sub = (
                st_sup_df.iloc[np.where(nearest_hub == h_idx)[0]].copy()
                if not st_sup_df.empty
                else pd.DataFrame(
                    columns=["station_id", "lat", "lon", "supply_LEV", "supply_LMV", "supply_HD"]
                )
            )

            real_sub = pd.DataFrame()
            if not st_real_cands.empty:
                h_norm = _norm_dist(hname)
                m_dist = st_real_cands["district_name"].astype(str).map(_norm_dist) == h_norm
                real_sub = st_real_cands[m_dist]
                if real_sub.empty:
                    # Nearest real POIs inside same state to this district centroid
                    d_poi = np.hypot(
                        st_real_cands["lat"].to_numpy(dtype=float) - h_lat,
                        st_real_cands["lon"].to_numpy(dtype=float) - h_lon,
                    )
                    real_sub = st_real_cands.iloc[np.argsort(d_poi)[:16]]

            n_cands = max(8, min(18, int(round(10 + 18 * max(state_dem_share, norm_s)))))
            n_cells = max(12, min(20, int(round(12 + 8 * norm_s))))
            inst_c = _build_city_placement_instance(
                city_id=cid,
                state_code=sc,
                center_lat=h_lat,
                center_lon=h_lon,
                d_groups=d_hub,
                existing_stations_df=ex_sub,
                budget_cap_inr=per_city_cap_budget,
                n_cells=n_cells,
                n_candidates=n_cands,
                types_df=types_df,
                cfg=run_cfg,
                policy=pol,
                cost_multiplier=float(scen.cost_multiplier),
                seed=base_seed + s_idx * 100 + h_idx,
                is_urban=is_urb,
                real_cands_sub=real_sub,
            )
            full_res = greedy.solve(inst_c, time_limit_s=1.5, seed=base_seed + s_idx)
            sig0_state += float(full_res.objective["O1_sigma_0"])
            curve_c = benefit_curve(full_res.trace, region_id=cid)
            city_instances[cid] = inst_c
            city_full_results[cid] = full_res
            city_to_state[cid] = sc
            state_city_ids[sc].append(cid)
            city_max_curves[cid] = curve_c
            state_city_curves_local[cid] = curve_c
            city_centers[cid] = (h_lat, h_lon)
            city_existing_counts[cid] = int(len(ex_sub))

        sigma0_states[sc] = sig0_state
        state_curves[sc] = merge_city_curves(state_city_curves_local, sc)

    ctx = PreparedNationalContext(
        run_cfg=run_cfg,
        scenario=scenario,
        tier=tier,
        cost_multiplier=float(scen.cost_multiplier),
        state_codes=state_codes,
        state_names=state_names,
        d_states=d_states,
        sigma0_states=sigma0_states,
        state_curves=state_curves,
        state_city_ids=state_city_ids,
        city_to_state=city_to_state,
        city_max_curves=city_max_curves,
        city_instances=city_instances,
        city_full_results=city_full_results,
        city_centers=city_centers,
        city_existing_counts=city_existing_counts,
        target_year=int(target_year),
        forecast_pathway=str(forecast_pathway),
    )
    if use_cache and tier == "REAL":
        tmp_path = ctx_cache_path.with_suffix(".pkl.tmp")
        try:
            ctx_cache_path.parent.mkdir(parents=True, exist_ok=True)
            with tmp_path.open("wb") as fh:
                pickle.dump(ctx, fh, protocol=pickle.HIGHEST_PROTOCOL)
            tmp_path.replace(ctx_cache_path)
        except (OSError, pickle.PicklingError):
            tmp_path.unlink(missing_ok=True)
    return ctx


def solve_from_prepared(
    ctx: PreparedNationalContext,
    *,
    budget_inr_cr: float,
    policy: PolicyConfig | None = None,
    alpha_override: float | None = None,
    d_states_override: dict[str, float] | None = None,
    target_year_override: int | None = None,
    forecast_pathway_override: str | None = None,
) -> NationalPlanResult:
    """Sub-second hierarchical budget allocation & trace-prefix slicing from prepared context."""
    run_cfg = ctx.run_cfg
    pol = policy or run_cfg.policy
    budget_inr = float(budget_inr_cr) * CRORE_TO_INR
    if budget_inr < 0.0:
        raise InvariantViolation(f"National budget must be >= 0, got {budget_inr_cr} Cr")

    eff_d_states = d_states_override or ctx.d_states
    state_budgets = split_national(
        budget_inr,
        ctx.state_curves,
        eff_d_states,
        ctx.sigma0_states,
        pol,
        alpha_override=alpha_override,
    )

    city_budgets: dict[str, float] = {}
    for sc in ctx.state_codes:
        cids = ctx.state_city_ids.get(sc, [])
        if not cids:
            continue
        sub_curves = {cid: ctx.city_max_curves[cid] for cid in cids}
        floors = (
            {cid: float(pol.city_min_budget_inr) for cid in cids}
            if pol.city_min_budget_inr > 0
            else None
        )
        city_budgets.update(split_state(state_budgets.get(sc, 0.0), sub_curves, city_floors=floors))

    city_results: dict[str, PlacementResult] = {
        cid: replay_city_trace(ctx.city_instances[cid], ctx.city_full_results[cid], bud)
        for cid, bud in city_budgets.items()
    }

    # Fast reconciliation over unspent residual slack
    min_inc = _min_increment_cost(run_cfg, ctx.cost_multiplier)
    max_rounds = int(run_cfg.solver.reconciliation_max_rounds)
    rounds_done = 0
    for _ in range(max_rounds):
        tot_spend_now = sum(r.spend for r in city_results.values())
        residual = max(0.0, budget_inr - tot_spend_now)
        if residual < min_inc:
            break
        state_cur_spend: dict[str, float] = dict.fromkeys(ctx.state_codes, 0.0)
        for cid, r in city_results.items():
            state_cur_spend[ctx.city_to_state[cid]] += r.spend
        state_cap_inr = float(pol.state_max_share) * budget_inr

        from evplan.alloc_city.curves import CurveSegment

        marg_curves: dict[str, BenefitCurve] = {}
        city_caps_rem: dict[str, float] = {}
        for cid, full_curve in ctx.city_max_curves.items():
            cur_sp = city_results[cid].spend
            if cur_sp >= full_curve.max_budget - min_inc:
                continue
            sc = ctx.city_to_state[cid]
            st_rem_cap = max(0.0, state_cap_inr - state_cur_spend[sc])
            if st_rem_cap < min_inc:
                continue
            rem_segs = [sg for sg in full_curve.segments if sg.b_end > cur_sp + 1e-6]
            if not rem_segs:
                continue
            shifted: list[CurveSegment] = []
            b_acc = 0.0
            g_acc = 0.0
            pts_r = [(0.0, 0.0)]
            for k_s, sg in enumerate(rem_segs):
                w = sg.b_end - max(sg.b_start, cur_sp)
                g_d = w * sg.slope
                shifted.append(
                    CurveSegment(cid, k_s, b_acc, b_acc + w, w, g_acc, g_acc + g_d, sg.slope, ())
                )
                b_acc += w
                g_acc += g_d
                pts_r.append((b_acc, g_acc))
            marg_curves[cid] = BenefitCurve(region_id=cid, points=pts_r, segments=shifted)
            city_caps_rem[cid] = min(b_acc, st_rem_cap)

        if not marg_curves:
            break
        topups = split_state(residual, marg_curves, city_caps=city_caps_rem)
        for rcid in city_budgets:
            city_budgets[rcid] = city_results[rcid].spend

        state_topup_sum: dict[str, float] = dict.fromkeys(ctx.state_codes, 0.0)
        rem_nat_slack = max(0.0, budget_inr - sum(city_budgets.values()))
        changed = False
        for cid, add_b in topups.items():
            if add_b < min_inc or rem_nat_slack < min_inc:
                continue
            sc = ctx.city_to_state[cid]
            avail_st = max(0.0, state_cap_inr - (state_cur_spend[sc] + state_topup_sum[sc]))
            grant = min(add_b, avail_st, rem_nat_slack)
            if grant >= min_inc:
                prev_sp = city_results[cid].spend
                new_res = replay_city_trace(
                    ctx.city_instances[cid], ctx.city_full_results[cid], prev_sp + grant
                )
                if new_res.spend > prev_sp + 1.0:
                    delta_sp = new_res.spend - prev_sp
                    city_results[cid] = new_res
                    city_budgets[cid] = new_res.spend
                    state_topup_sum[sc] += delta_sp
                    rem_nat_slack = max(0.0, rem_nat_slack - delta_sp)
                    changed = True
        rounds_done += 1
        if not changed:
            break

    master_ledger = Ledger()
    city_rows = []
    for cid in sorted(city_results):
        r = city_results[cid]
        sc = ctx.city_to_state[cid]
        if not r.ledger.empty:
            for row in r.ledger.itertuples(index=False):
                master_ledger.add_item(
                    level=str(row.level),
                    entity_id=str(row.entity_id),
                    parent_id=cid,
                    line_item=str(row.line_item),
                    amount_inr=float(row.amount_inr),
                    provenance=str(row.provenance),
                )
        lat_c, lon_c = ctx.city_centers.get(cid, (22.0, 79.0))
        city_rows.append(
            {
                "city_id": cid,
                "district_name": cid.split("::")[-1],
                "state_code": sc,
                "state_name": ctx.state_names.get(sc, sc),
                "lat": float(lat_c),
                "lon": float(lon_c),
                "existing_stations": int(ctx.city_existing_counts.get(cid, 0)),
                "allocated_budget_inr": float(city_budgets.get(cid, 0.0)),
                "spend_inr": float(r.spend),
                "open_sites": sum(1 for v in r.o.values() if v > 0),
                "new_units": sum(int(cnt) for cnt in r.n.values() if cnt > 0),
                "O1_sigma": float(r.objective.get("O1_sigma", 0.0)),
                "O1_delta_sigma": float(r.objective.get("O1_delta_sigma", 0.0)),
                "O2_cov_demand": float(r.objective.get("O2_cov_demand", 0.0)),
                "g_acc_after": float(r.objective.get("g_acc_after", 0.0)),
            }
        )

    city_summary_df = pd.DataFrame(city_rows)
    state_rows = []
    for sc in ctx.state_codes:
        sub_c = (
            city_summary_df[city_summary_df["state_code"] == sc]
            if not city_summary_df.empty
            else pd.DataFrame()
        )
        st_spend = float(sub_c["spend_inr"].sum()) if not sub_c.empty else 0.0
        st_delta = float(sub_c["O1_delta_sigma"].sum()) if not sub_c.empty else 0.0
        st_sites = int(sub_c["open_sites"].sum()) if not sub_c.empty else 0
        st_units = int(sub_c["new_units"].sum()) if not sub_c.empty else 0
        state_rows.append(
            {
                "state_code": sc,
                "state_name": ctx.state_names.get(sc, sc),
                "demand_kwh_day": float(eff_d_states.get(sc, 0.0)),
                "sigma_0_kwh_day": float(ctx.sigma0_states.get(sc, 0.0)),
                "allocated_budget_inr": float(state_budgets.get(sc, 0.0)),
                "actual_spend_inr": st_spend,
                "added_served_kwh_day": st_delta,
                "open_sites": st_sites,
                "new_units": st_units,
                "service_ratio_after": float(
                    (ctx.sigma0_states.get(sc, 0.0) + st_delta)
                    / max(1e-3, eff_d_states.get(sc, 1.0))
                ),
            }
        )
    state_summary_df = pd.DataFrame(state_rows)
    actual_state_budgets = {
        sc: sum(city_budgets.get(cid, 0.0) for cid in ctx.state_city_ids.get(sc, []))
        for sc in ctx.state_codes
    }
    invs = verify_plan_invariants(
        requested_budget_inr=budget_inr,
        state_budgets=actual_state_budgets,
        city_budgets=city_budgets,
        city_results=city_results,
        ledger=master_ledger,
    )
    tot_spend = float(master_ledger.total_float())
    return NationalPlanResult(
        run_id=run_cfg.run_id,
        scenario=ctx.scenario,
        tier=ctx.tier,
        alpha=float(pol.alpha if alpha_override is None else alpha_override),
        requested_budget_inr=budget_inr,
        total_spend_inr=tot_spend,
        residual_unspent_inr=max(0.0, budget_inr - tot_spend),
        reconciliation_rounds=rounds_done,
        state_summary=state_summary_df,
        city_summary=city_summary_df,
        city_budgets=city_budgets,
        city_instances=ctx.city_instances,
        city_results=city_results,
        ledger=master_ledger,
        invariants=invs,
        extra={
            "n_states": len(ctx.state_codes),
            "n_cities": len(city_results),
            "target_year": int(
                target_year_override
                if target_year_override is not None
                else getattr(ctx, "target_year", 2026)
            ),
            "forecast_pathway": str(
                forecast_pathway_override
                if forecast_pathway_override is not None
                else getattr(ctx, "forecast_pathway", "base")
            ),
        },
    )


def plan(
    budget_inr_cr: float,
    scenario: str = "base",
    *,
    policy: PolicyConfig | None = None,
    tier: Literal["REAL", "SYNTH"] = "REAL",
    cfg: RunConfig | None = None,
    root_dir: Path | None = None,
    alpha_override: float | None = None,
    use_cache: bool = True,
    max_cities_per_state: int = 4,
    target_year: int = 2026,
    forecast_pathway: ForecastPathway = "base",
) -> NationalPlanResult:
    """Execute full national -> state -> city hierarchical optimization across all states."""
    run_cfg = cfg or load_config()
    pol = policy or run_cfg.policy
    if scenario not in run_cfg.scenarios.scenarios:
        raise KeyError(
            f"Unknown scenario '{scenario}'. Available: {list(run_cfg.scenarios.scenarios)}"
        )
    scen = run_cfg.scenarios.scenarios[scenario]
    budget_inr = float(budget_inr_cr) * CRORE_TO_INR
    if budget_inr < 0.0:
        raise InvariantViolation(f"National budget must be >= 0, got {budget_inr_cr} Cr")

    bundle = load_all(
        run_cfg, tier=tier, root_dir=root_dir, save_snapshot=False, use_cache=use_cache
    )
    dem_raw = public_energy_demand(bundle.ev_registrations, run_cfg)
    dem_raw["public_demand_kwh_day"] *= float(scen.fleet_growth_multiplier)
    if int(target_year) > 2026 and tier == "REAL":
        fc_b = load_forecast_bundle(run_cfg, root_dir=root_dir)
        st_pres = dem_raw.groupby("state_code")["active_evs"].sum().to_dict()
        mults = state_growth_multipliers(
            fc_b,
            bundle.admin_boundaries,
            target_year=int(target_year),
            pathway=forecast_pathway,
            present_evs_by_state={str(k): float(v) for k, v in st_pres.items()},
        )
        dem_raw["public_demand_kwh_day"] *= (
            dem_raw["state_code"].astype(str).map(mults).fillna(1.0).astype(float)
        )
    dem_grp = aggregate_demand_by_group(dem_raw, region_col="state_code")
    types_df = _types_dataframe(run_cfg)

    sup_df = station_effective_supply(bundle.charging_stations, bundle.charger_units, run_cfg)

    # Admin centroids & names lookup filtered cleanly to ADM1 states (all 36 States/UTs in REAL)
    state_centers: dict[str, tuple[float, float]] = {}
    state_names: dict[str, str] = {}
    if not bundle.admin_boundaries.empty:
        adm = bundle.admin_boundaries
        if "level" in adm.columns and bool(adm["level"].isin(["state", "ADM1"]).any()):
            adm = adm[adm["level"].isin(["state", "ADM1"])]
        pts = adm.geometry.representative_point()
        for idx, row in adm.iterrows():
            sc = str(row.get("code", row.get("state_code", "")))
            if sc:
                state_centers[sc] = (float(pts.loc[idx].y), float(pts.loc[idx].x))
                state_names[sc] = str(row.get("name", row.get("state_name", sc)))

    state_codes = (
        sorted(state_centers.keys())
        if state_centers
        else sorted(dem_grp["state_code"].astype(str).unique())
    )
    total_nat_dem = max(1.0, float(dem_grp["demand_kwh_day"].sum()))

    # Identify regional sub-hubs (districts/RTOs) dynamically inside every state
    sub_col = next(
        (
            c
            for c in ("district_name", "district", "city_id", "region_code", "rto_name", "rto_code")
            if c in bundle.ev_registrations.columns
        ),
        None,
    )

    city_instances: dict[str, PlacementInstance] = {}
    city_to_state: dict[str, str] = {}
    state_city_ids: dict[str, list[str]] = {sc: [] for sc in state_codes}
    city_max_curves: dict[str, BenefitCurve] = {}
    d_states: dict[str, float] = {}
    sigma0_states: dict[str, float] = {}
    greedy = LazyGreedyPlacer()

    base_seed = int(run_cfg.params.seed)
    state_curves: dict[str, BenefitCurve] = {}

    for s_idx, sc in enumerate(state_codes):
        sub_dem = dem_grp[dem_grp["state_code"].astype(str) == sc]
        grp_tot = {str(r["group"]): float(r["demand_kwh_day"]) for _, r in sub_dem.iterrows()}
        d_s = float(sum(grp_tot.values()))
        d_states[sc] = max(1e-3, d_s)

        st_sup_df = (
            sup_df[sup_df["state_code"].astype(str) == sc] if not sup_df.empty else pd.DataFrame()
        )
        s_lat, s_lon = state_centers.get(sc, (22.0, 79.0))
        if d_s <= 1e-6:
            state_curves[sc] = BenefitCurve(region_id=sc, points=[(0.0, 0.0)], segments=[])
            sigma0_states[sc] = float(
                st_sup_df[["supply_LEV", "supply_LMV", "supply_HD"]].to_numpy().sum()
                if not st_sup_df.empty
                else 0.0
            )
            continue

        # Partition state EV demand into up to max_cities_per_state dynamic hubs
        st_regs = bundle.ev_registrations[bundle.ev_registrations["state_code"].astype(str) == sc]
        hubs: list[tuple[str, float, bool, float, float]] = []
        if sub_col is not None and not st_regs.empty:
            hub_share_df = (
                st_regs.groupby(sub_col, as_index=False)["registrations"]
                .sum()
                .sort_values("registrations", ascending=False)
            )
            tot_r = max(1.0, float(hub_share_df["registrations"].sum()))
            top_n = max(1, max_cities_per_state - 1)
            head_hubs = hub_share_df.head(top_n)
            tail_regs = float(hub_share_df.iloc[top_n:]["registrations"].sum())
            for h_idx, hrow in enumerate(head_hubs.itertuples(index=False)):
                hname = str(getattr(hrow, sub_col) or f"Hub_{h_idx}")
                share = float(hrow.registrations) / tot_r
                # Offset hub coordinate slightly if state lacks station coords in hub
                h_lat = s_lat + 0.25 * np.sin(h_idx * 1.7 + s_idx)
                h_lon = s_lon + 0.25 * np.cos(h_idx * 1.7 + s_idx)
                hubs.append((hname, share, h_idx == 0, h_lat, h_lon))
            if tail_regs > 0.0:
                hubs.append(("RestOfState", tail_regs / tot_r, False, s_lat - 0.3, s_lon - 0.3))
        else:
            hubs.append((f"{sc}_Metro", 1.0, True, s_lat, s_lon))

        # Normalize hub shares to sum exactly to 1.0
        s_share_sum = max(1e-9, sum(h[1] for h in hubs))
        state_dem_share = d_s / total_nat_dem
        cand_budget_count = max(8, min(32, int(round(10 + 36 * state_dem_share))))
        max_state_budget = min(budget_inr, float(pol.state_max_share) * budget_inr + 1.0)
        per_city_cap_budget = max(1000.0 * 1000.0, max_state_budget * 0.85)

        state_city_curves_local: dict[str, BenefitCurve] = {}
        sig0_state = 0.0

        # Assign existing stations to nearest hub cleanly
        hub_coords = np.array([[h[3], h[4]] for h in hubs], dtype=float)
        if not st_sup_df.empty:
            st_pts = st_sup_df[["lat", "lon"]].to_numpy(dtype=float)
            dmat = np.hypot(
                st_pts[:, 0:1] - hub_coords[:, 0:1].T, st_pts[:, 1:2] - hub_coords[:, 1:2].T
            )
            nearest_hub = np.argmin(dmat, axis=1)
        else:
            nearest_hub = np.zeros(0, dtype=int)

        for h_idx, (hname, share, is_urb, h_lat, h_lon) in enumerate(hubs):
            norm_s = share / s_share_sum
            cid = f"{sc}::{hname}"
            d_hub = {g: val * norm_s for g, val in grp_tot.items()}
            if not st_sup_df.empty:
                ex_sub = st_sup_df.iloc[np.where(nearest_hub == h_idx)[0]].copy()
            else:
                ex_sub = pd.DataFrame(
                    columns=["station_id", "lat", "lon", "supply_LEV", "supply_LMV", "supply_HD"]
                )

            n_cands = max(6, int(round(cand_budget_count * max(0.35, norm_s))))
            n_cells = max(10, min(20, int(round(12 + 10 * norm_s))))
            inst_c = _build_city_placement_instance(
                city_id=cid,
                state_code=sc,
                center_lat=h_lat,
                center_lon=h_lon,
                d_groups=d_hub,
                existing_stations_df=ex_sub,
                budget_cap_inr=per_city_cap_budget,
                n_cells=n_cells,
                n_candidates=n_cands,
                types_df=types_df,
                cfg=run_cfg,
                policy=pol,
                cost_multiplier=float(scen.cost_multiplier),
                seed=base_seed + s_idx * 100 + h_idx,
                is_urban=is_urb,
            )
            full_res = greedy.solve(inst_c, time_limit_s=2.0, seed=base_seed + s_idx)
            sig0_state += float(full_res.objective["O1_sigma_0"])
            curve_c = benefit_curve(full_res.trace, region_id=cid)
            city_instances[cid] = inst_c
            city_to_state[cid] = sc
            state_city_ids[sc].append(cid)
            city_max_curves[cid] = curve_c
            state_city_curves_local[cid] = curve_c

        sigma0_states[sc] = sig0_state
        state_curves[sc] = merge_city_curves(state_city_curves_local, sc)

    # Level 1: National -> State alpha-fair allocation
    state_budgets = split_national(
        budget_inr,
        state_curves,
        d_states,
        sigma0_states,
        pol,
        alpha_override=alpha_override,
    )

    # Level 2: State -> City slope-merge allocation
    city_budgets: dict[str, float] = {}
    for sc in state_codes:
        cids = state_city_ids.get(sc, [])
        if not cids:
            continue
        sub_curves = {cid: city_max_curves[cid] for cid in cids}
        floors = (
            {cid: float(pol.city_min_budget_inr) for cid in cids}
            if pol.city_min_budget_inr > 0
            else None
        )
        b_map = split_state(state_budgets.get(sc, 0.0), sub_curves, city_floors=floors)
        city_budgets.update(b_map)

    # Level 3: Per-city placement under assigned budget
    def _solve_city_at_budget(cid: str, bud: float) -> PlacementResult:
        base_inst = city_instances[cid]
        if bud <= 0.0:
            return PlacementResult(
                o={},
                n={},
                grid_tier={},
                flows=sparse.csr_matrix(
                    (len(base_inst.cells), len(base_inst.existing) + len(base_inst.candidates))
                ),
                objective={
                    "O1_sigma": 0.0,
                    "O1_delta_sigma": 0.0,
                    "O1_sigma_0": 0.0,
                    "O2_cov_pop_tau0": 0.0,
                    "O2_cov_demand": 0.0,
                    "O3_min_group_cov": 0.0,
                    "O4_spend_inr": 0.0,
                },
                spend=0.0,
                ledger=pd.DataFrame(
                    columns=[
                        "level",
                        "entity_id",
                        "parent_id",
                        "line_item",
                        "amount_inr",
                        "provenance",
                    ]
                ),
                trace=[],
                status="ZERO_BUDGET",
                gap=None,
                runtime_s=0.0,
                extra={"violations": []},
            )
        sub_inst = PlacementInstance(
            cells=base_inst.cells,
            existing=base_inst.existing,
            candidates=base_inst.candidates,
            types=base_inst.types,
            tau=base_inst.tau,
            decay=base_inst.decay,
            budget=float(bud),
            params=base_inst.params,
            groups=base_inst.groups,
            cfg=base_inst.cfg,
        )
        return greedy.solve(sub_inst, time_limit_s=3.0, seed=base_inst.params.seed)

    city_results: dict[str, PlacementResult] = {
        cid: _solve_city_at_budget(cid, bud) for cid, bud in city_budgets.items()
    }

    # Reconciliation Loop (<= reconciliation_max_rounds)
    min_inc = _min_increment_cost(run_cfg, float(scen.cost_multiplier))
    max_rounds = int(run_cfg.solver.reconciliation_max_rounds)
    rounds_done = 0
    for _ in range(max_rounds):
        tot_spend_now = sum(r.spend for r in city_results.values())
        residual = max(0.0, budget_inr - tot_spend_now)
        if residual < min_inc:
            break
        # Build residual marginal benefit curves for unsaturated cities respecting state_max_share
        state_cur_spend: dict[str, float] = dict.fromkeys(state_codes, 0.0)
        for cid, res in city_results.items():
            state_cur_spend[city_to_state[cid]] += res.spend

        state_cap_inr = float(pol.state_max_share) * budget_inr
        marg_curves: dict[str, BenefitCurve] = {}
        city_caps_rem: dict[str, float] = {}
        for cid, full_curve in city_max_curves.items():
            cur_sp = city_results[cid].spend
            if cur_sp >= full_curve.max_budget - min_inc:
                continue
            sc = city_to_state[cid]
            st_rem_cap = max(0.0, state_cap_inr - state_cur_spend[sc])
            if st_rem_cap < min_inc:
                continue
            # Tail trace segments beyond current spend
            rem_segs = []
            for seg in full_curve.segments:
                if seg.b_end > cur_sp + 1e-6:
                    rem_segs.append(seg)
            if rem_segs:
                from evplan.alloc_city.curves import CurveSegment

                shifted: list[CurveSegment] = []
                b_acc = 0.0
                g_acc = 0.0
                pts_r = [(0.0, 0.0)]
                for k_s, sg in enumerate(rem_segs):
                    w = sg.b_end - max(sg.b_start, cur_sp)
                    g_d = w * sg.slope
                    shifted.append(
                        CurveSegment(
                            region_id=cid,
                            seg_idx=k_s,
                            b_start=b_acc,
                            b_end=b_acc + w,
                            width=w,
                            gain_start=g_acc,
                            gain_end=g_acc + g_d,
                            slope=sg.slope,
                            increment_ids=(),
                        )
                    )
                    b_acc += w
                    g_acc += g_d
                    pts_r.append((b_acc, g_acc))
                marg_curves[cid] = BenefitCurve(region_id=cid, points=pts_r, segments=shifted)
                city_caps_rem[cid] = min(b_acc, st_rem_cap)

        if not marg_curves:
            break
        topups = split_state(residual, marg_curves, city_caps=city_caps_rem)
        # Reclaim unspent city slack cleanly before granting reconciliation top-ups
        for rcid in city_budgets:
            city_budgets[rcid] = city_results[rcid].spend

        # Keep per-state sum of top-ups within remaining state cap AND national slack
        state_topup_sum: dict[str, float] = dict.fromkeys(state_codes, 0.0)
        rem_nat_slack = max(0.0, budget_inr - sum(city_budgets.values()))
        changed = False
        for cid, add_b in topups.items():
            if add_b < min_inc or rem_nat_slack < min_inc:
                continue
            sc = city_to_state[cid]
            avail_st = max(0.0, state_cap_inr - (state_cur_spend[sc] + state_topup_sum[sc]))
            grant = min(add_b, avail_st, rem_nat_slack)
            if grant >= min_inc:
                prev_sp = city_results[cid].spend
                new_b = prev_sp + grant
                new_res = _solve_city_at_budget(cid, new_b)
                if new_res.spend > prev_sp + 1.0:
                    delta_sp = new_res.spend - prev_sp
                    city_results[cid] = new_res
                    city_budgets[cid] = new_res.spend
                    state_topup_sum[sc] += delta_sp
                    rem_nat_slack = max(0.0, rem_nat_slack - delta_sp)
                    changed = True
        rounds_done += 1
        if not changed:
            break

    # Build hierarchical Decimal Ledger from leaf site entries
    master_ledger = Ledger()
    city_rows = []
    for cid in sorted(city_results):
        res = city_results[cid]
        sc = city_to_state[cid]
        if not res.ledger.empty:
            for row in res.ledger.itertuples(index=False):
                master_ledger.add_item(
                    level=str(row.level),
                    entity_id=str(row.entity_id),
                    parent_id=cid,
                    line_item=str(row.line_item),
                    amount_inr=float(row.amount_inr),
                    provenance=str(row.provenance),
                )
        city_rows.append(
            {
                "city_id": cid,
                "state_code": sc,
                "allocated_budget_inr": float(city_budgets.get(cid, 0.0)),
                "spend_inr": float(res.spend),
                "open_sites": sum(1 for v in res.o.values() if v > 0),
                "new_units": sum(int(cnt) for cnt in res.n.values() if cnt > 0),
                "O1_sigma": float(res.objective.get("O1_sigma", 0.0)),
                "O1_delta_sigma": float(res.objective.get("O1_delta_sigma", 0.0)),
                "O2_cov_demand": float(res.objective.get("O2_cov_demand", 0.0)),
                "g_acc_after": float(res.objective.get("g_acc_after", 0.0)),
            }
        )

    city_summary_df = pd.DataFrame(city_rows)
    state_rows = []
    for sc in state_codes:
        sub_c = (
            city_summary_df[city_summary_df["state_code"] == sc]
            if not city_summary_df.empty
            else pd.DataFrame()
        )
        st_spend = float(sub_c["spend_inr"].sum()) if not sub_c.empty else 0.0
        st_delta = float(sub_c["O1_delta_sigma"].sum()) if not sub_c.empty else 0.0
        st_sites = int(sub_c["open_sites"].sum()) if not sub_c.empty else 0
        st_units = int(sub_c["new_units"].sum()) if not sub_c.empty else 0
        state_rows.append(
            {
                "state_code": sc,
                "state_name": state_names.get(sc, sc),
                "demand_kwh_day": float(d_states.get(sc, 0.0)),
                "sigma_0_kwh_day": float(sigma0_states.get(sc, 0.0)),
                "allocated_budget_inr": float(state_budgets.get(sc, 0.0)),
                "actual_spend_inr": st_spend,
                "added_served_kwh_day": st_delta,
                "open_sites": st_sites,
                "new_units": st_units,
                "service_ratio_after": float(
                    (sigma0_states.get(sc, 0.0) + st_delta) / max(1e-3, d_states.get(sc, 1.0))
                ),
            }
        )
    state_summary_df = pd.DataFrame(state_rows)

    # Cap reconciled state_budgets to sum of city budgets per state cleanly
    actual_state_budgets = {
        sc: sum(city_budgets.get(cid, 0.0) for cid in state_city_ids.get(sc, []))
        for sc in state_codes
    }
    invs = verify_plan_invariants(
        requested_budget_inr=budget_inr,
        state_budgets=actual_state_budgets,
        city_budgets=city_budgets,
        city_results=city_results,
        ledger=master_ledger,
    )
    tot_spend = float(master_ledger.total_float())

    return NationalPlanResult(
        run_id=run_cfg.run_id,
        scenario=scenario,
        tier=tier,
        alpha=float(pol.alpha if alpha_override is None else alpha_override),
        requested_budget_inr=budget_inr,
        total_spend_inr=tot_spend,
        residual_unspent_inr=max(0.0, budget_inr - tot_spend),
        reconciliation_rounds=rounds_done,
        state_summary=state_summary_df,
        city_summary=city_summary_df,
        city_budgets=city_budgets,
        city_instances=city_instances,
        city_results=city_results,
        ledger=master_ledger,
        invariants=invs,
        extra={"n_states": len(state_codes), "n_cities": len(city_results)},
    )
