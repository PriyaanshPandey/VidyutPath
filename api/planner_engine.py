"""DB-backed EV infrastructure proposal generation, site shortlisting, and state curve recomputation."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, replace
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from evplan.alloc_city import BenefitCurve, benefit_curve, merge_city_curves, split_state
from evplan.alloc_state.pipeline import _build_city_placement_instance, _types_dataframe
from evplan.config import load_config
from evplan.config.models import RunConfig
from evplan.demand import public_energy_demand, station_effective_supply
from evplan.evaluate import explain_site
from evplan.placement import LazyGreedyPlacer, PlacementInstance, PlacementResult

DEFAULT_MAX_DISTRICTS = 8


def _map_charger_type(rating_kw: float | None) -> str:
    kw = float(rating_kw) if rating_kw is not None and rating_kw > 0 else 7.4
    if kw <= 5.0:
        return "LEV_AC_3_3"
    if kw <= 15.0:
        return "AC_7_4"
    if kw <= 45.0:
        return "DC_30"
    if kw <= 90.0:
        return "DC_60"
    if kw <= 180.0:
        return "DC_120"
    return "HD_DC_240"


@dataclass(frozen=True)
class ShortlistedSitePlan:
    candidate_id: str
    district_id: str
    district_name: str
    site_name: str
    parcel_type: str
    latitude: float
    longitude: float
    estimated_cost_inr: float
    planned_config: dict[str, Any]
    reasoning_scores: dict[str, Any]


@dataclass(frozen=True)
class StatePlacementResult:
    state_id: str
    state_name: str
    budget_inr: float
    gap_analysis: dict[str, Any]
    recommended_districts: list[dict[str, Any]]
    sites: list[ShortlistedSitePlan]
    totals: dict[str, Any]
    curve_points: list[dict[str, float]]


def _load_state_inputs_from_db(
    state_id: str,
    cfg: RunConfig,
    eng: Engine,
) -> tuple[str, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load state metadata, district centroids, EV registrations, stations, and candidate sites from DB."""
    with eng.connect() as conn:
        st_row = (
            conn.execute(
                text(
                    """
                SELECT state_id, name,
                       ST_Y(ST_PointOnSurface(geom)) AS c_lat,
                       ST_X(ST_PointOnSurface(geom)) AS c_lon
                FROM core.states
                WHERE state_id = :sid;
                """
                ),
                {"sid": state_id},
            )
            .mappings()
            .fetchone()
        )
        if st_row is None:
            raise ValueError(f"State '{state_id}' not found in core.states")
        state_name = str(st_row["name"])

        dist_rows = (
            conn.execute(
                text(
                    """
                SELECT district_id, name AS district_name,
                       ST_Y(ST_PointOnSurface(geom)) AS center_lat,
                       ST_X(ST_PointOnSurface(geom)) AS center_lon
                FROM core.districts
                WHERE state_id = :sid
                ORDER BY name;
                """
                ),
                {"sid": state_id},
            )
            .mappings()
            .fetchall()
        )
        districts_df = pd.DataFrame([dict(r) for r in dist_rows])

        ev_rows = (
            conn.execute(
                text(
                    """
                SELECT
                    r.state_id AS state_code,
                    r.district_id,
                    COALESCE(d.name, 'Unmapped') AS district_name,
                    CASE WHEN e.category = 'OTHER' THEN 'LCV' ELSE e.category END AS category,
                    SUM(e.count)::BIGINT AS registrations
                FROM core.ev_registrations_by_category e
                JOIN core.rto r ON r.rto_id = e.rto_id
                LEFT JOIN core.districts d ON d.district_id = r.district_id
                WHERE r.state_id = :sid
                GROUP BY r.state_id, r.district_id, COALESCE(d.name, 'Unmapped'),
                         CASE WHEN e.category = 'OTHER' THEN 'LCV' ELSE e.category END;
                """
                ),
                {"sid": state_id},
            )
            .mappings()
            .fetchall()
        )
        ev_df = pd.DataFrame([dict(r) for r in ev_rows])

        st_rows = (
            conn.execute(
                text(
                    """
                SELECT
                    s.station_id,
                    s.state_id AS state_code,
                    s.district_id,
                    ST_Y(s.geom::geometry) AS lat,
                    ST_X(s.geom::geometry) AS lon,
                    0.95::DOUBLE PRECISION AS uptime
                FROM core.stations s
                WHERE s.state_id = :sid
                  AND s.status IN ('active', 'completed_new');
                """
                ),
                {"sid": state_id},
            )
            .mappings()
            .fetchall()
        )
        stations_df = pd.DataFrame([dict(r) for r in st_rows])

        cu_rows = (
            conn.execute(
                text(
                    """
                SELECT
                    cu.station_id,
                    COALESCE(cu.charger_rating_kw, cu.connector_rating_kw, 7.4)::DOUBLE PRECISION AS power_kw,
                    GREATEST(1, COALESCE(cu.connector_count, 1))::INTEGER AS count
                FROM core.charger_units cu
                JOIN core.stations s ON s.station_id = cu.station_id
                WHERE s.state_id = :sid
                  AND s.status IN ('active', 'completed_new');
                """
                ),
                {"sid": state_id},
            )
            .mappings()
            .fetchall()
        )
        units_df = pd.DataFrame([dict(r) for r in cu_rows])
        if not units_df.empty:
            units_df["charger_type"] = [_map_charger_type(pw) for pw in units_df["power_kw"]]

        cand_rows = (
            conn.execute(
                text(
                    """
                SELECT
                    candidate_id AS site_id,
                    COALESCE(site_name, candidate_id) AS site_name,
                    COALESCE(poi_type, 'default') AS parcel_type,
                    district_id,
                    ST_Y(geom) AS lat,
                    ST_X(geom) AS lon,
                    COALESCE(grid_dist_m, 500.0)::DOUBLE PRECISION AS grid_dist_m,
                    COALESCE(spare_kw, 80.0)::DOUBLE PRECISION AS spare_kw,
                    COALESCE(bays_max, 8)::INTEGER AS bays_max,
                    COALESCE(region_multiplier, 1.0)::DOUBLE PRECISION AS region_multiplier,
                    COALESCE(pop_density_km2, 500.0)::DOUBLE PRECISION AS pop_density_km2,
                    COALESCE(ntl_radiance, 5.0)::DOUBLE PRECISION AS ntl_radiance,
                    COALESCE(nearest_toll_km, 25.0)::DOUBLE PRECISION AS nearest_toll_km,
                    COALESCE(traffic_proxy, 0.0)::DOUBLE PRECISION AS nearest_toll_daily_pcu
                FROM core.candidate_sites
                WHERE state_id = :sid
                  AND district_id IS NOT NULL
                ORDER BY pop_density_km2 DESC, candidate_id;
                """
                ),
                {"sid": state_id},
            )
            .mappings()
            .fetchall()
        )
        cands_df = pd.DataFrame([dict(r) for r in cand_rows])

    return state_name, districts_df, ev_df, stations_df, units_df, cands_df


