"""AUGMECON epsilon-constraint Pareto frontier sweep across placement objectives (METHODOLOGY §7)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from evplan.placement.milp import MILPPlacer
from evplan.placement.models import PlacementInstance, PlacementParams, PlacementResult


@dataclass(frozen=True)
class ParetoPoint:
    """Single non-dominated point on the multi-objective EV siting frontier."""

    eps_budget_frac: float
    budget_cap_inr: float
    spend_inr: float
    o1_sigma: float
    o2_cov_demand: float
    o3_min_group_cov: float
    result: PlacementResult


def augmecon_pareto_sweep(
    inst: PlacementInstance,
    *,
    n_points: int = 6,
    time_limit_per_point_s: float = 15.0,
    seed: int = 0,
    enforce_cov_floor: bool = False,
) -> list[ParetoPoint]:
    """Generate an epsilon-constraint Pareto frontier between spend (O4) and served demand (O1).

    Sweeps budget caps from `1 / n_points` to `1.0 * inst.budget` with lexicographic cost
    minimization enabled (`lexicographic_min_cost=True`) so every frontier point is
    strictly weakly non-dominated.
    """
    n_pts = max(2, int(n_points))
    fracs = np.linspace(1.0 / n_pts, 1.0, n_pts)
    placer = MILPPlacer(
        enforce_cov_floor=enforce_cov_floor,
        lexicographic_min_cost=True,
    )
    points: list[ParetoPoint] = []
    for frac in fracs:
        sub_budget = float(frac) * float(inst.budget)
        sub_params = PlacementParams(
            eps_cov=inst.params.eps_cov,
            eps_eq=inst.params.eps_eq,
            tau0_min=inst.params.tau0_min,
            tau1_min=inst.params.tau1_min,
            cost_multiplier=inst.params.cost_multiplier,
            seed=seed,
            region_id=inst.params.region_id,
        )
        sub_inst = PlacementInstance(
            cells=inst.cells,
            existing=inst.existing,
            candidates=inst.candidates,
            types=inst.types,
            tau=inst.tau,
            decay=inst.decay,
            budget=sub_budget,
            params=sub_params,
            groups=inst.groups,
            cfg=inst.cfg,
        )
        res = placer.solve(sub_inst, time_limit_s=time_limit_per_point_s, seed=seed)
        points.append(
            ParetoPoint(
                eps_budget_frac=float(frac),
                budget_cap_inr=sub_budget,
                spend_inr=float(res.spend),
                o1_sigma=float(res.objective["O1_sigma"]),
                o2_cov_demand=float(res.objective["O2_cov_demand"]),
                o3_min_group_cov=float(res.objective["O3_min_group_cov"]),
                result=res,
            )
        )

    # Filter weakly dominated points while keeping distinct trade-offs
    frontier: list[ParetoPoint] = []
    best_sig = -1.0
    for pt in sorted(points, key=lambda p: (p.spend_inr, -p.o1_sigma)):
        if pt.o1_sigma > best_sig + 1e-6 or not frontier:
            frontier.append(pt)
            best_sig = max(best_sig, pt.o1_sigma)
    return frontier
