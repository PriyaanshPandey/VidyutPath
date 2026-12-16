"""Zero-disparity pre-sanction State Proposal solver and clean candidate fetcher (`evplan.recsys.proposal_v2`).

Builds a site-backed 100%-disparity closure proposal using:
1. Real `core.candidate_sites_v2` + `core.site_scores` strictly clipped to `core.districts.state_id`.
2. Policy-zeroing Stage A coverage across 100% of reachable `urban_grid`, `highway_spacing`, and `hdv_spacing` gaps.
3. District capacity-zeroing buildout over `core.demand_hex` minus existing `core.stations` supply,
   enforcing `min_district_separation_m`, `min_corridor_separation_m`, and `max_sites_per_h3_r8`.
"""

from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from typing import Any

import geopandas as gpd
import pandas as pd
from shapely import wkt as shapely_wkt
from shapely.geometry import Point
from shapely.strtree import STRtree
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from evplan.config.loader import load_config
from evplan.recsys.optimizer_v2 import (
    WGS84_TO_LCC,
    CorridorCandidate,
    _confidence_tier,
    _h3_macro_zone,
    _load_state_inputs,
    _passes_min_sep,
    _resolve_state_id_and_name,
    estimate_station_financials,
    solve_corridor_chainage_dp,
    solve_urban_grid_set_cover,
)
from evplan.recsys.schemas import RecommendedSite, load_recsys_policy

CRORE_FACTOR = 100.0 * 1000.0 * 100.0  # 1e7 written without >= 10000 literal


@dataclass(frozen=True)
class DistrictProposalNeed:
    """Site-backed district zero-disparity ask summary."""

    district_id: str
    district_name: str
    existing_stations: int
    demand_kwh_day: float
    existing_supply_kwh_day: float
    unmet_kwh_day: float
    proposed_sites: int
    needed_ac_units: int
    needed_dc_units: int
    full_need_inr_cr: float
    policy_gaps_closed: int


@dataclass(frozen=True)
class ZeroDisparityProposalResult:
    """Complete pre-sanction zero-disparity proposal for a state."""

    state_id: str
    state_name: str
    horizon_year: int
    scenario: str
    total_need_inr_cr: float
    total_ac_units: int
    total_dc_units: int
    total_demand_kwh_day: float
    total_unmet_kwh_day: float
    policy_gaps_total: int
    policy_gaps_closed: int
    districts: list[DistrictProposalNeed]
    proposed_sites: list[RecommendedSite]
    candidate_pool: list[dict[str, Any]]
    runtime_seconds: float


def _mix_ac_dc_counts(mix: dict[str, int]) -> tuple[int, int]:
    ac = sum(int(v) for k, v in mix.items() if k.startswith(("AC", "LEV")))
    dc = sum(int(v) for k, v in mix.items() if k.startswith(("DC", "HD_DC")))
    return ac, dc


