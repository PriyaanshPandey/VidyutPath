"""Baseline placement algorithms A0a (random), A0b (pop-proportional), and A0c (weighted MCDA)."""

from __future__ import annotations

import time

import numpy as np

from evplan.costs import get_grid_tier, site_cost
from evplan.placement.evaluate import evaluate
from evplan.placement.models import PlacementInstance, PlacementResult


def _min_feasible_tier(inst: PlacementInstance, i_idx: int, kw_needed: float) -> int | None:
    spare_kw = float(inst.candidates.iloc[i_idx].get("spare_kw", 0.0))
    for tier_spec in sorted(inst.cfg.costs.grid_tiers, key=lambda t: t.tier):
        cap = spare_kw if tier_spec.tier == 0 and spare_kw > 0 else tier_spec.kw_cap
        if tier_spec.tier == 0 and spare_kw <= 0.0:
            # Tier 0 uses configured cap when spare_kw is 0 only if grid_known is False/allowable
            cap = tier_spec.kw_cap
        if kw_needed <= cap + 1e-6:
            return int(tier_spec.tier)
    return None


def _open_default_site_cost(
    inst: PlacementInstance,
    i_idx: int,
    k_idx: int,
    units: int = 1,
) -> tuple[int, float] | None:
    cand = inst.candidates.iloc[i_idx]
    tspec = inst.types.iloc[k_idx]
    bays_max = int(cand.get("bays_max", 8))
    if units > bays_max or units > int(tspec.get("max_units_per_site", bays_max)):
        return None
    kw = float(tspec["power_kw"]) * units
    tier = _min_feasible_tier(inst, i_idx, kw)
    if tier is None:
        return None
    bd = site_cost(
        parcel_type=str(cand.get("parcel_type", "default")),
        grid_dist_m=float(cand.get("grid_dist_m", 0.0)),
        tier=tier,
        charger_counts={str(tspec["charger_type"]): units},
        cfg=inst.cfg,
        region_multiplier=float(cand.get("region_multiplier", 1.0)),
        cost_multiplier=inst.params.cost_multiplier,
    )
    return tier, bd.total_inr


def _fill_sites_in_order(
    inst: PlacementInstance,
    site_order: list[int],
    default_k: int = 0,
    runtime_start: float = 0.0,
) -> PlacementResult:
    o: dict[int, int] = {}
    n: dict[tuple[int, int], int] = {}
    tiers: dict[int, int] = {}
    spend = 0.0
    for i_idx in site_order:
        res = _open_default_site_cost(inst, i_idx, default_k, units=1)
        if res is None:
            continue
        tier, cost_inr = res
        if spend + cost_inr <= inst.budget + 1e-6:
            o[i_idx] = 1
            n[(i_idx, default_k)] = 1
            tiers[i_idx] = tier
            spend += cost_inr
    return evaluate(
        inst, o, n, tiers, status="BASELINE", runtime_s=time.perf_counter() - runtime_start
    )


class RandomFeasiblePlacer:
    """A0a: Uniform random feasible candidate ordering until budget exhausted."""

    name = "A0a_random"

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float = 60.0,
        seed: int = 0,
    ) -> PlacementResult:
        t0 = time.perf_counter()
        rng = np.random.default_rng(seed)
        order = rng.permutation(len(inst.candidates)).tolist()
        return _fill_sites_in_order(inst, order, default_k=0, runtime_start=t0)


class PopProportionalPlacer:
    """A0b: Rank candidates by reachable cell demand and place until budget exhausted."""

    name = "A0b_pop_proportional"

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float = 60.0,
        seed: int = 0,
    ) -> PlacementResult:
        t0 = time.perf_counter()
        _, a_cand = inst.decay_matrices()
        dem_cols = [f"d_{g}" for g in inst.groups if f"d_{g}" in inst.cells.columns]
        cell_d = (
            inst.cells[dem_cols].sum(axis=1).to_numpy(dtype=float)
            if dem_cols
            else inst.cells["pop"].to_numpy(dtype=float)
        )
        reach_dem = np.asarray(a_cand.T.dot(cell_d)).ravel()
        order = np.argsort(-reach_dem).tolist()
        return _fill_sites_in_order(inst, order, default_k=0, runtime_start=t0)


class ScoreAndRankPlacer:
    """A0c: Weighted MCDA score-and-rank baseline using ROC prior from config/weights.yaml."""

    name = "A0c_score_rank"

    def __init__(self, weights_override: dict[str, float] | None = None) -> None:
        self.weights_override = weights_override

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float = 60.0,
        seed: int = 0,
    ) -> PlacementResult:
        t0 = time.perf_counter()
        n_cand = len(inst.candidates)
        if n_cand == 0:
            return evaluate(inst, {}, {}, {}, status="BASELINE", runtime_s=time.perf_counter() - t0)

        _, a_cand = inst.decay_matrices()
        dem_cols = [f"d_{g}" for g in inst.groups if f"d_{g}" in inst.cells.columns]
        cell_d = (
            inst.cells[dem_cols].sum(axis=1).to_numpy(dtype=float)
            if dem_cols
            else inst.cells["pop"].to_numpy(dtype=float)
        )
        reach_dem = np.asarray(a_cand.T.dot(cell_d)).ravel()
        reach_cov = np.asarray(a_cand.sum(axis=0)).ravel()

        def _norm(v: np.ndarray) -> np.ndarray:
            hi = float(np.max(v))
            lo = float(np.min(v))
            return (v - lo) / (hi - lo) if hi > lo else np.ones_like(v) * 0.5

        grid_dist = inst.candidates.get("grid_dist_m", np.zeros(n_cand)).to_numpy(dtype=float)
        readiness = np.where(
            inst.candidates["parcel_type"].isin(["fuel_pump", "parking", "mall"]), 1.0, 0.3
        )
        scores_mat: dict[str, np.ndarray] = {
            "coverage_gain": _norm(reach_cov),
            "demand": _norm(reach_dem),
            "traffic": _norm(reach_dem),
            "public_places": readiness,
            "readiness": readiness,
            "grid_proximity": 1.0 - _norm(grid_dist),
            "economic_activity": _norm(reach_dem),
        }

        # Derive ROC weights dynamically from config/weights.yaml ranks (no hardcoded weights)
        if self.weights_override is not None:
            w = self.weights_override
        else:
            ranks = inst.cfg.weights.ranks_by_setting["urban"]
            m = len(ranks)
            w = {}
            for crit, r in ranks.items():
                w[crit] = sum(1.0 / q for q in range(r, m + 1)) / float(m)

        total_score = np.zeros(n_cand, dtype=float)
        for crit, arr in scores_mat.items():
            total_score += float(w.get(crit, 0.0)) * arr

        order = np.argsort(-total_score).tolist()
        # Use max tier capacity check cleanly
        _ = get_grid_tier(inst.cfg.costs, 0)
        return _fill_sites_in_order(inst, order, default_k=0, runtime_start=t0)


__all__ = [
    "PopProportionalPlacer",
    "RandomFeasiblePlacer",
    "ScoreAndRankPlacer",
]