def run_state_placement(
    state_id: str,
    budget_inr: float,
    *,
    max_districts: int = DEFAULT_MAX_DISTRICTS,
    scenario: str = "base",
    alpha: float = 1.0,
    engine: Engine | None = None,
) -> StatePlacementResult:
    """Run real `evplan` demand/supply + placement optimization from DB tables for `state_id`."""
    eng = engine or get_engine()
    cfg = load_config()
    policy = cfg.policy.model_copy(update={"alpha": float(alpha)})
    scen_obj = cfg.scenarios.scenarios.get(scenario)
    cost_mult = float(scen_obj.cost_multiplier) if scen_obj is not None else 1.0

    state_name, districts_df, ev_df, stations_df, units_df, cands_df = _load_state_inputs_from_db(
        state_id, cfg, eng
    )

    dem_all = public_energy_demand(ev_df, cfg, region_col="state_code")
    active_evs = float(dem_all["active_evs"].sum()) if not dem_all.empty else 0.0
    total_demand = float(dem_all["public_demand_kwh_day"].sum()) if not dem_all.empty else 0.0

    sup_df = (
        station_effective_supply(stations_df, units_df, cfg)
        if not stations_df.empty and not units_df.empty
        else pd.DataFrame(
            columns=[
                "station_id",
                "state_code",
                "lat",
                "lon",
                "effective_supply_kwh_day",
                "supply_LEV",
                "supply_LMV",
                "supply_HD",
            ]
        )
    )
    existing_supply = float(sup_df["effective_supply_kwh_day"].sum()) if not sup_df.empty else 0.0
    unmet_kwh_day = max(0.0, total_demand - existing_supply)
    g_cap = min(1.0, unmet_kwh_day / max(1.0, total_demand)) if total_demand > 0 else 0.0

    gap_analysis = {
        "state_id": state_id,
        "state_name": state_name,
        "active_evs": round(active_evs, 1),
        "demand_kwh_day": round(total_demand, 2),
        "existing_stations": int(len(stations_df)),
        "existing_supply_kwh_day": round(existing_supply, 2),
        "unmet_kwh_day": round(unmet_kwh_day, 2),
        "g_cap": round(g_cap, 4),
    }

    if districts_df.empty or cands_df.empty:
        return StatePlacementResult(
            state_id=state_id,
            state_name=state_name,
            budget_inr=float(budget_inr),
            gap_analysis=gap_analysis,
            recommended_districts=[],
            sites=[],
            totals={
                "open_sites": 0,
                "new_units": 0,
                "estimated_cost_inr": 0.0,
                "added_served_kwh_day": 0.0,
                "leftover_budget_inr": float(budget_inr),
            },
            curve_points=[],
        )

    # Compute district-level EV demand (mapped RTOs; fallback to candidate pop weights if unmapped)
    ev_mapped = ev_df[ev_df["district_id"].notna()].copy()
    if not ev_mapped.empty:
        dem_dist = public_energy_demand(ev_mapped, cfg, region_col="district_id")
        dist_grp = (
            dem_dist.groupby(["district_id", "group"], as_index=False)["public_demand_kwh_day"]
            .sum()
            .pivot(index="district_id", columns="group", values="public_demand_kwh_day")
            .fillna(0.0)
        )
    else:
        dist_grp = pd.DataFrame(columns=["LEV", "LMV", "HD"])

    cand_counts = cands_df.groupby("district_id", as_index=False).agg(
        cand_count=("site_id", "count"),
        mean_pop=("pop_density_km2", "mean"),
    )
    cand_districts = districts_df.merge(cand_counts, on="district_id", how="inner")
    cand_districts["dist_demand"] = [
        float(dist_grp.loc[did].sum()) if did in dist_grp.index else 0.0
        for did in cand_districts["district_id"]
    ]
    cand_districts = cand_districts.sort_values(
        ["dist_demand", "mean_pop", "cand_count"], ascending=False
    ).head(max_districts)

    types_df = _types_dataframe(cfg)
    placer = LazyGreedyPlacer()

    city_ids: list[str] = []
    city_curves: dict[str, BenefitCurve] = {}
    city_instances: dict[str, PlacementInstance] = {}
    city_meta: dict[str, dict[str, Any]] = {}

    n_selected = max(1, len(cand_districts))
    fallback_dist_dem = max(500.0, total_demand / n_selected)

    for idx, drow in enumerate(cand_districts.to_dict(orient="records")):
        did = str(drow["district_id"])
        dname = str(drow["district_name"])
        c_sub = cands_df[cands_df["district_id"] == did].copy()
        if c_sub.empty:
            continue

        if did in dist_grp.index and float(dist_grp.loc[did].sum()) > 0:
            d_groups = {
                "LEV": float(dist_grp.loc[did].get("LEV", 0.0)),
                "LMV": float(dist_grp.loc[did].get("LMV", 0.0)),
                "HD": float(dist_grp.loc[did].get("HD", 0.0)),
            }
        else:
            d_groups = {
                "LEV": 0.35 * fallback_dist_dem,
                "LMV": 0.50 * fallback_dist_dem,
                "HD": 0.15 * fallback_dist_dem,
            }

        ex_sub = (
            sup_df[
                (
                    sup_df["lat"].between(
                        float(drow["center_lat"]) - 0.5, float(drow["center_lat"]) + 0.5
                    )
                )
                & (
                    sup_df["lon"].between(
                        float(drow["center_lon"]) - 0.5, float(drow["center_lon"]) + 0.5
                    )
                )
            ]
            if not sup_df.empty
            else pd.DataFrame()
        )
        ex_supply_dist = (
            float(ex_sub["effective_supply_kwh_day"].sum()) if not ex_sub.empty else 0.0
        )
        n_cands = int(min(18, len(c_sub)))
        inst_cap = max(float(budget_inr), 2_000_000.0)

        inst = _build_city_placement_instance(
            city_id=did,
            state_code=state_id,
            center_lat=float(drow["center_lat"]),
            center_lon=float(drow["center_lon"]),
            d_groups=d_groups,
            existing_stations_df=ex_sub,
            budget_cap_inr=inst_cap,
            n_cells=min(24, max(12, n_cands * 2)),
            n_candidates=n_cands,
            types_df=types_df,
            cfg=cfg,
            policy=policy,
            cost_multiplier=cost_mult,
            seed=cfg.params.seed + idx,
            is_urban=float(drow["mean_pop"]) >= 1500.0,
            real_cands_sub=c_sub,
        )
        full_res = placer.solve(inst)
        curve = benefit_curve(full_res.trace, region_id=did)
        city_ids.append(did)
        city_curves[did] = curve
        city_instances[did] = inst
        city_meta[did] = {
            "district_id": did,
            "district_name": dname,
            "d_groups": d_groups,
            "ex_supply_dist": ex_supply_dist,
        }

    if not city_ids:
        return StatePlacementResult(
            state_id=state_id,
            state_name=state_name,
            budget_inr=float(budget_inr),
            gap_analysis=gap_analysis,
            recommended_districts=[],
            sites=[],
            totals={
                "open_sites": 0,
                "new_units": 0,
                "estimated_cost_inr": 0.0,
                "added_served_kwh_day": 0.0,
                "leftover_budget_inr": float(budget_inr),
            },
            curve_points=[],
        )

    allocs_by_city = split_state(float(budget_inr), city_curves)

    rec_districts: list[dict[str, Any]] = []
    shortlisted: list[ShortlistedSitePlan] = []
    total_spend = 0.0
    total_added_sigma = 0.0
    total_new_units = 0

    for did in city_ids:
        alloc_amt = float(allocs_by_city.get(did, 0.0))
        if alloc_amt <= 0.0:
            continue
        inst = replace(city_instances[did], budget=alloc_amt)
        p_res: PlacementResult = placer.solve(inst)
        open_indices = [i for i, v in p_res.o.items() if v > 0]
        if not open_indices:
            continue

        all_c = inst.candidates
        max_pop = max(1.0, float(all_c["pop_density_km2"].max()))
        max_ntl = max(1.0, float(all_c["ntl_radiance"].max()))
        max_trf = max(1.0, float(all_c["nearest_toll_daily_pcu"].max()))
        max_gd = max(500.0, float(all_c["grid_dist_m"].max()))

        dist_spend = float(p_res.spend)
        dist_sigma = float(sum(inc.delta_sigma for inc in p_res.trace))
        dist_units = int(sum(p_res.n.values()))
        total_spend += dist_spend
        total_added_sigma += dist_sigma
        total_new_units += dist_units

        dname = str(city_meta[did]["district_name"])
        rec_districts.append(
            {
                "district_id": did,
                "district_name": dname,
                "allocated_budget_inr": round(alloc_amt, 2),
                "estimated_spend_inr": round(dist_spend, 2),
                "open_sites": len(open_indices),
                "new_units": dist_units,
                "added_kwh_day": round(dist_sigma, 2),
            }
        )

        type_rows = inst.types.set_index("charger_type").to_dict(orient="index")
        type_names = inst.types["charger_type"].tolist()

        for i_idx in open_indices:
            cand = inst.candidates.iloc[i_idx]
            exp = explain_site(inst, p_res, i_idx)
            raw_cid = str(cand["site_id"]).split("::")[-1]
            mix = {
                cname: int(p_res.n.get((i_idx, k), 0))
                for k, cname in enumerate(type_names)
                if int(p_res.n.get((i_idx, k), 0)) > 0
            }
            units_spec = [
                {
                    "charger_type": cname,
                    "power_kw": float(type_rows[cname]["power_kw"]),
                    "count": cnt,
                    "connector_type": "TYPE2"
                    if float(type_rows[cname]["power_kw"]) <= 22.0
                    else "CCS2",
                }
                for cname, cnt in mix.items()
            ]
            total_kw = sum(float(u["power_kw"]) * int(u["count"]) for u in units_spec)
            sp_inr = float(exp.site_cost_inr)
            factors = {
                "coverage_gain": round(
                    min(1.0, float(exp.marginal_sigma_kwh) / 500.0)
                    if exp.marginal_sigma_kwh > 0
                    else 0.35,
                    4,
                ),
                "demand": round(float(cand.get("pop_density_km2", 500.0)) / max_pop, 4),
                "traffic": round(float(cand.get("nearest_toll_daily_pcu", 0.0)) / max_trf, 4),
                "public_places": 0.9
                if str(cand.get("parcel_type", "")) in {"fuel_pump", "parking", "mall"}
                else 0.45,
                "readiness": round(min(1.0, float(cand.get("spare_kw", 60.0)) / 120.0), 4),
                "grid_proximity": round(
                    1.0 - min(1.0, float(cand.get("grid_dist_m", 500.0)) / max_gd), 4
                ),
                "economic_activity": round(float(cand.get("ntl_radiance", 5.0)) / max_ntl, 4),
            }
            planned_cfg = {
                "charger_mix": mix,
                "total_units": sum(mix.values()),
                "total_power_kw": round(total_kw, 2),
                "grid_tier": int(exp.grid_tier),
                "cost_breakdown_inr": exp.cost_breakdown_inr,
                "units": units_spec,
            }
            scores = {
                "marginal_sigma_kwh": round(float(exp.marginal_sigma_kwh), 2),
                "marginal_gain_per_lakh_inr": round(float(exp.marginal_gain_per_lakh_inr), 2),
                "lp_dual_per_kwh": round(float(exp.lp_dual_per_kwh), 4),
                "factor_scores": factors,
                "recommendation_reasons": [
                    f"Selected {', '.join(f'{v}x {k}' for k, v in mix.items())} ({total_kw:.1f} kW total, Grid Tier {exp.grid_tier})",
                    f"Grid distance {float(cand['grid_dist_m']):.0f} m (spare feeder ~{float(cand['spare_kw']):.0f} kW)",
                    f"WorldPop {float(cand['pop_density_km2']):.1f}/km2, VIIRS {float(cand['ntl_radiance']):.2f}, Toll {float(cand['nearest_toll_daily_pcu']):.0f} PCU/day",
                ],
            }
            shortlisted.append(
                ShortlistedSitePlan(
                    candidate_id=raw_cid,
                    district_id=did,
                    district_name=dname,
                    site_name=str(cand.get("site_name", raw_cid)),
                    parcel_type=str(cand.get("parcel_type", "default")),
                    latitude=float(cand["lat"]),
                    longitude=float(cand["lon"]),
                    estimated_cost_inr=round(sp_inr, 2),
                    planned_config=planned_cfg,
                    reasoning_scores=scores,
                )
            )

    # Summarize combined state curve points via real evplan.alloc_city.merge_city_curves
    merged_state_curve = merge_city_curves(
        city_curves, state_id, state_budget_cap=float(budget_inr)
    )
    curve_points = [
        {"budget_inr": round(float(b), 2), "added_kwh_day": round(float(g), 2)}
        for b, g in merged_state_curve.points[:15]
    ]

    return StatePlacementResult(
        state_id=state_id,
        state_name=state_name,
        budget_inr=float(budget_inr),
        gap_analysis=gap_analysis,
        recommended_districts=rec_districts,
        sites=shortlisted,
        totals={
            "open_sites": len(shortlisted),
            "new_units": total_new_units,
            "estimated_cost_inr": round(total_spend, 2),
            "added_served_kwh_day": round(total_added_sigma, 2),
            "leftover_budget_inr": round(max(0.0, float(budget_inr) - total_spend), 2),
        },
        curve_points=curve_points,
    )