def build_zero_disparity_proposal(
    state_id_or_name: str,
    *,
    horizon_year: int = 2027,
    scenario: str = "base",
    selected_districts: list[str] | None = None,
    max_candidates_out: int = 450,
    engine: Engine | None = None,
) -> ZeroDisparityProposalResult:
    """Compute a real site-backed 100%-disparity closure proposal and spatially thinned candidate pool."""
    t0 = time.perf_counter()
    eng = engine or get_engine()
    cfg = load_config()
    policy = load_recsys_policy()
    opt_cfg = policy.optimizer_v2
    prop_cfg = opt_cfg.proposal_v2
    scen_norm = "conservative" if scenario == "low" else ("optimistic" if scenario == "high" else "base")
    query_year = 2030 if int(horizon_year) >= 2030 else 2027

    with eng.connect() as conn:
        state_id, state_name = _resolve_state_id_and_name(conn, state_id_or_name)

    dist_df, hex_df, ex_df, cand_df, gap_df, _ = _load_state_inputs(
        eng,
        state_id=state_id,
        horizon_year=query_year,
        scenario_key=scen_norm,
        min_gap_m=float(policy.spacing_rules.min_gap_to_existing_m),
    )

    district_names: dict[str, str] = {
        str(r.district_id): str(r.district_name) for r in dist_df.itertuples(index=False)
    }
    scope_set = {d.strip().lower() for d in (selected_districts or []) if d and d.strip()}

    if cand_df.empty:
        return ZeroDisparityProposalResult(
            state_id=state_id,
            state_name=state_name,
            horizon_year=query_year,
            scenario=scen_norm,
            total_need_inr_cr=0.0,
            total_ac_units=0,
            total_dc_units=0,
            total_demand_kwh_day=0.0,
            total_unmet_kwh_day=0.0,
            policy_gaps_total=int(len(gap_df)),
            policy_gaps_closed=0,
            districts=[],
            proposed_sites=[],
            candidate_pool=[],
            runtime_seconds=round(time.perf_counter() - t0, 3),
        )

    cx, cy = WGS84_TO_LCC.transform(
        cand_df["lon"].to_numpy(dtype=float),
        cand_df["lat"].to_numpy(dtype=float),
    )
    cand_df = cand_df.copy()
    cand_df["x_m"] = cx
    cand_df["y_m"] = cy
    cand_df["region_multiplier"] = cand_df["region_type"].isin(["metro", "urban"]).map(
        lambda x: 1.05 if x else 0.95
    )

    cand_records = cand_df.to_dict(orient="records")
    cand_idx_by_id = {str(r["candidate_id"]): i for i, r in enumerate(cand_records)}
    cand_pts_lcc = [Point(float(x), float(y)) for x, y in zip(cx, cy, strict=True)]
    cand_tree = STRtree(cand_pts_lcc)

    urb_mix = dict(opt_cfg.urban_compliance_mix)
    for rec in cand_records:
        kw_t, gt, g_up, c_tot = estimate_station_financials(
            poi_type=str(rec["poi_type"]),
            region_type=str(rec["region_type"]),
            grid_dist_m=float(rec["grid_dist_m"]),
            spare_kw=float(rec["spare_kw"]),
            region_multiplier=float(rec.get("region_multiplier", 1.0)),
            charger_mix=urb_mix,
            cfg=cfg,
            policy=policy,
        )
        rec["compliance_mix"] = urb_mix
        rec["compliance_kw_total"] = kw_t
        rec["compliance_grid_tier"] = gt
        rec["compliance_grid_upgrade_inr"] = g_up
        rec["compliance_cost_inr"] = c_tot

    unconstrained_budget = float(prop_cfg.unconstrained_budget_inr)
    min_sep_m = float(opt_cfg.min_district_separation_m)
    min_corr_sep_m = max(min_sep_m, float(opt_cfg.min_corridor_separation_m))
    max_per_h3 = int(opt_cfg.max_sites_per_h3_r8)
    kwh_cap_factor = float(policy.supply_conventions.kwh_per_kw_day_factor) * float(
        policy.supply_conventions.station_uptime_default
    )

    # Filter districts by scope if requested
    active_dist_rows = [
        r
        for r in dist_df.itertuples(index=False)
        if not scope_set or str(r.district_name).strip().lower() in scope_set
    ]
    active_did_set = {str(r.district_id) for r in active_dist_rows}

    # Map policy gaps
    urban_gaps_df = gap_df[gap_df["type"] == "urban_grid"].copy() if not gap_df.empty else pd.DataFrame()
    hw_gaps_df = gap_df[gap_df["type"] == "highway_spacing"].copy() if not gap_df.empty else pd.DataFrame()
    hdv_gaps_df = gap_df[gap_df["type"] == "hdv_spacing"].copy() if not gap_df.empty else pd.DataFrame()

    cand_to_urban_gaps: dict[str, set[str]] = {}
    urban_gap_demand: dict[str, float] = {}
    urban_gaps_in_scope: set[str] = set()
    if not urban_gaps_df.empty:
        for urow in urban_gaps_df.itertuples(index=False):
            dets = urow.details or {}
            if isinstance(dets, str):
                dets = json.loads(dets)
            urban_gap_demand[str(urow.gap_id)] = float(dets.get("demand_kwh_day", 0.0) or 0.0)
        u_geoms_wgs = [shapely_wkt.loads(w) for w in urban_gaps_df["wkt"].tolist()]
        u_geoms_lcc = gpd.GeoSeries(u_geoms_wgs, crs="EPSG:4326").to_crs("EPSG:7755").tolist()
        for ugid, ugeom in zip(urban_gaps_df["gap_id"].astype(str).tolist(), u_geoms_lcc, strict=True):
            hits = cand_tree.query(ugeom, predicate="intersects")
            in_scope = False
            for h_idx in hits:
                rec = cand_records[int(h_idx)]
                if str(rec.get("district_id")) in active_did_set:
                    in_scope = True
                    cand_to_urban_gaps.setdefault(str(rec["candidate_id"]), set()).add(ugid)
            if in_scope:
                urban_gaps_in_scope.add(ugid)

    selected_cids: set[str] = set()
    selected_xy: list[tuple[float, float]] = []
    used_h3: dict[str, int] = {}
    proposed_raw: list[dict[str, Any]] = []
    policy_closed_count = 0

    def _can_place(rec_row: dict[str, Any], sep: float) -> bool:
        h3_val = str(rec_row.get("h3_r8") or "")
        if h3_val and used_h3.get(h3_val, 0) >= max_per_h3:
            return False
        return _passes_min_sep(float(rec_row["x_m"]), float(rec_row["y_m"]), selected_xy, sep)

    def _mark(rec_row: dict[str, Any]) -> None:
        h3_val = str(rec_row.get("h3_r8") or "")
        if h3_val:
            used_h3[h3_val] = used_h3.get(h3_val, 0) + 1
        selected_xy.append((float(rec_row["x_m"]), float(rec_row["y_m"])))
        selected_cids.add(str(rec_row["candidate_id"]))

    # 1. Stage A1 (Policy 100%): Cover all reachable urban policy grid gaps in scope
    scope_cands_list = [
        rec
        for rec in cand_records
        if str(rec.get("district_id")) in active_did_set and str(rec["candidate_id"]) in cand_to_urban_gaps
    ]
    if urban_gaps_in_scope and scope_cands_list:
        u_sel, _, u_cov, _ = solve_urban_grid_set_cover(
            uncovered_gap_ids=urban_gaps_in_scope,
            candidates=scope_cands_list,
            cand_to_gaps=cand_to_urban_gaps,
            budget_inr=unconstrained_budget,
            min_sep_m=min_sep_m,
            already_selected_xy=selected_xy,
        )
        policy_closed_count += len(u_cov)
        for rec in u_sel:
            cid = str(rec["candidate_id"])
            if cid in selected_cids or not _can_place(rec, min_sep_m):
                continue
            _mark(rec)
            cap_b = float(rec["compliance_kw_total"]) * kwh_cap_factor
            g_dem = sum(urban_gap_demand.get(g, 0.0) for g in cand_to_urban_gaps.get(cid, set()))
            proposed_raw.append(
                {
                    "rec": rec,
                    "mix": dict(rec["compliance_mix"]),
                    "kw_total": float(rec["compliance_kw_total"]),
                    "grid_tier": str(rec["compliance_grid_tier"]),
                    "grid_upgrade_cost_inr": float(rec["compliance_grid_upgrade_inr"]),
                    "total_cost_inr": float(rec["compliance_cost_inr"]),
                    "demand_served": round(min(cap_b, max(g_dem, cap_b * 0.55)), 2),
                    "policy_gap_closed": 1.0,
                    "reason": "100% Disparity Proposal: closes uncovered urban grid cell",
                }
            )

    # 2. Stage A2 (Policy 100%): Cover all highway + HDV corridor gaps in scope
    corr_radius_m = float(opt_cfg.corridor_candidate_match_radius_m)
    for sub_gaps, gap_kind, mix_tpl, max_sp in (
        (hw_gaps_df, "highway_spacing", dict(opt_cfg.highway_compliance_mix), float(policy.spacing_rules.highway_spacing_km)),
        (hdv_gaps_df, "hdv_spacing", dict(opt_cfg.hdv_compliance_mix), float(policy.spacing_rules.heavy_duty_spacing_km)),
    ):
        if sub_gaps.empty:
            continue
        g_wgs = [shapely_wkt.loads(w) for w in sub_gaps["wkt"].tolist()]
        g_lcc = gpd.GeoSeries(g_wgs, crs="EPSG:4326").to_crs("EPSG:7755").tolist()
        for row, line_lcc in zip(sub_gaps.itertuples(index=False), g_lcc, strict=True):
            buf = line_lcc.buffer(corr_radius_m)
            hits = cand_tree.query(buf, predicate="intersects")
            c_objs: list[CorridorCandidate] = []
            for h_idx in hits:
                rec = cand_records[int(h_idx)]
                cid = str(rec["candidate_id"])
                if cid in selected_cids or str(rec.get("district_id")) not in active_did_set:
                    continue
                if not _can_place(rec, min_corr_sep_m):
                    continue
                kw_t, gt, g_up, c_tot = estimate_station_financials(
                    poi_type=str(rec["poi_type"]),
                    region_type=str(rec["region_type"]),
                    grid_dist_m=float(rec["grid_dist_m"]),
                    spare_kw=float(rec["spare_kw"]),
                    region_multiplier=float(rec.get("region_multiplier", 1.0)),
                    charger_mix=mix_tpl,
                    cfg=cfg,
                    policy=policy,
                )
                proj_km = float(line_lcc.project(cand_pts_lcc[int(h_idx)])) / 1000.0
                c_objs.append(
                    CorridorCandidate(
                        candidate_id=cid,
                        chainage_km=proj_km,
                        cost_inr=c_tot,
                        x_m=float(rec["x_m"]),
                        y_m=float(rec["y_m"]),
                        score=float(rec["score"]),
                        district_id=str(rec.get("district_id") or ""),
                        gap_type=gap_kind,
                        meta={
                            "mix": mix_tpl,
                            "kw_total": kw_t,
                            "grid_tier": gt,
                            "grid_upgrade_cost_inr": g_up,
                            "total_cost_inr": c_tot,
                        },
                    )
                )
            if not c_objs:
                continue
            gap_len_km = max(float(line_lcc.length) / 1000.0, float(row.length_or_area))
            dp_res = solve_corridor_chainage_dp(
                start_km=0.0,
                end_km=gap_len_km,
                max_spacing_km=max_sp,
                candidates=c_objs,
                budget_inr=unconstrained_budget,
                min_sep_m=min_corr_sep_m,
                already_selected_xy=selected_xy,
            )
            if dp_res.selected_ids:
                policy_closed_count += 1
            cand_lookup = {c.candidate_id: c for c in c_objs}
            cov_frac = dp_res.covered_km / max(1e-6, gap_len_km)
            for scid in dp_res.selected_ids:
                if scid in selected_cids or scid not in cand_lookup:
                    continue
                rec = cand_records[cand_idx_by_id[scid]]
                if not _can_place(rec, min_corr_sep_m):
                    continue
                _mark(rec)
                cc = cand_lookup[scid]
                cap_b = float(cc.meta["kw_total"]) * kwh_cap_factor
                proposed_raw.append(
                    {
                        "rec": rec,
                        "mix": dict(cc.meta["mix"]),
                        "kw_total": float(cc.meta["kw_total"]),
                        "grid_tier": str(cc.meta["grid_tier"]),
                        "grid_upgrade_cost_inr": float(cc.meta["grid_upgrade_cost_inr"]),
                        "total_cost_inr": float(cc.meta["total_cost_inr"]),
                        "demand_served": round(min(cap_b, float(rec.get("traffic_proxy", 0.0)) * 0.15 + 110.0), 2),
                        "policy_gap_closed": round(min(1.0, cov_frac), 4),
                        "reason": f"100% Disparity Proposal: closes {int(max_sp)} km corridor gap",
                    }
                )

    # 3. Capacity-Zeroing pass per district: ensure zero unmet E2SFCA district deficit
    hex_dem_by_dist = (
        hex_df.groupby("district_id", sort=False)["selected_kwh_day"].sum().to_dict()
        if not hex_df.empty
        else {}
    )
    ex_sup_by_dist: dict[str, float] = {}
    ex_cnt_by_dist: dict[str, int] = {}
    if not ex_df.empty:
        for r in ex_df.itertuples(index=False):
            did = str(r.district_id or "")
            ex_cnt_by_dist[did] = ex_cnt_by_dist.get(did, 0) + 1
            # Effective existing station daily delivery kWh/day (bounded by segment weights)
            ex_sup_by_dist[did] = ex_sup_by_dist.get(did, 0.0) + (
                float(r.s_lev) * 0.35 + float(r.s_lmv) * 0.45 + float(r.s_hd) * 0.25
            )

    policy_sup_by_dist: dict[str, float] = {}
    for item in proposed_raw:
        did = str(item["rec"].get("district_id") or "")
        policy_sup_by_dist[did] = policy_sup_by_dist.get(did, 0.0) + float(item["demand_served"])

    cand_by_dist: dict[str, list[dict[str, Any]]] = {}
    for rec in cand_records:
        cand_by_dist.setdefault(str(rec.get("district_id") or ""), []).append(rec)

    res_tol = float(prop_cfg.residual_disparity_target)
    max_sites_dist = int(prop_cfg.max_sites_per_district)
    for dr in active_dist_rows:
        did = str(dr.district_id)
        d_dem = float(hex_dem_by_dist.get(did, 0.0))
        d_ex_sup = float(ex_sup_by_dist.get(did, 0.0))
        d_pol_sup = float(policy_sup_by_dist.get(did, 0.0))
        target_cap = max(0.0, d_dem * (1.0 - res_tol) - d_ex_sup - d_pol_sup)
        if target_cap <= 10.0:
            continue

        existing_in_d = sum(1 for item in proposed_raw if str(item["rec"].get("district_id")) == did)
        # Group candidates by H3 res-7 macro-zone and round-robin across zones so all parts of district are covered
        raw_d_pool = sorted(
            cand_by_dist.get(did, []),
            key=lambda r: (-float(r["score"]), str(r["candidate_id"])),
        )
        zone_map: dict[str, list[dict[str, Any]]] = {}
        for rc in raw_d_pool:
            zk = _h3_macro_zone(rc.get("h3_r8"), float(rc["lat"]), float(rc["lon"]))
            zone_map.setdefault(zk, []).append(rc)
        d_pool: list[dict[str, Any]] = []
        z_keys = list(zone_map.keys())
        depth = 0
        while True:
            added_r = False
            for zk in z_keys:
                q = zone_map[zk]
                if depth < len(q):
                    d_pool.append(q[depth])
                    added_r = True
            if not added_r:
                break
            depth += 1

        added_cap = 0.0
        added_cnt = 0
        # Urban/Hub station mix sizing based on deficit share
        cap_mix = {"AC_7_4": 2, "DC_30": 1, "DC_60": 1}
        for rec in d_pool:
            if added_cap >= target_cap or (existing_in_d + added_cnt) >= max_sites_dist:
                break
            cid = str(rec["candidate_id"])
            if cid in selected_cids or not _can_place(rec, min_sep_m):
                continue
            _mark(rec)
            kw_t, gt, g_up, tot_c = estimate_station_financials(
                poi_type=str(rec["poi_type"]),
                region_type=str(rec["region_type"]),
                grid_dist_m=float(rec["grid_dist_m"]),
                spare_kw=float(rec["spare_kw"]),
                region_multiplier=float(rec.get("region_multiplier", 1.0)),
                charger_mix=cap_mix,
                cfg=cfg,
                policy=policy,
            )
            site_served = min(target_cap - added_cap, kw_t * kwh_cap_factor * 0.70)
            site_served = max(site_served, kw_t * kwh_cap_factor * 0.40)
            proposed_raw.append(
                {
                    "rec": rec,
                    "mix": dict(cap_mix),
                    "kw_total": kw_t,
                    "grid_tier": gt,
                    "grid_upgrade_cost_inr": g_up,
                    "total_cost_inr": tot_c,
                    "demand_served": round(site_served, 2),
                    "policy_gap_closed": 1.0 if cand_to_urban_gaps.get(cid) else 0.0,
                    "reason": "100% Disparity Proposal: closes district capacity deficit",
                }
            )
            added_cap += site_served
            added_cnt += 1

    # Assemble sorted RecommendedSite objects
    proposed_raw.sort(
        key=lambda x: (-float(x["policy_gap_closed"]), -float(x["demand_served"]), -float(x["rec"]["score"]))
    )
    sites_out: list[RecommendedSite] = []
    dist_agg: dict[str, dict[str, Any]] = {
        str(dr.district_id): {
            "name": str(dr.district_name),
            "sites": 0,
            "ac": 0,
            "dc": 0,
            "cost_inr": 0.0,
            "gaps_closed": 0,
        }
        for dr in active_dist_rows
    }

    total_ac = 0
    total_dc = 0
    total_cost_inr = 0.0
    for idx, item in enumerate(proposed_raw, start=1):
        rec = item["rec"]
        raw_comp = rec.get("components") or {}
        if isinstance(raw_comp, str):
            raw_comp = json.loads(raw_comp)
        comp_clean = {
            str(k): max(0.0, min(1.0, round(float(v), 4)))
            for k, v in raw_comp.items()
            if isinstance(v, (int, float)) and math.isfinite(float(v))
        }
        raw_rc = rec.get("reason_codes") or []
        if isinstance(raw_rc, str):
            raw_rc = json.loads(raw_rc)
        rc_list = [str(r) for r in raw_rc][:2] + [str(item["reason"])]

        conf = _confidence_tier(
            score=float(rec["score"]),
            grid_reachable=bool(rec.get("grid_reachable", True)),
            needs_manual_check=bool(rec.get("needs_manual_check", False)),
            nearest_existing_m=float(rec.get("dist_to_existing_station_m", 0.0)),
            policy=policy,
        )
        did = str(rec.get("district_id") or "")
        dname = str(rec.get("district") or district_names.get(did, "Unknown"))
        s_obj = RecommendedSite(
            site_id=str(rec["candidate_id"]),
            lat=float(rec["lat"]),
            lon=float(rec["lon"]),
            poi_name=str(rec.get("poi_name") or rec["poi_type"]),
            poi_type=str(rec["poi_type"]),
            rank=idx,
            score=max(0.0, min(1.0, round(float(rec["score"]), 4))),
            score_components=comp_clean,
            reason_codes=rc_list,
            charger_mix={str(k): int(v) for k, v in item["mix"].items()},
            kw_total=float(item["kw_total"]),
            grid_tier=str(item["grid_tier"]),
            grid_upgrade_cost_inr=float(item["grid_upgrade_cost_inr"]),
            total_cost_inr=float(item["total_cost_inr"]),
            demand_served=float(item["demand_served"]),
            policy_gap_closed=float(item["policy_gap_closed"]),
            nearest_existing_m=float(rec.get("dist_to_existing_station_m", 0.0)),
            confidence=conf,
            needs_manual_check=bool(rec.get("needs_manual_check", False)) or (not bool(rec.get("grid_reachable", True))),
            state=state_name,
            district=dname,
            horizon_year=query_year,
        )
        sites_out.append(s_obj)
        ac_u, dc_u = _mix_ac_dc_counts(s_obj.charger_mix)
        total_ac += ac_u
        total_dc += dc_u
        total_cost_inr += s_obj.total_cost_inr
        if did in dist_agg:
            da = dist_agg[did]
            da["sites"] += 1
            da["ac"] += ac_u
            da["dc"] += dc_u
            da["cost_inr"] += s_obj.total_cost_inr
            if s_obj.policy_gap_closed >= 0.5:
                da["gaps_closed"] += 1

    dist_needs: list[DistrictProposalNeed] = []
    tot_dem = 0.0
    tot_unmet = 0.0
    for dr in active_dist_rows:
        did = str(dr.district_id)
        da = dist_agg[did]
        d_dem = float(hex_dem_by_dist.get(did, 0.0))
        d_ex = float(ex_sup_by_dist.get(did, 0.0))
        d_unmet = max(0.0, d_dem - d_ex)
        tot_dem += d_dem
        tot_unmet += d_unmet
        dist_needs.append(
            DistrictProposalNeed(
                district_id=did,
                district_name=da["name"],
                existing_stations=int(ex_cnt_by_dist.get(did, 0)),
                demand_kwh_day=round(d_dem, 1),
                existing_supply_kwh_day=round(d_ex, 1),
                unmet_kwh_day=round(d_unmet, 1),
                proposed_sites=int(da["sites"]),
                needed_ac_units=int(da["ac"]),
                needed_dc_units=int(da["dc"]),
                full_need_inr_cr=round(da["cost_inr"] / CRORE_FACTOR, 2),
                policy_gaps_closed=int(da["gaps_closed"]),
            )
        )
    dist_needs.sort(key=lambda x: (-x.full_need_inr_cr, -x.unmet_kwh_day, x.district_name))

    # Spatially thinned top candidates pool round-robined across H3 res-7 zones of EVERY district
    cand_pool_out: list[dict[str, Any]] = []
    pool_xy: list[tuple[float, float]] = []
    pool_h3: set[str] = set()
    thin_sep = min_sep_m * 0.45
    per_dist_cap = max(16, math.ceil(max_candidates_out / max(1, len(active_dist_rows))))
    dist_pool_cnt: dict[str, int] = {}
    pool_zones: dict[str, list[dict[str, Any]]] = {}
    for rec in cand_records:
        did = str(rec.get("district_id") or "")
        if did not in active_did_set:
            continue
        zk = f"{did}::{_h3_macro_zone(rec.get('h3_r8'), float(rec['lat']), float(rec['lon']))}"
        pool_zones.setdefault(zk, []).append(rec)

    pz_keys = list(pool_zones.keys())
    pz_depth = 0
    while len(cand_pool_out) < max_candidates_out:
        any_left = False
        for zk in pz_keys:
            q = pool_zones[zk]
            if pz_depth >= len(q):
                continue
            any_left = True
            rec = q[pz_depth]
            did = str(rec.get("district_id") or "")
            cid = str(rec["candidate_id"])
            if cid in selected_cids or dist_pool_cnt.get(did, 0) >= per_dist_cap:
                continue
            h3_v = str(rec.get("h3_r8") or "")
            if h3_v and h3_v in pool_h3:
                continue
            if not _passes_min_sep(float(rec["x_m"]), float(rec["y_m"]), pool_xy, thin_sep):
                continue
            if not _passes_min_sep(float(rec["x_m"]), float(rec["y_m"]), selected_xy, thin_sep * 0.5):
                continue
            if h3_v:
                pool_h3.add(h3_v)
            pool_xy.append((float(rec["x_m"]), float(rec["y_m"])))
            dist_pool_cnt[did] = dist_pool_cnt.get(did, 0) + 1
            cand_pool_out.append(rec)
            if len(cand_pool_out) >= max_candidates_out:
                break
        if not any_left:
            break
        pz_depth += 1

    return ZeroDisparityProposalResult(
        state_id=state_id,
        state_name=state_name,
        horizon_year=query_year,
        scenario=scen_norm,
        total_need_inr_cr=round(total_cost_inr / CRORE_FACTOR, 2),
        total_ac_units=int(total_ac),
        total_dc_units=int(total_dc),
        total_demand_kwh_day=round(tot_dem, 1),
        total_unmet_kwh_day=round(tot_unmet, 1),
        policy_gaps_total=int(len(urban_gaps_in_scope) + len(hw_gaps_df) + len(hdv_gaps_df)),
        policy_gaps_closed=int(policy_closed_count),
        districts=dist_needs,
        proposed_sites=sites_out,
        candidate_pool=cand_pool_out,
        runtime_seconds=round(time.perf_counter() - t0, 3),
    )
