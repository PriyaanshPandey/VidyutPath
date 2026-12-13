"""O-01, O-02, O-06: Exact MILP (A2), XS brute-force oracle, OR-Tools cross-check, monotonicity, and slack tests."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import sparse

from evplan.config import load_config
from evplan.placement import (
    LPRelaxationPlacer,
    MILPPlacer,
    PlacementInstance,
    PlacementParams,
    brute_force_xs_oracle,
    solve_ortools_crosscheck,
)
from evplan.synth import make_instance

CFG = load_config()


def _make_tiny_oracle_instance(seed: int, budget_frac: float) -> PlacementInstance:
    """Slice a 4-candidate, 2-type, 10-cell XS instance tractable for exhaustive enumeration."""
    base = make_instance("XS", seed=seed, budget_frac=budget_frac, cfg=CFG)
    n_c = 4
    n_h = 10
    n_ex = len(base.existing)
    keep_cols = list(range(n_ex)) + list(range(n_ex, n_ex + n_c))
    tau_sub = base.tau.tocsr()[:n_h, keep_cols].tocsr()
    cands_sub = base.candidates.iloc[:n_c].copy().reset_index(drop=True)
    cands_sub["bays_max"] = 2
    return PlacementInstance(
        cells=base.cells.iloc[:n_h].copy().reset_index(drop=True),
        existing=base.existing,
        candidates=cands_sub,
        types=base.types.iloc[:2].copy().reset_index(drop=True),
        tau=tau_sub,
        decay=base.decay,
        budget=float(budget_frac * 5.0e6),
        params=PlacementParams(
            eps_cov=0.0, tau0_min=base.params.tau0_min, tau1_min=base.params.tau1_min, seed=seed
        ),
        cfg=CFG,
    )


def test_o01_milp_matches_brute_force_oracle_on_50_xs_instances() -> None:
    milp = MILPPlacer(enforce_cov_floor=False, lexicographic_min_cost=False, mip_gap_override=0.0)
    for seed in range(1, 51):
        budget_frac = 0.25 + 0.015 * (seed % 40)
        inst = _make_tiny_oracle_instance(seed=seed, budget_frac=budget_frac)
        oracle_res = brute_force_xs_oracle(inst)
        milp_res = milp.solve(inst, time_limit_s=15.0, seed=seed)
        assert milp_res.status == "OPTIMAL"
        assert milp_res.objective["O1_sigma"] == pytest.approx(
            oracle_res.objective["O1_sigma"], abs=1e-3
        )
        assert milp_res.spend <= inst.budget + 1e-2


def test_o01_highs_matches_ortools_crosscheck_and_lp_bound() -> None:
    inst = make_instance("S", seed=20261212, budget_frac=0.30, cfg=CFG)
    milp_res = MILPPlacer(enforce_cov_floor=False, lexicographic_min_cost=False).solve(
        inst, time_limit_s=30.0, seed=20261212
    )
    ort_res = solve_ortools_crosscheck(inst, time_limit_s=30.0)
    lp_res = LPRelaxationPlacer().solve(inst, time_limit_s=15.0, seed=20261212)

    assert milp_res.objective["O1_sigma"] == pytest.approx(ort_res.objective["O1_sigma"], rel=1e-2)
    assert lp_res.extra["lp_upper_bound"] is not None
    assert float(lp_res.extra["lp_upper_bound"]) >= milp_res.objective["O1_sigma"] - 1e-3


def test_o02_milp_monotone_non_decreasing_in_budget() -> None:
    inst_low = make_instance("XS", seed=77, budget_frac=0.20, cfg=CFG)
    inst_mid = PlacementInstance(
        cells=inst_low.cells,
        existing=inst_low.existing,
        candidates=inst_low.candidates,
        types=inst_low.types,
        tau=inst_low.tau,
        decay=inst_low.decay,
        budget=inst_low.budget * 1.6,
        params=inst_low.params,
        cfg=CFG,
    )
    inst_high = PlacementInstance(
        cells=inst_low.cells,
        existing=inst_low.existing,
        candidates=inst_low.candidates,
        types=inst_low.types,
        tau=inst_low.tau,
        decay=inst_low.decay,
        budget=inst_low.budget * 2.5,
        params=inst_low.params,
        cfg=CFG,
    )
    milp = MILPPlacer(enforce_cov_floor=False, lexicographic_min_cost=False)
    o1_l = milp.solve(inst_low, time_limit_s=20.0, seed=77).objective["O1_sigma"]
    o1_m = milp.solve(inst_mid, time_limit_s=20.0, seed=77).objective["O1_sigma"]
    o1_h = milp.solve(inst_high, time_limit_s=20.0, seed=77).objective["O1_sigma"]
    assert o1_m >= o1_l - 1e-4
    assert o1_h >= o1_m - 1e-4


def test_o06_infeasible_coverage_floor_reports_slack_without_crash() -> None:
    base = make_instance("XS", seed=99, budget_frac=0.30, cfg=CFG)
    # Zero out tau for half the cells so eps_cov=0.99 is physically unreachable -> slack > 0
    tau_mod = base.tau.tolil()
    tau_mod[len(base.cells) // 2 :, :] = 0.0
    inst = PlacementInstance(
        cells=base.cells,
        existing=base.existing,
        candidates=base.candidates,
        types=base.types,
        tau=sparse.csr_matrix(tau_mod),
        decay=base.decay,
        budget=base.budget,
        params=PlacementParams(
            eps_cov=0.99, tau0_min=base.params.tau0_min, tau1_min=base.params.tau1_min, seed=99
        ),
        cfg=CFG,
    )
    res = MILPPlacer(enforce_cov_floor=True, lexicographic_min_cost=False).solve(
        inst, time_limit_s=20.0, seed=99
    )
    assert res.status in {"OPTIMAL", "FEASIBLE", "TIME_LIMIT"}
    assert res.extra["cov_slack_var"] > 0.0
    assert np.isfinite(res.objective["O1_sigma"])