def build_proposal_payload(
    state_id: str,
    budget_inr: float,
    *,
    scenario: str = "base",
    alpha: float = 1.0,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Generate structured proposal payload from PostgreSQL + `evplan` optimizer."""
    res = run_state_placement(
        state_id,
        budget_inr,
        scenario=scenario,
        alpha=alpha,
        engine=engine,
    )
    return {
        "source": "db+evplan",
        "scenario": scenario,
        "alpha": alpha,
        "gap_analysis": res.gap_analysis,
        "recommended_districts": res.recommended_districts,
        "totals": res.totals,
        "preview_sites": [
            {
                "candidate_id": s.candidate_id,
                "district_id": s.district_id,
                "district_name": s.district_name,
                "site_name": s.site_name,
                "parcel_type": s.parcel_type,
                "latitude": s.latitude,
                "longitude": s.longitude,
                "estimated_cost_inr": s.estimated_cost_inr,
                "planned_config": s.planned_config,
            }
            for s in res.sites
        ],
    }


def recompute_state_benefit_curve(
    state_id: str,
    *,
    budget_inr: float = 50_000_000.0,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Rebuild state benefit curve from live core.* rows, persist to `core.state_benefit_curves`, and refresh MVs."""
    eng = engine or get_engine()
    res = run_state_placement(state_id, budget_inr, engine=eng)
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO core.state_benefit_curves (
                    state_id, total_demand_kwh_day, existing_supply_kwh_day, curve_points, computed_at
                )
                VALUES (
                    :sid, :dem, :sup, CAST(:pts AS jsonb), now()
                )
                ON CONFLICT (state_id) DO UPDATE
                SET total_demand_kwh_day = EXCLUDED.total_demand_kwh_day,
                    existing_supply_kwh_day = EXCLUDED.existing_supply_kwh_day,
                    curve_points = EXCLUDED.curve_points,
                    computed_at = now();
                """
            ),
            {
                "sid": state_id,
                "dem": float(res.gap_analysis["demand_kwh_day"]),
                "sup": float(res.gap_analysis["existing_supply_kwh_day"]),
                "pts": json.dumps(res.curve_points),
            },
        )
        if not math.isnan(float(budget_inr)):
            conn.execute(text("SELECT core.refresh_planner_mvs();"))

    return {
        "state_id": state_id,
        "state_name": res.state_name,
        "demand_kwh_day": res.gap_analysis["demand_kwh_day"],
        "existing_supply_kwh_day": res.gap_analysis["existing_supply_kwh_day"],
        "curve_points_count": len(res.curve_points),
    }


def run_state_placement_v2(
    state_id: str,
    budget_inr: float,
    *,
    horizon_year: int = 2030,
    scenario: str = "base",
    seed: int = 42,
    run_id: str | None = None,
    persist: bool = True,
    engine: Engine | None = None,
) -> Any:
    """Run v2 Compliance-First + Efficiency site recommendation optimizer (`evplan.recsys.optimizer_v2`).

    Keeps v1 `run_state_placement` callable unchanged while exposing `RecommendedSite` output,
    policy compliance closing (urban grid set cover + highway/HDV DP), E2SFCA efficiency
    placement, pilot MILP optimality gap validation, and persistence to `core.recommendations`.
    """
    from evplan.recsys.optimizer_v2 import run_state_placement_v2 as _run_v2

    return _run_v2(
        state_id,
        budget_inr,
        horizon_year=horizon_year,
        scenario=scenario,
        seed=seed,
        run_id=run_id,
        persist=persist,
        engine=engine,
    )

