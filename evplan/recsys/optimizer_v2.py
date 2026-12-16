"""Phase 5: Compliance-First + Efficiency Charger Site Optimiser v2 (`evplan.recsys.optimizer_v2`).

Implements:
- Stage A (Compliance): Urban grid greedy weighted set cover + Highway/HDV exact 1D Dynamic
  Programming over chainage (`solve_urban_grid_set_cover`, `solve_corridor_chainage_dp`).
- Stage B (Efficiency): `LazyGreedyPlacer` on real `core.demand_hex` & `core.site_scores` eligible
  candidates (`exclusion_reason IS NULL`), with `spare_kw`-first BEE/SERC grid upgrade cost model,
  segment-aligned charger mix (`AC_7_4`, `DC_30`, `DC_60`, `HD_DC_240`), intra-district diversity
  spacing, and `evplan.alloc_city.split_state` district budget splitting.
- Pilot Validation Hook: runs `MILPPlacer` (HiGHS) on one pilot district and reports the greedy
  optimality gap (%).
- Persistence: idempotent write of validated `RecommendedSite` rows into `core.recommendation_runs`
  and `core.recommendations`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
from dataclasses import dataclass, replace
from typing import Any, Literal

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy import sparse
from scipy.spatial import cKDTree
from shapely import wkt as shapely_wkt
from shapely.geometry import Point
from shapely.strtree import STRtree
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from evplan.alloc_city import BenefitCurve, benefit_curve, merge_city_curves, split_state
from evplan.config.loader import load_config
from evplan.config.models import RunConfig
from evplan.demand import linear_unit_capacity
from evplan.placement import LazyGreedyPlacer, MILPPlacer, PlacementInstance, PlacementParams
from evplan.recsys.demand_surface import _scenario_key
from evplan.recsys.schemas import PolicyRecsysConfig, RecommendedSite, load_recsys_policy
from evplan.recsys.service_helpers import get_cached_state_supply
from evplan.spatial import make_decay_fn

WGS84_TO_LCC = Transformer.from_crs("EPSG:4326", "EPSG:7755", always_xy=True)
KM_PER_DEG_LAT = 111.32


@dataclass(frozen=True)
class CorridorCandidate:
    """Eligible roadside candidate projected onto a highway/HDV compliance gap."""

    candidate_id: str
    chainage_km: float
    cost_inr: float
    x_m: float
    y_m: float
    score: float
    district_id: str
    gap_type: str
    meta: dict[str, Any]


@dataclass(frozen=True)
class CorridorDPResult:
    """Result of Stage A corridor chainage dynamic programming."""

    selected_ids: list[str]
    total_cost_inr: float
    covered_km: float
    uncovered_km: float
    remaining_gaps_km: list[tuple[float, float]]
    fully_covered: bool


@dataclass(frozen=True)
class PilotMilpGapReport:
    """Greedy vs HiGHS MILP validation report on one pilot district."""

    district_id: str
    district_name: str
    candidate_count: int
    cell_count: int
    budget_inr: float
    greedy_o1_sigma: float
    milp_o1_sigma: float
    milp_status: str
    optimality_gap_pct: float
    greedy_spend_inr: float
    milp_spend_inr: float


@dataclass(frozen=True)
class OptimizerV2Result:
    """Complete result returned by `run_state_placement_v2`."""

    run_id: str
    state_id: str
    state_name: str
    horizon_year: int
    scenario: str
    budget_inr: float
    seed: int
    total_spend_inr: float
    stage_a_sites: int
    stage_b_sites: int
    uncovered_urban_gaps: int
    uncovered_highway_km: float
    uncovered_hdv_km: float
    pilot_milp_gap: PilotMilpGapReport | None
    recommended_districts: list[dict[str, Any]]
    sites: list[RecommendedSite]
    curve_points: list[dict[str, float]]
    runtime_seconds: float
    persisted: bool


def _map_parcel_type(poi_type: str, cfg: RunConfig) -> str:
    p = str(poi_type or "").strip().lower()
    if p in cfg.costs.site_costs:
        return p
    if p in {"rest_area_food", "food_plaza", "highway_rest"}:
        return "fuel_pump" if "fuel_pump" in cfg.costs.site_costs else "default"
    if p in {"transit_station", "bus_depot", "urban_fill_poi"}:
        return "parking" if "parking" in cfg.costs.site_costs else "default"
    if "mall" in p or "supermarket" in p:
        return "mall" if "mall" in cfg.costs.site_costs else "default"
    return "default"


def _upstream_upgrade_cost_inr(kw_total: float, policy: PolicyRecsysConfig) -> tuple[str, float]:
    up = policy.cost_benchmarks.upstream_station_upgrade_inr
    if kw_total <= 50.0:
        return "BEE_UPTO_50KW", float(up.up_to_50_kw)
    if kw_total <= 100.0:
        return "BEE_UPTO_100KW", float(up.up_to_100_kw)
    if kw_total <= 150.0:
        return "BEE_UPTO_150KW", float(up.up_to_150_kw)
    return "BEE_ABOVE_150KW", float(up.above_150_kw)


def estimate_station_financials(
    *,
    poi_type: str,
    region_type: str,
    grid_dist_m: float,
    spare_kw: float,
    region_multiplier: float,
    charger_mix: dict[str, int],
    cfg: RunConfig,
    policy: PolicyRecsysConfig,
) -> tuple[float, str, float, float]:
    """Compute `(kw_total, grid_tier, grid_upgrade_cost_inr, total_cost_inr)`.

    Uses `spare_kw` first: if total station kW fits within `spare_kw`, only minimal Tier-0 service
    hookup (`cfg.costs.grid_tiers[0].fixed_inr`) applies and upgrade cost is zero upstream.
    Otherwise applies Phase 4 M2 BEE upstream station tier + SERC 11 kV line extension per km.
    """
    eq_cost = 0.0
    kw_total = 0.0
    for cname, cnt in charger_mix.items():
        n_u = int(cnt)
        if n_u <= 0:
            continue
        spec = cfg.charger_types.charger_types[cname]
        eq = cfg.costs.equipment_costs[cname]
        kw_total += float(spec.power_kw) * n_u
        eq_cost += (float(eq.unit_cost_inr) + float(eq.install_inr)) * n_u

    parcel_key = _map_parcel_type(poi_type, cfg)
    sc = cfg.costs.site_costs[parcel_key]
    site_prep_inr = (
        float(sc.civil_inr) + float(sc.land_inr) + float(sc.comm_inr)
    ) * float(region_multiplier)

    spare = max(0.0, float(spare_kw or 0.0))
    if kw_total <= spare + 1e-6:
        tier0_fixed = float(sorted(cfg.costs.grid_tiers, key=lambda t: t.tier)[0].fixed_inr)
        grid_tier = "SPARE_KW_COVERED"
        grid_upgrade_inr = tier0_fixed
    else:
        tier_label, upstream_inr = _upstream_upgrade_cost_inr(kw_total, policy)
        le = policy.cost_benchmarks.line_extension_11kv_inr_per_km
        per_km = (
            float(le.default_underground_inr_per_km)
            if region_type in {"metro", "urban"}
            else float(le.default_overhead_inr_per_km)
        )
        line_ext_km = min(
            float(policy.optimizer_v2.feeder_tap_cap_km),
            max(0.0, float(grid_dist_m or 0.0)) / 1000.0,
        )
        line_ext_inr = line_ext_km * per_km
        grid_tier = tier_label
        grid_upgrade_inr = upstream_inr + line_ext_inr

    total_cost_inr = eq_cost + site_prep_inr + grid_upgrade_inr
    return round(kw_total, 2), grid_tier, round(grid_upgrade_inr, 2), round(total_cost_inr, 2)


def _passes_min_sep(x_m: float, y_m: float, selected_xy: list[tuple[float, float]], min_sep_m: float) -> bool:
    if min_sep_m <= 0.0 or not selected_xy:
        return True
    sq_min = min_sep_m * min_sep_m
    for sx, sy in selected_xy:
        dx = x_m - sx
        dy = y_m - sy
        if dx * dx + dy * dy < sq_min:
            return False
    return True


def solve_urban_grid_set_cover(
    *,
    uncovered_gap_ids: set[str],
    candidates: list[dict[str, Any]],
    cand_to_gaps: dict[str, set[str]],
    budget_inr: float,
    min_sep_m: float,
    already_selected_xy: list[tuple[float, float]] | None = None,
) -> tuple[list[dict[str, Any]], float, set[str], set[str]]:
    """Greedy weighted set cover over uncovered `urban_grid` cells within budget & diversity spacing."""
    remaining_gaps = set(uncovered_gap_ids)
    selected: list[dict[str, Any]] = []
    sel_xy = list(already_selected_xy or [])
    spend = 0.0
    rem_budget = max(0.0, float(budget_inr))

    used_ids: set[str] = set()
    while remaining_gaps and rem_budget > 0.0:
        best_cand: dict[str, Any] | None = None
        best_gain_per_rupee = -1.0
        best_key: tuple[float, float, str] = (0.0, 0.0, "")

        for cand in candidates:
            cid = str(cand["candidate_id"])
            if cid in used_ids:
                continue
            cost = float(cand["compliance_cost_inr"])
            if cost <= 0.0 or cost > rem_budget + 1e-6:
                continue
            cover = cand_to_gaps.get(cid, set()) & remaining_gaps
            n_new = len(cover)
            if n_new == 0:
                continue
            if not _passes_min_sep(float(cand["x_m"]), float(cand["y_m"]), sel_xy, min_sep_m):
                continue
            ratio = n_new / cost
            tie = (ratio, float(cand.get("score", 0.0)), cid)
            if ratio > best_gain_per_rupee + 1e-15 or (
                abs(ratio - best_gain_per_rupee) <= 1e-15 and tie > best_key
            ):
                best_gain_per_rupee = ratio
                best_key = tie
                best_cand = cand

        if best_cand is None:
            break

        bcid = str(best_cand["candidate_id"])
        bcost = float(best_cand["compliance_cost_inr"])
        selected.append(best_cand)
        used_ids.add(bcid)
        sel_xy.append((float(best_cand["x_m"]), float(best_cand["y_m"])))
        spend += bcost
        rem_budget = max(0.0, rem_budget - bcost)
        remaining_gaps -= cand_to_gaps.get(bcid, set())

    covered = uncovered_gap_ids - remaining_gaps
    return selected, round(spend, 2), covered, remaining_gaps


def _compute_uncovered_intervals(
    start_km: float,
    end_km: float,
    max_spacing_km: float,
    chosen_chainages: list[float],
) -> list[tuple[float, float]]:
    pts = [float(start_km)] + sorted(float(c) for c in chosen_chainages) + [float(end_km)]
    rem: list[tuple[float, float]] = []
    for a, b in zip(pts[:-1], pts[1:], strict=True):
        if b - a > max_spacing_km + 1e-6:
            rem.append((round(a, 3), round(b, 3)))
    return rem


def solve_corridor_chainage_dp(
    *,
    start_km: float,
    end_km: float,
    max_spacing_km: float,
    candidates: list[CorridorCandidate],
    budget_inr: float,
    min_sep_m: float = 0.0,
    already_selected_xy: list[tuple[float, float]] | None = None,
) -> CorridorDPResult:
    """Exact 1D DP along `[start_km, end_km]` minimizing cost for gaps <= `max_spacing_km`.

    If full reachability is infeasible (dead zone > `max_spacing_km` with no eligible candidate)
    or exceeds `budget_inr`, computes maximum covered corridor km within remaining budget via
    sub-interval greedy-DP and returns exact `uncovered_km` & remaining gap intervals.
    """
    span_km = max(0.0, float(end_km) - float(start_km))
    if span_km <= max_spacing_km + 1e-6:
        return CorridorDPResult(
            selected_ids=[],
            total_cost_inr=0.0,
            covered_km=span_km,
            uncovered_km=0.0,
            remaining_gaps_km=[],
            fully_covered=True,
        )

    sel_xy = list(already_selected_xy or [])
    filtered = sorted(
        [
            c
            for c in candidates
            if start_km - 1e-6 <= c.chainage_km <= end_km + 1e-6
            and c.cost_inr <= budget_inr + 1e-6
            and _passes_min_sep(c.x_m, c.y_m, sel_xy, min_sep_m)
        ],
        key=lambda c: (c.chainage_km, c.cost_inr, c.candidate_id),
    )

    if not filtered:
        return CorridorDPResult(
            selected_ids=[],
            total_cost_inr=0.0,
            covered_km=0.0,
            uncovered_km=round(span_km, 3),
            remaining_gaps_km=[(round(start_km, 3), round(end_km, 3))],
            fully_covered=False,
        )

    # Nodes 0 = start boundary, 1..m = candidates, m+1 = end boundary
    m = len(filtered)
    pos = [float(start_km)] + [float(c.chainage_km) for c in filtered] + [float(end_km)]
    costs = [0.0] + [float(c.cost_inr) for c in filtered] + [0.0]

    inf = float("inf")
    dp = [inf] * (m + 2)
    parent = [-1] * (m + 2)
    dp[0] = 0.0

    for j in range(1, m + 2):
        best_val = inf
        best_i = -1
        for i in range(j):
            if dp[i] >= inf:
                continue
            if pos[j] - pos[i] <= max_spacing_km + 1e-6:
                cand_cost = dp[i] + costs[j]
                if cand_cost < best_val - 1e-9:
                    best_val = cand_cost
                    best_i = i
        dp[j] = best_val
        parent[j] = best_i

    if dp[m + 1] < inf and dp[m + 1] <= budget_inr + 1e-6:
        # Backtrack full exact optimal chainage cover, verifying spatial separation
        chosen_idx: list[int] = []
        cur = parent[m + 1]
        while cur > 0:
            chosen_idx.append(cur - 1)
            cur = parent[cur]
        chosen_idx.reverse()

        chosen_cands = [filtered[idx] for idx in chosen_idx]
        # Verify pairwise separation across selected candidates along same gap
        sep_ok = True
        temp_xy = list(sel_xy)
        for cc in chosen_cands:
            if not _passes_min_sep(cc.x_m, cc.y_m, temp_xy, min_sep_m):
                sep_ok = False
                break
            temp_xy.append((cc.x_m, cc.y_m))

        if sep_ok:
            rem_gaps = _compute_uncovered_intervals(
                start_km, end_km, max_spacing_km, [c.chainage_km for c in chosen_cands]
            )
            uncov_km = sum(b - a for a, b in rem_gaps)
            return CorridorDPResult(
                selected_ids=[c.candidate_id for c in chosen_cands],
                total_cost_inr=round(sum(c.cost_inr for c in chosen_cands), 2),
                covered_km=round(max(0.0, span_km - uncov_km), 3),
                uncovered_km=round(uncov_km, 3),
                remaining_gaps_km=rem_gaps,
                fully_covered=len(rem_gaps) == 0,
            )

    # Partial coverage mode (candidate-sparse dead zones or tight budget):
    # Iteratively pick highest gap-reduction-per-rupee candidate within remaining budget
    rem_budget = max(0.0, float(budget_inr))
    chosen: list[CorridorCandidate] = []
    chosen_ids: set[str] = set()
    spend = 0.0
    cur_uncov = span_km

    while rem_budget > 0.0:
        best_c: CorridorCandidate | None = None
        best_metric = -1.0
        for c in filtered:
            if c.candidate_id in chosen_ids or c.cost_inr > rem_budget + 1e-6:
                continue
            if not _passes_min_sep(c.x_m, c.y_m, sel_xy, min_sep_m):
                continue
            trial_rem = _compute_uncovered_intervals(
                start_km,
                end_km,
                max_spacing_km,
                [x.chainage_km for x in chosen] + [c.chainage_km],
            )
            new_uncov = sum(b - a for a, b in trial_rem)
            km_reduced = max(0.0, cur_uncov - new_uncov)
            # Even if two ends exceed max_spacing_km, give small credit for splitting >max_spacing interval
            if km_reduced <= 1e-6:
                continue
            metric = km_reduced / max(1.0, c.cost_inr)
            if metric > best_metric + 1e-12:
                best_metric = metric
                best_c = c
        if best_c is None:
            break
        chosen.append(best_c)
        chosen_ids.add(best_c.candidate_id)
        sel_xy.append((best_c.x_m, best_c.y_m))
        spend += best_c.cost_inr
        rem_budget = max(0.0, rem_budget - best_c.cost_inr)
        cur_uncov = sum(
            b - a
            for a, b in _compute_uncovered_intervals(
                start_km, end_km, max_spacing_km, [x.chainage_km for x in chosen]
            )
        )

    final_rem = _compute_uncovered_intervals(
        start_km, end_km, max_spacing_km, [x.chainage_km for x in chosen]
    )
    uncov_km = sum(b - a for a, b in final_rem)
    return CorridorDPResult(
        selected_ids=[x.candidate_id for x in chosen],
        total_cost_inr=round(spend, 2),
        covered_km=round(max(0.0, span_km - uncov_km), 3),
        uncovered_km=round(uncov_km, 3),
        remaining_gaps_km=final_rem,
        fully_covered=len(final_rem) == 0,
    )


def _types_dataframe_v2(cfg: RunConfig, allowed_types: list[str]) -> pd.DataFrame:
    rows = []
    for cname in allowed_types:
        spec = cfg.charger_types.charger_types[cname]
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


def _assign_segment_aligned_mix(
    *,
    base_mix: dict[str, int],
    region_type: str,
    poi_type: str,
    w_2w3w: float,
    w_4w: float,
    w_hd: float,
    cand_row: dict[str, Any],
    remaining_budget_for_site: float,
    cfg: RunConfig,
    policy: PolicyRecsysConfig,
) -> tuple[dict[str, int], float, str, float, float]:
    """Align Stage B charger mix with local segment mix (`2W/3W`, `4W`, `HD`) and budget/grid."""
    mix = {k: int(v) for k, v in base_mix.items() if int(v) > 0}
    if not mix:
        mix = {"AC_7_4": 1}

    opt_cfg = policy.optimizer_v2
    bus_trig = float(opt_cfg.stage_b.bus_share_hdv_trigger)

    def _price(mx: dict[str, int]) -> tuple[float, str, float, float]:
        return estimate_station_financials(
            poi_type=str(cand_row["poi_type"]),
            region_type=region_type,
            grid_dist_m=float(cand_row["grid_dist_m"]),
            spare_kw=float(cand_row["spare_kw"]),
            region_multiplier=float(cand_row.get("region_multiplier", 1.0)),
            charger_mix=mx,
            cfg=cfg,
            policy=policy,
        )

    # Rule 1: Highway 4W sites prefer DC_60 (M1 >=50 kW CCS-II) if affordable
    if region_type == "highway" and "DC_60" not in mix:
        cand_mix = {"DC_60": 1}
        if (w_hd >= bus_trig or poi_type == "bus_depot") and float(cand_row["spare_kw"]) >= opt_cfg.stage_b.high_kw_threshold_hdv:
            cand_mix["HD_DC_240"] = 1
        _, _, _, tot_c = _price(cand_mix)
        if tot_c <= remaining_budget_for_site + 1e-6:
            mix = cand_mix

    # Rule 2: Heavy-duty / transit hubs with significant bus/truck share get HD_DC_240 if affordable
    elif (w_hd >= bus_trig or poi_type == "bus_depot") and "HD_DC_240" not in mix:
        cand_mix = dict(mix)
        cand_mix["HD_DC_240"] = 1
        _, _, _, tot_c = _price(cand_mix)
        if tot_c <= remaining_budget_for_site + 1e-6:
            mix = cand_mix

    # Rule 3: 4W-heavy urban/metro sites without DC get DC_30/DC_60 if affordable; 2W/3W-heavy keep AC_7_4 + DC_30
    elif region_type in {"metro", "urban"} and w_4w >= 0.45 and "DC_30" not in mix and "DC_60" not in mix:
        cand_mix = dict(mix)
        cand_mix["DC_30"] = 1
        _, _, _, tot_c = _price(cand_mix)
        if tot_c <= remaining_budget_for_site + 1e-6:
            mix = cand_mix

    # Ensure site fits within remaining budget; trim expensive units if BEE/SERC grid cost exceeds budget
    kw_tot, g_tier, g_upg, tot_c = _price(mix)
    while tot_c > remaining_budget_for_site + 1e-6 and sum(mix.values()) > 1:
        # Remove highest-power / costliest unit first while preserving >=1 unit
        for drop_k in ("HD_DC_240", "DC_60", "DC_30", "AC_7_4"):
            if mix.get(drop_k, 0) > 0 and sum(mix.values()) > 1:
                mix[drop_k] -= 1
                if mix[drop_k] == 0:
                    del mix[drop_k]
                break
        kw_tot, g_tier, g_upg, tot_c = _price(mix)

    return mix, kw_tot, g_tier, g_upg, tot_c


def _h3_macro_zone(h3_val: Any, lat: float, lon: float) -> str:
    """Return H3 res-7 (~5.16 km^2) macro-zone ID or rounded spatial grid key."""
    s = str(h3_val or "").strip()
    if s:
        try:
            return str(h3.cell_to_parent(s, 7))
        except Exception:
            pass
    return f"G_{round(float(lat), 2)}_{round(float(lon), 2)}"


def _compute_district_target_sep_m(
    cells_df: pd.DataFrame | None,
    cands_df: pd.DataFrame | None,
    d_budget_inr: float,
    avg_site_cost_inr: float,
    *,
    base_min_sep_m: float,
    max_adaptive_sep_m: float,
    fill_ratio: float,
) -> float:
    """Scale intra-district separation geometrically so sites cover the whole district polygon."""
    pts_df = cands_df if (cands_df is not None and not cands_df.empty and "x_m" in cands_df.columns) else None
    if pts_df is None or len(pts_df) < 3:
        return float(base_min_sep_m)
    xs = pts_df["x_m"].to_numpy(dtype=float)
    ys = pts_df["y_m"].to_numpy(dtype=float)
    w_m = max(1000.0, float(np.percentile(xs, 98) - np.percentile(xs, 2)))
    h_m = max(1000.0, float(np.percentile(ys, 98) - np.percentile(ys, 2)))
    eff_area_m2 = max(1.0, w_m * h_m * 0.72)
    est_sites = max(2.0, float(d_budget_inr) / max(1.0, float(avg_site_cost_inr)))
    geom_sep = float(fill_ratio) * math.sqrt(eff_area_m2 / est_sites)
    return float(min(float(max_adaptive_sep_m), max(float(base_min_sep_m), geom_sep)))


def _select_spatially_stratified_cells(
    cells_df: pd.DataFrame,
    *,
    max_cells: int,
) -> pd.DataFrame:
    """Sample demand hexes evenly across all `h3_r7` macro-zones while conserving total kWh/day."""
    c_work = cells_df.copy().reset_index(drop=True)
    if len(c_work) <= max_cells or c_work.empty:
        return c_work

    tot_lev = float(c_work["d_LEV"].sum())
    tot_lmv = float(c_work["d_LMV"].sum())
    tot_hd = float(c_work["d_HD"].sum())
    tot_pop = float(c_work["pop"].sum())
    c_work["tot_d"] = c_work["d_LEV"] + c_work["d_LMV"] + c_work["d_HD"]

    if "h3_r7" not in c_work.columns:
        c_work["h3_r7"] = [
            _h3_macro_zone(r.cell_id, float(r.lat), float(r.lon))
            for r in c_work.itertuples(index=False)
        ]

    # Sort each macro-zone internally by demand DESC, then round-robin pick across all zones
    zone_queues: list[list[int]] = []
    zone_totals = c_work.groupby("h3_r7", sort=False)["tot_d"].sum().sort_values(ascending=False)
    grouped = c_work.sort_values(["tot_d", "cell_id"], ascending=[False, True]).groupby("h3_r7", sort=False)
    for zkey in zone_totals.index.tolist():
        zone_queues.append(grouped.groups[zkey].tolist())

    picked: list[int] = []
    depth = 0
    while len(picked) < max_cells:
        added_round = False
        for q in zone_queues:
            if depth < len(q):
                picked.append(int(q[depth]))
                added_round = True
                if len(picked) >= max_cells:
                    break
        if not added_round:
            break
        depth += 1

    sampled = c_work.iloc[picked].reset_index(drop=True)
    for col, tgt in (("d_LEV", tot_lev), ("d_LMV", tot_lmv), ("d_HD", tot_hd), ("pop", tot_pop)):
        cur = float(sampled[col].sum())
        if cur > 1e-9:
            sampled[col] = sampled[col] * (tgt / cur)
    return sampled


def _select_spatially_diverse_candidates(
    cands_df: pd.DataFrame,
    *,
    max_cands: int,
    min_sep_m: float,
    max_per_h3: int,
) -> pd.DataFrame:
    """Select top-scored candidates evenly across ALL `h3_r7` macro-zones before clustering."""
    if len(cands_df) <= max_cands:
        return cands_df.reset_index(drop=True)
    ordered = cands_df.sort_values(["score", "site_id"], ascending=[False, True]).reset_index(drop=True)
    picked_idx: list[int] = []
    picked_set: set[int] = set()
    picked_xy: list[tuple[float, float]] = []
    h3_counts: dict[str, int] = {}

    has_xy = "x_m" in ordered.columns and "y_m" in ordered.columns
    has_h3 = "h3_r8" in ordered.columns
    if "h3_r7" not in ordered.columns:
        ordered["h3_r7"] = [
            _h3_macro_zone(getattr(r, "h3_r8", ""), float(r.lat), float(r.lon))
            for r in ordered.itertuples(index=False)
        ]

    # Compute macro-zone queues sorted by best score per zone
    zone_order = ordered.groupby("h3_r7", sort=False)["score"].max().sort_values(ascending=False).index.tolist()
    zone_groups = ordered.groupby("h3_r7", sort=False).groups

    # Pass 1: Round-robin across ALL macro-zones so interior/eastern towns always appear in candidate pool
    depth = 0
    cand_sep = max(min_sep_m * 0.65, 600.0)
    while len(picked_idx) < max_cands:
        added_round = False
        for zkey in zone_order:
            q = zone_groups[zkey]
            if depth >= len(q):
                continue
            idx = int(q[depth])
            added_round = True
            if idx in picked_set:
                continue
            row = ordered.iloc[idx]
            h3_val = str(row["h3_r8"] or "") if has_h3 else ""
            if h3_val and h3_counts.get(h3_val, 0) >= max_per_h3:
                continue
            if has_xy:
                xm, ym = float(row["x_m"]), float(row["y_m"])
                if not _passes_min_sep(xm, ym, picked_xy, cand_sep):
                    continue
                picked_xy.append((xm, ym))
            if h3_val:
                h3_counts[h3_val] = h3_counts.get(h3_val, 0) + 1
            picked_idx.append(idx)
            picked_set.add(idx)
            if len(picked_idx) >= max_cands:
                break
        if not added_round:
            break
        depth += 1

    # Pass 2: Fill any remaining slots with relaxed spacing
    if len(picked_idx) < max_cands:
        half_sep = min_sep_m * 0.35
        for idx, row in ordered.iterrows():
            ii = int(idx)
            if ii in picked_set:
                continue
            if has_xy:
                xm, ym = float(row["x_m"]), float(row["y_m"])
                if not _passes_min_sep(xm, ym, picked_xy, half_sep):
                    continue
                picked_xy.append((xm, ym))
            picked_idx.append(ii)
            picked_set.add(ii)
            if len(picked_idx) >= max_cands:
                break

    return ordered.iloc[picked_idx].reset_index(drop=True)


def _rebalance_district_budgets(
    raw_allocs: dict[str, float],
    total_budget: float,
    deficit_weights: dict[str, float],
    *,
    min_share: float,
    max_share: float,
) -> dict[str, float]:
    """Clamp over-concentrated districts and ensure every active-deficit district receives a fair share (for ALL states)."""
    if total_budget <= 0.0 or not deficit_weights:
        return dict(raw_allocs)
    active = [d for d, w in deficit_weights.items() if w > 0.0]
    if not active:
        return dict(raw_allocs)
    if len(active) == 1:
        return {active[0]: float(total_budget)}

    n_act = len(active)
    if n_act < 5:
        cap_per = min(0.62, max(float(max_share), 1.25 / n_act)) * total_budget
        floor_per = min(0.45 / n_act, float(min_share) * (12.0 / n_act)) * total_budget
    else:
        cap_per = max(total_budget / n_act, float(max_share) * total_budget)
        floor_per = min((total_budget / n_act) * 0.65, float(min_share) * total_budget)
    w_sum = max(1e-9, sum(deficit_weights[d] for d in active))

    # Blend split_state curve allocations with unmet-demand/gap share so neither metros nor small districts starve
    cur_tot = max(1e-9, sum(float(raw_allocs.get(d, 0.0)) for d in active))
    curve_w = 0.45 if n_act < 5 else 0.60
    alloc = {}
    for d in active:
        v_curve = float(raw_allocs.get(d, 0.0)) * (total_budget / cur_tot) if cur_tot > 1.0 else (total_budget * deficit_weights[d] / w_sum)
        v_gap = total_budget * (deficit_weights[d] / w_sum)
        alloc[d] = curve_w * v_curve + (1.0 - curve_w) * v_gap

    # Iterative water-filling projection onto [floor_per, cap_per] with exact sum == total_budget
    for _ in range(12):
        fixed: dict[str, float] = {}
        free: list[str] = []
        rem = total_budget
        for d in active:
            if alloc[d] >= cap_per - 1e-6:
                fixed[d] = cap_per
                rem -= cap_per
            elif alloc[d] <= floor_per + 1e-6:
                fixed[d] = floor_per
                rem -= floor_per
            else:
                free.append(d)
        if not free:
            break
        free_w = max(1e-9, sum(alloc[d] for d in free))
        scale = max(0.0, rem) / free_w
        changed = False
        for d in active:
            if d in fixed:
                alloc[d] = fixed[d]
            else:
                nv = alloc[d] * scale
                if nv > cap_per or nv < floor_per:
                    changed = True
                alloc[d] = nv
        if not changed:
            break

    s_tot = sum(alloc.values())
    if s_tot > 0.0:
        corr = total_budget / s_tot
        alloc = {d: v * corr for d, v in alloc.items()}
    return alloc


def _build_district_placement_instance(
    *,
    district_id: str,
    cells_df: pd.DataFrame,
    cands_df: pd.DataFrame,
    existing_df: pd.DataFrame,
    types_df: pd.DataFrame,
    budget_inr: float,
    cfg: RunConfig,
    policy: PolicyRecsysConfig,
    region_type_mode: str,
    seed: int,
) -> PlacementInstance:
    """Build compact `PlacementInstance` for a single district using real `core.demand_hex` & eligible sites."""
    max_cells = int(policy.optimizer_v2.stage_b.max_cells_per_district)
    max_cands = int(policy.optimizer_v2.stage_b.max_candidates_per_district)

    # Sample demand hexes spatially across all macro-zones while strictly conserving total kWh/day per group
    c_work = _select_spatially_stratified_cells(cells_df, max_cells=max_cells)

    cand_work = _select_spatially_diverse_candidates(
        cands_df,
        max_cands=max_cands,
        min_sep_m=float(policy.optimizer_v2.min_district_separation_m),
        max_per_h3=int(policy.optimizer_v2.max_sites_per_h3_r8),
    )

    tau_band = "urban" if region_type_mode in {"metro", "urban"} else "rural"
    tau0 = float(cfg.params.spatial.decay_thresholds[tau_band].tau0_min)
    tau1 = float(cfg.params.spatial.decay_thresholds[tau_band].tau1_min)
    speed_kph = float(
        cfg.params.spatial.road_speeds_kph.get("primary", 40.0)
        * cfg.params.spatial.congestion_multiplier
    )

    cell_lats = c_work["lat"].to_numpy(dtype=float)
    cell_lons = c_work["lon"].to_numpy(dtype=float)
    ex_lats = existing_df["lat"].to_numpy(dtype=float) if not existing_df.empty else np.zeros(0, dtype=float)
    ex_lons = existing_df["lon"].to_numpy(dtype=float) if not existing_df.empty else np.zeros(0, dtype=float)
    cand_lats = cand_work["lat"].to_numpy(dtype=float) if not cand_work.empty else np.zeros(0, dtype=float)
    cand_lons = cand_work["lon"].to_numpy(dtype=float) if not cand_work.empty else np.zeros(0, dtype=float)

    fac_lats = np.concatenate([ex_lats, cand_lats])
    fac_lons = np.concatenate([ex_lons, cand_lons])

    if len(cell_lats) == 0 or len(fac_lats) == 0:
        tau_sparse = sparse.csr_matrix((len(cell_lats), len(fac_lats)), dtype=float)
    else:
        lat1 = (cell_lats[:, None]) * (np.pi / 180.0)
        lon1 = (cell_lons[:, None]) * (np.pi / 180.0)
        lat2 = (fac_lats[None, :]) * (np.pi / 180.0)
        lon2 = (fac_lons[None, :]) * (np.pi / 180.0)
        dlat = lat2 - lat1
        dlon = lon2 - lon1
        a_hav = np.sin(dlat * 0.5) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(dlon * 0.5) ** 2
        dist_km = 2.0 * 6371.0 * np.arcsin(np.minimum(1.0, np.sqrt(a_hav)))
        circuity = float(policy.e2sfca.circuity_factor)
        minutes = (dist_km * circuity / max(1.0, speed_kph)) * 60.0
        # Store reachable times inside tau1 (self/nearby floor = 0.5 min)
        minutes = np.where(minutes <= tau1 + 2.0, np.maximum(0.5, minutes), 0.0)
        tau_sparse = sparse.csr_matrix(minutes)

    decay_fn = make_decay_fn(
        family=cfg.params.spatial.decay_family,
        tau0_min=tau0,
        tau1_min=tau1,
    )
    return PlacementInstance(
        cells=c_work[["cell_id", "lat", "lon", "pop", "d_LEV", "d_LMV", "d_HD", "region_group"]],
        existing=existing_df,
        candidates=cand_work,
        types=types_df,
        tau=tau_sparse,
        decay=decay_fn,
        budget=float(budget_inr),
        params=PlacementParams(
            eps_cov=float(cfg.policy.eps_cov),
            eps_eq=float(cfg.policy.eps_eq),
            tau0_min=tau0,
            tau1_min=tau1,
            cost_multiplier=1.0,
            seed=seed,
            region_id=district_id,
        ),
        cfg=cfg,
    )


def compare_greedy_vs_milp(
    inst: PlacementInstance,
    *,
    district_id: str,
    district_name: str,
    max_candidates: int = 14,
    max_cells: int = 30,
    time_limit_s: float = 15.0,
    seed: int = 42,
) -> PilotMilpGapReport:
    """Solve the same pilot district instance with `LazyGreedyPlacer` & `MILPPlacer` (HiGHS) and compare."""
    if len(inst.candidates) > max_candidates or len(inst.cells) > max_cells:
        c_sub = inst.candidates.iloc[:max_candidates].reset_index(drop=True)
        h_sub = inst.cells.iloc[:max_cells].reset_index(drop=True)
        n_ex = len(inst.existing)
        col_idx = list(range(n_ex)) + [n_ex + i for i in range(len(c_sub))]
        tau_sub = inst.tau[: len(h_sub), :][:, col_idx]
        pilot_inst = PlacementInstance(
            cells=h_sub,
            existing=inst.existing,
            candidates=c_sub,
            types=inst.types,
            tau=tau_sub,
            decay=inst.decay,
            budget=inst.budget,
            params=inst.params,
            cfg=inst.cfg,
        )
    else:
        pilot_inst = inst

    greedy_res = LazyGreedyPlacer().solve(pilot_inst, time_limit_s=time_limit_s, seed=seed)
    milp_res = MILPPlacer(enforce_cov_floor=False, lexicographic_min_cost=True).solve(
        pilot_inst, time_limit_s=time_limit_s, seed=seed
    )
    g_o1 = float(greedy_res.objective.get("O1_sigma", 0.0))
    m_o1 = float(milp_res.objective.get("O1_sigma", 0.0))
    gap_pct = max(0.0, ((m_o1 - g_o1) / max(1e-9, m_o1)) * 100.0) if m_o1 > 1e-9 else 0.0

    return PilotMilpGapReport(
        district_id=district_id,
        district_name=district_name,
        candidate_count=len(pilot_inst.candidates),
        cell_count=len(pilot_inst.cells),
        budget_inr=round(float(pilot_inst.budget), 2),
        greedy_o1_sigma=round(g_o1, 4),
        milp_o1_sigma=round(m_o1, 4),
        milp_status=str(milp_res.status),
        optimality_gap_pct=round(gap_pct, 4),
        greedy_spend_inr=round(float(greedy_res.spend), 2),
        milp_spend_inr=round(float(milp_res.spend), 2),
    )


def _confidence_tier(
    *,
    score: float,
    grid_reachable: bool,
    needs_manual_check: bool,
    nearest_existing_m: float,
    policy: PolicyRecsysConfig,
) -> Literal["A", "B", "C"]:
    conf = policy.optimizer_v2.confidence
    min_gap = float(policy.spacing_rules.min_gap_to_existing_m)
    if (
        grid_reachable
        and not needs_manual_check
        and nearest_existing_m >= min_gap
        and score >= float(conf.tier_a_min_score)
    ):
        return "A"
    if not needs_manual_check and score >= float(conf.tier_b_min_score):
        return "B"
    return "C"


def _compute_run_id(
    state_id: str,
    budget_inr: float,
    horizon_year: int,
    scenario: str,
    seed: int,
    supply_fp: str = "",
) -> str:
    payload = (
        f"{state_id}|{round(float(budget_inr), 2)}|{int(horizon_year)}|{scenario}|{int(seed)}|{supply_fp}"
    )
    return "RUN_V2_" + hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16].upper()


def _resolve_state_id_and_name(conn: Any, state_key: str) -> tuple[str, str]:
    raw = str(state_key).strip()
    iso_cand = f"IN-{raw.upper()}" if len(raw) == 2 else raw
    row = conn.execute(
        text(
            """
            SELECT state_id, name
            FROM core.states
            WHERE state_id = :sk
               OR lower(name) = lower(:sk)
               OR lower(code) = lower(:sk)
               OR lower(code) = lower(:iso)
            LIMIT 1;
            """
        ),
        {"sk": raw, "iso": iso_cand},
    ).fetchone()
    if row is None:
        raise ValueError(f"State not found in core.states: {state_key!r}")
    return str(row[0]), str(row[1])


def _load_state_inputs(
    engine: Engine,
    *,
    state_id: str,
    horizon_year: int,
    scenario_key: str,
    min_gap_m: float = 300.0,
) -> tuple[
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
    pd.DataFrame,
    str,
]:
    """Load districts, demand_hex, cached supply (excluding <=min_gap_m dynamically), eligible site_scores, policy_gaps."""
    ex_df, ex_xy, supply_fp = get_cached_state_supply(state_id, engine=engine)

    with engine.connect() as conn:
        dist_rows = conn.execute(
            text(
                """
                SELECT district_id, name AS district_name,
                       ST_Y(ST_Centroid(geom)) AS center_lat,
                       ST_X(ST_Centroid(geom)) AS center_lon
                FROM core.districts
                WHERE state_id = :sid
                ORDER BY name;
                """
            ),
            {"sid": state_id},
        ).mappings().fetchall()

        dem_col = (
            "uncertainty_low"
            if scenario_key == "conservative"
            else ("uncertainty_high" if scenario_key == "optimistic" else "demand_kwh_day")
        )
        hex_rows = conn.execute(
            text(
                f"""
                SELECT h3_r8, district_id, district,
                       ST_Y(geom) AS lat, ST_X(geom) AS lon,
                       ev_demand_2w, ev_demand_3w, ev_demand_4w, ev_demand_bus_truck,
                       demand_kwh_day AS base_kwh_day,
                       {dem_col} AS selected_kwh_day
                FROM core.demand_hex
                WHERE state_id = :sid AND horizon_year = :yr;
                """
            ),
            {"sid": state_id, "yr": int(horizon_year)},
        ).mappings().fetchall()

        cand_rows = conn.execute(
            text(
                """
                SELECT c.candidate_id, c.lat, c.lon, c.poi_type, c.poi_name,
                       c.state_id, c.state, c.district_id,
                       COALESCE(d.name, c.district) AS district,
                       c.h3_r8,
                       c.corridor_ref, c.road_side, c.chainage_km,
                       COALESCE(c.grid_dist_m, 5000.0) AS grid_dist_m,
                       COALESCE(c.spare_kw, 0.0) AS spare_kw,
                       COALESCE(c.nearest_toll_km, 99.0) AS nearest_toll_km,
                       COALESCE(c.traffic_proxy, 0.0) AS traffic_proxy,
                       COALESCE(c.pop_density, 0.0) AS pop_density,
                       COALESCE(c.nightlights, 0.0) AS nightlights,
                       c.grid_reachable,
                       c.needs_manual_check,
                       COALESCE(c.dist_to_existing_station_m, 99999.0) AS dist_to_existing_station_m,
                       ss.region_type, ss.score, ss.components, ss.reason_codes,
                       ss.grid_tier, ss.grid_upgrade_cost_inr
                FROM core.candidate_sites_v2 c
                JOIN core.districts d ON d.district_id = c.district_id AND d.state_id = :sid
                JOIN core.site_scores ss ON ss.candidate_id = c.candidate_id
                WHERE c.state_id = :sid
                  AND ss.horizon_year = :yr
                  AND ss.exclusion_reason IS NULL
                ORDER BY ss.score DESC, c.candidate_id;
                """
            ),
            {"sid": state_id, "yr": int(horizon_year)},
        ).mappings().fetchall()

        gap_rows = conn.execute(
            text(
                """
                SELECT gap_id, type, corridor_ref, road_side, length_or_area, severity,
                       ST_AsText(geom) AS wkt, details
                FROM core.policy_gaps
                WHERE state_id = :sid;
                """
            ),
            {"sid": state_id},
        ).mappings().fetchall()

    cand_df = pd.DataFrame([dict(r) for r in cand_rows])
    if not cand_df.empty and len(ex_xy) > 0:
        cx, cy = WGS84_TO_LCC.transform(
            cand_df["lon"].to_numpy(dtype=float), cand_df["lat"].to_numpy(dtype=float)
        )
        d_live, _ = cKDTree(ex_xy).query(np.column_stack([cx, cy]), k=1)
        cand_df["dist_to_existing_station_m"] = np.minimum(
            cand_df["dist_to_existing_station_m"].to_numpy(dtype=float),
            d_live,
        )
        cand_df = cand_df[cand_df["dist_to_existing_station_m"] >= float(min_gap_m) - 1e-6].reset_index(
            drop=True
        )

    return (
        pd.DataFrame([dict(r) for r in dist_rows]),
        pd.DataFrame([dict(r) for r in hex_rows]),
        ex_df,
        cand_df,
        pd.DataFrame([dict(r) for r in gap_rows]),
        supply_fp,
    )


def _persist_recommendations(
    engine: Engine,
    result: OptimizerV2Result,
    cand_district_map: dict[str, str],
) -> None:
    """Persist run summary and validated `RecommendedSite` rows idempotently by `run_id`."""
    with engine.begin() as conn:
        conn.execute(
            text("DELETE FROM core.recommendation_runs WHERE run_id = :rid;"),
            {"rid": result.run_id},
        )
        pilot_d = result.pilot_milp_gap
        conn.execute(
            text(
                """
                INSERT INTO core.recommendation_runs (
                    run_id, state_id, state, horizon_year, scenario, budget_inr, seed,
                    total_spend_inr, stage_a_sites, stage_b_sites,
                    uncovered_urban_gaps, uncovered_highway_km, uncovered_hdv_km,
                    pilot_district_id, pilot_greedy_o1, pilot_milp_o1, pilot_optimality_gap_pct,
                    runtime_seconds, summary
                ) VALUES (
                    :run_id, :state_id, :state, :yr, :scen, :bud, :seed,
                    :spend, :sa, :sb,
                    :u_urb, :u_hw, :u_hdv,
                    :p_did, :p_go1, :p_mo1, :p_gap,
                    :rt, CAST(:summary AS jsonb)
                );
                """
            ),
            {
                "run_id": result.run_id,
                "state_id": result.state_id,
                "state": result.state_name,
                "yr": int(result.horizon_year),
                "scen": result.scenario,
                "bud": float(result.budget_inr),
                "seed": int(result.seed),
                "spend": float(result.total_spend_inr),
                "sa": int(result.stage_a_sites),
                "sb": int(result.stage_b_sites),
                "u_urb": int(result.uncovered_urban_gaps),
                "u_hw": float(result.uncovered_highway_km),
                "u_hdv": float(result.uncovered_hdv_km),
                "p_did": pilot_d.district_id if pilot_d else None,
                "p_go1": pilot_d.greedy_o1_sigma if pilot_d else None,
                "p_mo1": pilot_d.milp_o1_sigma if pilot_d else None,
                "p_gap": pilot_d.optimality_gap_pct if pilot_d else None,
                "rt": float(result.runtime_seconds),
                "summary": json.dumps(
                    {
                        "recommended_districts": result.recommended_districts[:20],
                        "curve_points": result.curve_points,
                    }
                ),
            },
        )

        if not result.sites:
            return

        insert_rows = []
        for idx, s in enumerate(result.sites):
            stage = "compliance" if idx < result.stage_a_sites else "efficiency"
            insert_rows.append(
                {
                    "run_id": result.run_id,
                    "state_id": result.state_id,
                    "state": s.state,
                    "district_id": cand_district_map.get(s.site_id),
                    "district": s.district,
                    "horizon_year": int(s.horizon_year),
                    "scenario": result.scenario,
                    "stage": stage,
                    "site_id": s.site_id,
                    "lat": float(s.lat),
                    "lon": float(s.lon),
                    "poi_name": s.poi_name,
                    "poi_type": s.poi_type,
                    "rank": int(s.rank),
                    "score": float(s.score),
                    "score_components": json.dumps(s.score_components),
                    "reason_codes": json.dumps(s.reason_codes),
                    "charger_mix": json.dumps(s.charger_mix),
                    "kw_total": float(s.kw_total),
                    "grid_tier": s.grid_tier,
                    "grid_upgrade_cost_inr": float(s.grid_upgrade_cost_inr),
                    "total_cost_inr": float(s.total_cost_inr),
                    "demand_served": float(s.demand_served),
                    "policy_gap_closed": float(s.policy_gap_closed),
                    "nearest_existing_m": float(s.nearest_existing_m),
                    "confidence": s.confidence,
                    "needs_manual_check": bool(s.needs_manual_check),
                }
            )

        conn.execute(
            text(
                """
                INSERT INTO core.recommendations (
                    run_id, state_id, state, district_id, district, horizon_year, scenario, stage,
                    site_id, lat, lon, geom, poi_name, poi_type, rank, score,
                    score_components, reason_codes, charger_mix, kw_total, grid_tier,
                    grid_upgrade_cost_inr, total_cost_inr, demand_served, policy_gap_closed,
                    nearest_existing_m, confidence, needs_manual_check
                ) VALUES (
                    :run_id, :state_id, :state, :district_id, :district, :horizon_year, :scenario, :stage,
                    :site_id, :lat, :lon, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326),
                    :poi_name, :poi_type, :rank, :score,
                    CAST(:score_components AS jsonb), CAST(:reason_codes AS jsonb),
                    CAST(:charger_mix AS jsonb), :kw_total, :grid_tier,
                    :grid_upgrade_cost_inr, :total_cost_inr, :demand_served, :policy_gap_closed,
                    :nearest_existing_m, :confidence, :needs_manual_check
                );
                """
            ),
            insert_rows,
        )


def run_state_placement_v2(
    state_id_or_name: str,
    budget_inr: float,
    *,
    horizon_year: int = 2030,
    scenario: str = "base",
    seed: int = 42,
    run_id: str | None = None,
    persist: bool = True,
    engine: Engine | None = None,
) -> OptimizerV2Result:
    """Run Compliance-First + Efficiency Optimizer v2 for a state and optionally persist to DB."""
    t0 = time.perf_counter()
    eng = engine or get_engine()
    cfg = load_config()
    policy = load_recsys_policy()
    scen = _scenario_key(scenario)
    safe_budget = max(0.0, float(budget_inr))

    with eng.connect() as conn:
        state_id, state_name = _resolve_state_id_and_name(conn, state_id_or_name)

    dist_df, hex_df, ex_df, cand_df, gap_df, supply_fp = _load_state_inputs(
        eng,
        state_id=state_id,
        horizon_year=horizon_year,
        scenario_key=scen,
        min_gap_m=float(policy.spacing_rules.min_gap_to_existing_m),
    )
    rid = run_id or _compute_run_id(state_id, safe_budget, horizon_year, scen, seed, supply_fp)

    if cand_df.empty or dist_df.empty or safe_budget <= 0.0:
        res = OptimizerV2Result(
            run_id=rid,
            state_id=state_id,
            state_name=state_name,
            horizon_year=int(horizon_year),
            scenario=scen,
            budget_inr=round(safe_budget, 2),
            seed=int(seed),
            total_spend_inr=0.0,
            stage_a_sites=0,
            stage_b_sites=0,
            uncovered_urban_gaps=int((gap_df["type"] == "urban_grid").sum()) if not gap_df.empty else 0,
            uncovered_highway_km=round(
                float(gap_df.loc[gap_df["type"] == "highway_spacing", "length_or_area"].sum()), 3
            )
            if not gap_df.empty
            else 0.0,
            uncovered_hdv_km=round(
                float(gap_df.loc[gap_df["type"] == "hdv_spacing", "length_or_area"].sum()), 3
            )
            if not gap_df.empty
            else 0.0,
            pilot_milp_gap=None,
            recommended_districts=[],
            sites=[],
            curve_points=[],
            runtime_seconds=round(time.perf_counter() - t0, 3),
            persisted=False,
        )
        if persist:
            _persist_recommendations(eng, res, {})
            res = replace(res, persisted=True)
        return res

    # Project candidate coordinates once to EPSG:7755 metres
    cx, cy = WGS84_TO_LCC.transform(
        cand_df["lon"].to_numpy(dtype=float),
        cand_df["lat"].to_numpy(dtype=float),
    )
    cand_df = cand_df.copy()
    cand_df["x_m"] = cx
    cand_df["y_m"] = cy
    cand_df["parcel_type"] = [
        _map_parcel_type(str(pt), cfg) for pt in cand_df["poi_type"].tolist()
    ]
    cand_df["site_id"] = cand_df["candidate_id"].astype(str)
    cand_df["site_name"] = cand_df["poi_name"].fillna(cand_df["poi_type"]).astype(str)
    cand_df["bays_max"] = 10
    cand_df["region_multiplier"] = np.where(
        cand_df["region_type"].isin(["metro", "urban"]), 1.05, 0.95
    )
    cand_df["h3_r7"] = [
        _h3_macro_zone(r.h3_r8, float(r.lat), float(r.lon))
        for r in cand_df.itertuples(index=False)
    ]

    # Pre-normalize demand_hex into LEV / LMV / HD kWh/day
    if not hex_df.empty:
        hex_df = hex_df.copy()
        base_k = np.maximum(1e-9, hex_df["base_kwh_day"].astype(float).to_numpy())
        sel_k = np.maximum(0.0, hex_df["selected_kwh_day"].astype(float).to_numpy())
        scale = np.where(hex_df["base_kwh_day"].astype(float).to_numpy() > 0.0, sel_k / base_k, 1.0)
        d2 = hex_df["ev_demand_2w"].astype(float).to_numpy() * scale
        d3 = hex_df["ev_demand_3w"].astype(float).to_numpy() * scale
        d4 = hex_df["ev_demand_4w"].astype(float).to_numpy() * scale
        dh = hex_df["ev_demand_bus_truck"].astype(float).to_numpy() * scale
        # Split kWh/day proportionally to segment weighted vehicle share inside each hex
        w_tot = np.maximum(1e-9, d2 + d3 + d4 * 2.5 + dh * 8.0)
        hex_df["d_LEV"] = sel_k * ((d2 + d3) / w_tot)
        hex_df["d_LMV"] = sel_k * ((d4 * 2.5) / w_tot)
        hex_df["d_HD"] = sel_k * ((dh * 8.0) / w_tot)
        hex_df["pop"] = np.maximum(100.0, (d2 + d3 + d4 + dh) * 5.0)
        hex_df["cell_id"] = hex_df["h3_r8"].astype(str)
        hex_df["h3_r7"] = [
            _h3_macro_zone(r.h3_r8, float(r.lat), float(r.lon))
            for r in hex_df.itertuples(index=False)
        ]
        hex_df["region_group"] = "urban"

    # Price baseline compliance configurations for all eligible candidates once (fast dict lookup)
    opt_cfg = policy.optimizer_v2
    types_df = _types_dataframe_v2(cfg, opt_cfg.stage_b.charger_mix_types)
    min_sep_m = float(opt_cfg.min_district_separation_m)

    # Compute district allocation curves & call real evplan.alloc_city.split_state
    city_curves: dict[str, BenefitCurve] = {}
    city_instances: dict[str, PlacementInstance] = {}
    city_cands_by_id: dict[str, pd.DataFrame] = {}
    city_hex_shares: dict[str, tuple[float, float, float]] = {}
    district_names: dict[str, str] = {
        str(r.district_id): str(r.district_name) for r in dist_df.itertuples(index=False)
    }

    cand_by_dist = {str(k): v.copy() for k, v in cand_df.groupby("district_id", sort=False)}
    hex_by_dist = (
        {str(k): v.copy() for k, v in hex_df.groupby("district_id", sort=False)}
        if not hex_df.empty
        else {}
    )
    ex_by_dist = (
        {
            str(k): v.rename(columns={"s_lev": "S_LEV", "s_lmv": "S_LMV", "s_hd": "S_HD"})
            .reset_index(drop=True)
            for k, v in ex_df.groupby("district_id", sort=False)
        }
        if not ex_df.empty
        else {}
    )

    # Build lightweight reference curves on districts with both demand and eligible candidates
    ordered_dids = sorted(cand_by_dist.keys())
    for did in ordered_dids:
        d_cands = cand_by_dist[did]
        d_cells = hex_by_dist.get(did)
        if d_cells is None or d_cells.empty:
            continue
        d_ex = ex_by_dist.get(
            did, pd.DataFrame(columns=["station_id", "lat", "lon", "S_LEV", "S_LMV", "S_HD"])
        )
        reg_mode = str(d_cands["region_type"].mode().iloc[0]) if not d_cands.empty else "rural"
        inst_full = _build_district_placement_instance(
            district_id=did,
            cells_df=d_cells,
            cands_df=d_cands,
            existing_df=d_ex,
            types_df=types_df,
            budget_inr=safe_budget,
            cfg=cfg,
            policy=policy,
            region_type_mode=reg_mode,
            seed=seed,
        )
        full_res = LazyGreedyPlacer().solve(inst_full, time_limit_s=2.0, seed=seed)
        city_curves[did] = benefit_curve(full_res.trace, region_id=did)
        city_instances[did] = inst_full
        city_cands_by_id[did] = d_cands
        d_sum = float((d_cells["d_LEV"] + d_cells["d_LMV"] + d_cells["d_HD"]).sum())
        if d_sum > 1e-9:
            city_hex_shares[did] = (
                float(d_cells["d_LEV"].sum()) / d_sum,
                float(d_cells["d_LMV"].sum()) / d_sum,
                float(d_cells["d_HD"].sum()) / d_sum,
            )
        else:
            city_hex_shares[did] = (0.5, 0.4, 0.1)

    allocs_raw = split_state(safe_budget, city_curves) if city_curves else {}

    # --- Spatial mapping of policy_gaps -> candidates via STRtree (milliseconds, zero SQL spatial scan) ---
    cand_pts_lcc = [Point(float(x), float(y)) for x, y in zip(cx, cy, strict=True)]
    cand_tree = STRtree(cand_pts_lcc)
    cand_records = cand_df.to_dict(orient="records")
    cand_idx_by_id = {str(r["candidate_id"]): i for i, r in enumerate(cand_records)}

    urban_gaps_df = gap_df[gap_df["type"] == "urban_grid"].copy() if not gap_df.empty else pd.DataFrame()
    hw_gaps_df = gap_df[gap_df["type"] == "highway_spacing"].copy() if not gap_df.empty else pd.DataFrame()
    hdv_gaps_df = gap_df[gap_df["type"] == "hdv_spacing"].copy() if not gap_df.empty else pd.DataFrame()

    # Map urban grid gaps to candidates & dominant district + real cell kWh/day demand
    cand_to_urban_gaps: dict[str, set[str]] = {}
    urban_gaps_by_dist: dict[str, set[str]] = {}
    urban_gap_demand: dict[str, float] = {}
    all_urban_gap_ids = set(urban_gaps_df["gap_id"].astype(str).tolist()) if not urban_gaps_df.empty else set()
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
            if len(hits) == 0:
                continue
            hit_dists: list[str] = []
            for h_idx in hits:
                rec = cand_records[int(h_idx)]
                cid = str(rec["candidate_id"])
                cand_to_urban_gaps.setdefault(cid, set()).add(ugid)
                if rec.get("district_id"):
                    hit_dists.append(str(rec["district_id"]))
            if hit_dists:
                dom_did = max(set(hit_dists), key=hit_dists.count)
                urban_gaps_by_dist.setdefault(dom_did, set()).add(ugid)

    # Pre-map highway / HDV corridor gaps to candidate lists projected onto each gap geometry
    corr_radius_m = float(opt_cfg.corridor_candidate_match_radius_m)

    def _collect_corridor_gap_items(sub_gaps: pd.DataFrame, gap_kind: str) -> list[dict[str, Any]]:
        if sub_gaps.empty:
            return []
        g_wgs = [shapely_wkt.loads(w) for w in sub_gaps["wkt"].tolist()]
        g_lcc = gpd.GeoSeries(g_wgs, crs="EPSG:4326").to_crs("EPSG:7755").tolist()
        items: list[dict[str, Any]] = []
        mix_tpl = (
            dict(opt_cfg.hdv_compliance_mix)
            if gap_kind == "hdv_spacing"
            else dict(opt_cfg.highway_compliance_mix)
        )
        for row, line_lcc in zip(sub_gaps.itertuples(index=False), g_lcc, strict=True):
            buf = line_lcc.buffer(corr_radius_m)
            hits = cand_tree.query(buf, predicate="intersects")
            c_objs: list[CorridorCandidate] = []
            dist_votes: list[str] = []
            gap_len_km = float(line_lcc.length) / 1000.0
            for h_idx in hits:
                rec = cand_records[int(h_idx)]
                if (
                    row.corridor_ref
                    and rec.get("corridor_ref")
                    and str(rec["corridor_ref"]) != str(row.corridor_ref)
                    and cand_pts_lcc[int(h_idx)].distance(line_lcc) > 400.0
                ):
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
                did_c = str(rec.get("district_id") or "")
                if did_c:
                    dist_votes.append(did_c)
                c_objs.append(
                    CorridorCandidate(
                        candidate_id=str(rec["candidate_id"]),
                        chainage_km=proj_km,
                        cost_inr=c_tot,
                        x_m=float(rec["x_m"]),
                        y_m=float(rec["y_m"]),
                        score=float(rec["score"]),
                        district_id=did_c,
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
            dom_did = max(set(dist_votes), key=dist_votes.count) if dist_votes else ""
            items.append(
                {
                    "gap_id": str(row.gap_id),
                    "gap_type": gap_kind,
                    "length_km": max(gap_len_km, float(row.length_or_area)),
                    "severity": float(row.severity),
                    "district_id": dom_did,
                    "candidates": c_objs,
                }
            )
        return items

    hw_gap_items = _collect_corridor_gap_items(hw_gaps_df, "highway_spacing")
    hdv_gap_items = _collect_corridor_gap_items(hdv_gaps_df, "hdv_spacing")

    hw_by_dist: dict[str, list[dict[str, Any]]] = {}
    uncovered_hw_km = 0.0
    uncovered_hdv_km = 0.0
    for item in hw_gap_items + hdv_gap_items:
        if item["district_id"]:
            hw_by_dist.setdefault(str(item["district_id"]), []).append(item)
        else:
            if item["gap_type"] == "highway_spacing":
                uncovered_hw_km += float(item["length_km"])
            else:
                uncovered_hdv_km += float(item["length_km"])

    # Compute per-district deficit + policy gap weight for statewide fairness & anti-clustering
    deficit_weights: dict[str, float] = {}
    for did in ordered_dids:
        d_cells = hex_by_dist.get(did)
        dem_sum = float(d_cells["selected_kwh_day"].sum()) if d_cells is not None and not d_cells.empty else 0.0
        n_ug = len(urban_gaps_by_dist.get(did, set()))
        n_hw = sum(1 for x in hw_by_dist.get(did, []))
        deficit_weights[did] = max(0.0, dem_sum + (n_ug * 120.0) + (n_hw * 450.0))

    allocs_by_city = _rebalance_district_budgets(
        allocs_raw,
        safe_budget,
        deficit_weights,
        min_share=float(opt_cfg.district_min_budget_share),
        max_share=float(opt_cfg.district_max_budget_share),
    )
    for did in ordered_dids:
        allocs_by_city.setdefault(did, 0.0)

    # Ensure each candidate has urban compliance cost ready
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

    # --- Execute Stage A (Compliance) + Stage B (Efficiency) strictly within district & state budgets ---
    selected_sites_raw: list[dict[str, Any]] = []
    selected_cids_global: set[str] = set()
    selected_xy_global: list[tuple[float, float]] = []
    used_h3_counts: dict[str, int] = {}
    used_h3_r7_counts: dict[str, int] = {}
    max_per_h3 = int(opt_cfg.max_sites_per_h3_r8)
    max_per_h3_r7 = int(opt_cfg.max_sites_per_h3_r7)
    max_adaptive_sep_m = float(opt_cfg.max_adaptive_separation_m)
    fill_ratio = float(opt_cfg.adaptive_separation_fill_ratio)
    median_comp_cost = float(pd.Series([r["compliance_cost_inr"] for r in cand_records]).median()) if cand_records else 1500.0
    min_corr_sep_m = max(min_sep_m, float(opt_cfg.min_corridor_separation_m))
    kwh_cap_factor = float(policy.supply_conventions.kwh_per_kw_day_factor) * float(
        policy.supply_conventions.station_uptime_default
    )
    covered_urban_gaps_global: set[str] = set()
    total_spend = 0.0
    stage_a_count = 0
    stage_b_count = 0
    rec_districts: list[dict[str, Any]] = []

    def _can_place_h3(rec_row: dict[str, Any], enforce_r7: bool = True) -> bool:
        h3_val = str(rec_row.get("h3_r8") or "")
        if h3_val and used_h3_counts.get(h3_val, 0) >= max_per_h3:
            return False
        if enforce_r7:
            z7 = str(rec_row.get("h3_r7") or "")
            if z7 and used_h3_r7_counts.get(z7, 0) >= max_per_h3_r7:
                return False
        return True

    def _mark_h3(rec_row: dict[str, Any]) -> None:
        h3_val = str(rec_row.get("h3_r8") or "")
        if h3_val:
            used_h3_counts[h3_val] = used_h3_counts.get(h3_val, 0) + 1
        z7 = str(rec_row.get("h3_r7") or "")
        if z7:
            used_h3_r7_counts[z7] = used_h3_r7_counts.get(z7, 0) + 1

    active_dids = sorted(set(ordered_dids) | set(allocs_by_city.keys()), key=lambda d: -float(allocs_by_city.get(d, 0.0)))
    for did in active_dids:
        d_budget = float(allocs_by_city.get(did, 0.0))
        if d_budget <= 0.0:
            # Record uncovered corridor lengths from unbudgeted districts
            for item in hw_by_dist.get(did, []):
                if item["gap_type"] == "highway_spacing":
                    uncovered_hw_km += float(item["length_km"])
                else:
                    uncovered_hdv_km += float(item["length_km"])
            continue

        d_budget = min(d_budget, max(0.0, safe_budget - total_spend))
        if d_budget <= 0.0:
            continue

        dist_spend = 0.0
        stage_a_cap = d_budget * float(opt_cfg.stage_a_budget_share_cap)
        dist_target_sep_m = _compute_district_target_sep_m(
            hex_by_dist.get(did),
            cand_by_dist.get(did),
            d_budget,
            median_comp_cost,
            base_min_sep_m=min_sep_m,
            max_adaptive_sep_m=max_adaptive_sep_m,
            fill_ratio=fill_ratio,
        )

        # Stage A1: Urban grid set cover with district-wide geometric spacing & macro-zone cap
        d_urban_gaps = urban_gaps_by_dist.get(did, set()) - covered_urban_gaps_global
        if d_urban_gaps:
            d_cand_list = [
                cand_records[cand_idx_by_id[str(cid)]]
                for cid in cand_by_dist.get(did, pd.DataFrame()).get("candidate_id", [])
                if str(cid) not in selected_cids_global
                and _can_place_h3(cand_records[cand_idx_by_id[str(cid)]], enforce_r7=True)
            ]
            u_sel, u_spend, u_cov, _ = solve_urban_grid_set_cover(
                uncovered_gap_ids=d_urban_gaps,
                candidates=d_cand_list,
                cand_to_gaps=cand_to_urban_gaps,
                budget_inr=stage_a_cap,
                min_sep_m=dist_target_sep_m,
                already_selected_xy=selected_xy_global,
            )
            covered_urban_gaps_global |= u_cov
            for rec in u_sel:
                cid = str(rec["candidate_id"])
                if cid in selected_cids_global or not _can_place_h3(rec, enforce_r7=True):
                    continue
                if not _passes_min_sep(float(rec["x_m"]), float(rec["y_m"]), selected_xy_global, dist_target_sep_m):
                    continue
                selected_cids_global.add(cid)
                selected_xy_global.append((float(rec["x_m"]), float(rec["y_m"])))
                _mark_h3(rec)
                gap_dem = sum(
                    urban_gap_demand.get(gid, 0.0) for gid in cand_to_urban_gaps.get(cid, set())
                )
                cap_bound = float(rec["compliance_kw_total"]) * kwh_cap_factor
                est_dem = min(cap_bound, max(gap_dem, cap_bound * 0.45)) if gap_dem > 0.0 else cap_bound * 0.45
                selected_sites_raw.append(
                    {
                        "rec": rec,
                        "stage": "compliance",
                        "charger_mix": dict(rec["compliance_mix"]),
                        "kw_total": float(rec["compliance_kw_total"]),
                        "grid_tier": str(rec["compliance_grid_tier"]),
                        "grid_upgrade_cost_inr": float(rec["compliance_grid_upgrade_inr"]),
                        "total_cost_inr": float(rec["compliance_cost_inr"]),
                        "demand_served": round(est_dem, 2),
                        "policy_gap_closed": 1.0,
                        "extra_reason": "Closes uncovered urban policy grid cell",
                    }
                )
                stage_a_count += 1
                dist_spend += float(rec["compliance_cost_inr"])

        # Stage A2: Corridor chainage DP (highway, then HDV) with corridor anti-clustering spacing
        rem_stage_a = max(0.0, stage_a_cap - dist_spend)
        d_corr_gaps = sorted(
            hw_by_dist.get(did, []),
            key=lambda x: (0 if x["gap_type"] == "highway_spacing" else 1, -x["severity"]),
        )
        for item in d_corr_gaps:
            max_sp = (
                float(policy.spacing_rules.highway_spacing_km)
                if item["gap_type"] == "highway_spacing"
                else float(policy.spacing_rules.heavy_duty_spacing_km)
            )
            elig_corr_cands = [
                c
                for c in item["candidates"]
                if c.candidate_id not in selected_cids_global
                and _can_place_h3(cand_records[cand_idx_by_id[c.candidate_id]], enforce_r7=True)
            ]
            dp_res = solve_corridor_chainage_dp(
                start_km=0.0,
                end_km=float(item["length_km"]),
                max_spacing_km=max_sp,
                candidates=elig_corr_cands,
                budget_inr=rem_stage_a,
                min_sep_m=min_corr_sep_m,
                already_selected_xy=selected_xy_global,
            )
            if item["gap_type"] == "highway_spacing":
                uncovered_hw_km += dp_res.uncovered_km
            else:
                uncovered_hdv_km += dp_res.uncovered_km

            cand_lookup = {c.candidate_id: c for c in elig_corr_cands}
            cov_frac = (
                dp_res.covered_km / max(1e-6, float(item["length_km"]))
                if float(item["length_km"]) > 0.0
                else 1.0
            )
            for scid in dp_res.selected_ids:
                if scid in selected_cids_global or scid not in cand_lookup:
                    continue
                cc = cand_lookup[scid]
                rec = cand_records[cand_idx_by_id[scid]]
                if not _can_place_h3(rec, enforce_r7=True) or not _passes_min_sep(cc.x_m, cc.y_m, selected_xy_global, min_corr_sep_m):
                    continue
                selected_cids_global.add(scid)
                selected_xy_global.append((cc.x_m, cc.y_m))
                _mark_h3(rec)
                cap_bound = float(cc.meta["kw_total"]) * kwh_cap_factor
                traf_est = float(rec.get("traffic_proxy", 0.0)) * 0.12 + 80.0
                selected_sites_raw.append(
                    {
                        "rec": rec,
                        "stage": "compliance",
                        "charger_mix": dict(cc.meta["mix"]),
                        "kw_total": float(cc.meta["kw_total"]),
                        "grid_tier": str(cc.meta["grid_tier"]),
                        "grid_upgrade_cost_inr": float(cc.meta["grid_upgrade_cost_inr"]),
                        "total_cost_inr": float(cc.meta["total_cost_inr"]),
                        "demand_served": round(min(cap_bound, traf_est), 2),
                        "policy_gap_closed": round(min(1.0, cov_frac), 4),
                        "extra_reason": (
                            f"Closes {int(max_sp)} km {'HDV fast' if item['gap_type']=='hdv_spacing' else 'highway'} corridor gap via DP"
                        ),
                    }
                )
                stage_a_count += 1
                dist_spend += float(cc.meta["total_cost_inr"])
            rem_stage_a = max(0.0, stage_a_cap - dist_spend)

        # Stage B: Efficiency via LazyGreedyPlacer on remaining budget (Pass 1 wide dispersion -> Pass 2 base fill)
        rem_b_budget = min(max(0.0, d_budget - dist_spend), max(0.0, safe_budget - total_spend - dist_spend))
        d_cells = hex_by_dist.get(did)
        d_cands = cand_by_dist.get(did)
        dist_b_added_sigma = 0.0
        dist_b_sites = 0

        if rem_b_budget > 0.0 and d_cells is not None and not d_cells.empty and d_cands is not None and not d_cands.empty:
            b_cand_rows = [
                rec
                for rec in cand_by_dist[did].to_dict(orient="records")
                if str(rec["candidate_id"]) not in selected_cids_global
                and _can_place_h3(rec, enforce_r7=False)
                and _passes_min_sep(float(rec["x_m"]), float(rec["y_m"]), selected_xy_global, min_sep_m)
            ]
            if b_cand_rows:
                b_cands_df = pd.DataFrame(b_cand_rows)
                base_ex = ex_by_dist.get(
                    did, pd.DataFrame(columns=["station_id", "lat", "lon", "S_LEV", "S_LMV", "S_HD"])
                ).copy()
                stage_a_ex = []
                for item_sa in selected_sites_raw:
                    r_sa = item_sa["rec"]
                    if str(r_sa.get("district_id")) == did:
                        stage_a_ex.append(
                            {
                                "station_id": f"STAGEA_{r_sa['candidate_id']}",
                                "lat": float(r_sa["lat"]),
                                "lon": float(r_sa["lon"]),
                                "S_LEV": float(item_sa["kw_total"]) * 2.5,
                                "S_LMV": float(item_sa["kw_total"]) * 4.0,
                                "S_HD": float(item_sa["kw_total"]) * 1.5,
                            }
                        )
                if stage_a_ex:
                    base_ex = pd.concat([base_ex, pd.DataFrame(stage_a_ex)], ignore_index=True)

                reg_mode = str(b_cands_df["region_type"].mode().iloc[0])
                b_inst = _build_district_placement_instance(
                    district_id=did,
                    cells_df=d_cells,
                    cands_df=b_cands_df,
                    existing_df=base_ex,
                    types_df=types_df,
                    budget_inr=rem_b_budget,
                    cfg=cfg,
                    policy=policy,
                    region_type_mode=reg_mode,
                    seed=seed,
                )
                b_res = LazyGreedyPlacer().solve(b_inst, time_limit_s=2.0, seed=seed)

                gain_by_idx: dict[int, float] = {}
                for inc in b_res.trace:
                    gain_by_idx[inc.site_idx] = gain_by_idx.get(inc.site_idx, 0.0) + float(inc.delta_sigma)

                open_idxs = sorted(
                    [i for i, v in b_res.o.items() if v > 0],
                    key=lambda idx: (-gain_by_idx.get(idx, 0.0), idx),
                )
                t_names = b_inst.types["charger_type"].tolist()
                w_23, w_4, w_hd = city_hex_shares.get(did, (0.5, 0.4, 0.1))

                # Pass 1: wide district spacing + H3 res-7 macro-zone cap; Pass 2: base spacing if budget remains
                for sep_threshold, use_r7_cap in ((dist_target_sep_m, True), (min_sep_m, False)):
                    for i_idx in open_idxs:
                        if rem_b_budget <= 1000.0:
                            break
                        cand_row = b_inst.candidates.iloc[i_idx].to_dict()
                        cid = str(cand_row["candidate_id"])
                        if cid in selected_cids_global or not _can_place_h3(cand_row, enforce_r7=use_r7_cap):
                            continue
                        if not _passes_min_sep(float(cand_row["x_m"]), float(cand_row["y_m"]), selected_xy_global, sep_threshold):
                            continue
                        raw_mix = {
                            t_names[k]: int(cnt)
                            for (ci, k), cnt in b_res.n.items()
                            if ci == i_idx and int(cnt) > 0
                        }
                        mix, kw_t, gt, g_up, tot_c = _assign_segment_aligned_mix(
                            base_mix=raw_mix,
                            region_type=str(cand_row["region_type"]),
                            poi_type=str(cand_row["poi_type"]),
                            w_2w3w=w_23,
                            w_4w=w_4,
                            w_hd=w_hd,
                            cand_row=cand_row,
                            remaining_budget_for_site=rem_b_budget,
                            cfg=cfg,
                            policy=policy,
                        )
                        if tot_c > rem_b_budget + 1e-6:
                            continue

                        selected_cids_global.add(cid)
                        selected_xy_global.append((float(cand_row["x_m"]), float(cand_row["y_m"])))
                        _mark_h3(cand_row)
                        dsigma = float(gain_by_idx.get(i_idx, 0.0))
                        base_kw = max(
                            1.0,
                            sum(float(cfg.charger_types.charger_types[k].power_kw) * int(cnt) for k, cnt in raw_mix.items()),
                        )
                        served_b = max(dsigma, min(kw_t * kwh_cap_factor * 0.70, dsigma * (kw_t / base_kw)))
                        selected_sites_raw.append(
                            {
                                "rec": cand_records[cand_idx_by_id[cid]],
                                "stage": "efficiency",
                                "charger_mix": mix,
                                "kw_total": kw_t,
                                "grid_tier": gt,
                                "grid_upgrade_cost_inr": g_up,
                                "total_cost_inr": tot_c,
                                "demand_served": round(max(0.0, served_b), 2),
                                "policy_gap_closed": 1.0 if cand_to_urban_gaps.get(cid) else 0.0,
                                "extra_reason": "High unmet E2SFCA demand served per rupee",
                            }
                        )
                        dist_spend += tot_c
                        rem_b_budget = max(0.0, rem_b_budget - tot_c)
                        dist_b_added_sigma += served_b
                        dist_b_sites += 1
                        stage_b_count += 1

        total_spend += dist_spend
        rec_districts.append(
            {
                "district_id": did,
                "district_name": district_names.get(did, did),
                "allocated_budget_inr": round(d_budget, 2),
                "estimated_spend_inr": round(dist_spend, 2),
                "efficiency_sites": dist_b_sites,
                "added_kwh_day": round(dist_b_added_sigma, 2),
            }
        )

    # --- Pilot MILP Validation Hook (solve one funded pilot district with HiGHS MILP) ---
    pilot_report: PilotMilpGapReport | None = None
    pilot_did = next(
        (d["district_id"] for d in rec_districts if d["district_id"] in city_instances and d["allocated_budget_inr"] > 0),
        None,
    )
    if pilot_did is not None:
        pilot_cfg = opt_cfg.milp_pilot
        p_alloc = float(allocs_by_city.get(pilot_did, safe_budget * 0.1))
        p_inst = replace(city_instances[pilot_did], budget=p_alloc)
        pilot_report = compare_greedy_vs_milp(
            p_inst,
            district_id=pilot_did,
            district_name=district_names.get(pilot_did, pilot_did),
            max_candidates=int(pilot_cfg.max_candidates),
            max_cells=int(pilot_cfg.max_cells),
            time_limit_s=float(pilot_cfg.time_limit_s),
            seed=seed,
        )

    # --- Assemble frozen `RecommendedSite` models ---
    # Sort within Stage A first (compliance first), then Stage B (efficiency) by score desc
    stage_a_items = sorted(
        [x for x in selected_sites_raw if x["stage"] == "compliance"],
        key=lambda x: (-float(x["rec"]["score"]), str(x["rec"]["candidate_id"])),
    )
    stage_b_items = sorted(
        [x for x in selected_sites_raw if x["stage"] == "efficiency"],
        key=lambda x: (-float(x["demand_served"]), -float(x["rec"]["score"]), str(x["rec"]["candidate_id"])),
    )
    ordered_items = stage_a_items + stage_b_items

    sites_out: list[RecommendedSite] = []
    cand_dist_map: dict[str, str] = {}
    for rank_idx, item in enumerate(ordered_items, start=1):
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
        rc_list = [str(r) for r in raw_rc][:2] + [str(item["extra_reason"])]

        conf = _confidence_tier(
            score=float(rec["score"]),
            grid_reachable=bool(rec.get("grid_reachable", True)),
            needs_manual_check=bool(rec.get("needs_manual_check", False)),
            nearest_existing_m=float(rec.get("dist_to_existing_station_m", 0.0)),
            policy=policy,
        )
        site_obj = RecommendedSite(
            site_id=str(rec["candidate_id"]),
            lat=float(rec["lat"]),
            lon=float(rec["lon"]),
            poi_name=str(rec.get("poi_name") or rec["poi_type"]),
            poi_type=str(rec["poi_type"]),
            rank=rank_idx,
            score=max(0.0, min(1.0, round(float(rec["score"]), 4))),
            score_components=comp_clean,
            reason_codes=rc_list,
            charger_mix={str(k): int(v) for k, v in item["charger_mix"].items()},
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
            district=str(rec.get("district") or district_names.get(str(rec.get("district_id")), "Unknown")),
            horizon_year=int(horizon_year),
        )
        sites_out.append(site_obj)
        if rec.get("district_id"):
            cand_dist_map[site_obj.site_id] = str(rec["district_id"])

    merged_curve = (
        merge_city_curves(city_curves, state_id, state_budget_cap=safe_budget)
        if city_curves
        else None
    )
    curve_pts = (
        [
            {"budget_inr": round(float(b), 2), "added_kwh_day": round(float(g), 2)}
            for b, g in merged_curve.points[:15]
        ]
        if merged_curve
        else []
    )

    uncov_urb_count = len(all_urban_gap_ids - covered_urban_gaps_global)
    res = OptimizerV2Result(
        run_id=rid,
        state_id=state_id,
        state_name=state_name,
        horizon_year=int(horizon_year),
        scenario=scen,
        budget_inr=round(safe_budget, 2),
        seed=int(seed),
        total_spend_inr=round(total_spend, 2),
        stage_a_sites=len(stage_a_items),
        stage_b_sites=len(stage_b_items),
        uncovered_urban_gaps=uncov_urb_count,
        uncovered_highway_km=round(uncovered_hw_km, 3),
        uncovered_hdv_km=round(uncovered_hdv_km, 3),
        pilot_milp_gap=pilot_report,
        recommended_districts=rec_districts,
        sites=sites_out,
        curve_points=curve_pts,
        runtime_seconds=round(time.perf_counter() - t0, 3),
        persisted=False,
    )

    if persist:
        _persist_recommendations(eng, res, cand_dist_map)
        res = replace(res, persisted=True)

    return res


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run RecSys v2 Compliance-First + Efficiency Optimizer")
    parser.add_argument("--state", required=True, help="State name, code, or state_id (e.g. Maharashtra)")
    parser.add_argument("--budget-inr", type=float, default=250_000_000.0, help="State budget in INR")
    parser.add_argument("--horizon-year", type=int, default=2030, choices=[2027, 2030])
    parser.add_argument("--scenario", default="base", choices=["low", "conservative", "base", "high", "optimistic"])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-persist", action="store_true")
    args = parser.parse_args(argv)

    res = run_state_placement_v2(
        args.state,
        args.budget_inr,
        horizon_year=args.horizon_year,
        scenario=args.scenario,
        seed=args.seed,
        persist=not args.no_persist,
    )
    payload = {
        "run_id": res.run_id,
        "state": res.state_name,
        "horizon_year": res.horizon_year,
        "scenario": res.scenario,
        "budget_inr": res.budget_inr,
        "total_spend_inr": res.total_spend_inr,
        "stage_a_sites": res.stage_a_sites,
        "stage_b_sites": res.stage_b_sites,
        "total_sites": len(res.sites),
        "uncovered_urban_gaps": res.uncovered_urban_gaps,
        "uncovered_highway_km": res.uncovered_highway_km,
        "uncovered_hdv_km": res.uncovered_hdv_km,
        "pilot_milp_gap": res.pilot_milp_gap.__dict__ if res.pilot_milp_gap else None,
        "runtime_seconds": res.runtime_seconds,
        "persisted": res.persisted,
    }
    print(json.dumps(payload, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
