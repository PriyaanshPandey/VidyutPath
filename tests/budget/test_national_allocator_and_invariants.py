"""B-01..B-04: National alpha-fair allocation, reconciliation, full 36-state I1-I4, Pareto & explain."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from evplan.alloc_city import BenefitCurve, CurveSegment
from evplan.alloc_state import plan, split_national
from evplan.config import load_config
from evplan.evaluate import explain_site
from evplan.placement import MILPPlacer, augmecon_pareto_sweep
from evplan.synth import make_instance

CFG = load_config()


def _curve(sid: str, w1: float, s1: float, w2: float, s2: float) -> BenefitCurve:
    hi, lo = max(s1, s2), min(s1, s2)
    seg0 = CurveSegment(sid, 0, 0.0, w1, w1, 0.0, w1 * hi, hi, ())
    seg1 = CurveSegment(sid, 1, w1, w1 + w2, w2, w1 * hi, w1 * hi + w2 * lo, lo, ())
    return BenefitCurve(
        region_id=sid,
        points=[(0.0, 0.0), (w1, w1 * hi), (w1 + w2, w1 * hi + w2 * lo)],
        segments=[seg0, seg1],
    )


@settings(max_examples=200, deadline=None)
@given(
    budget=st.floats(min_value=100_000.0, max_value=20_000_000.0),
    alpha=st.sampled_from([0.0, 0.5, 1.0, 2.0]),
)
def test_b01_national_allocator_budget_conservation_and_bounds(budget: float, alpha: float) -> None:
    curves = {
        "S1": _curve("S1", 5_000_000.0, 0.0020, 5_000_000.0, 0.0010),
        "S2": _curve("S2", 5_000_000.0, 0.0019, 5_000_000.0, 0.0009),
        "S3": _curve("S3", 5_000_000.0, 0.0015, 5_000_000.0, 0.0008),
    }
    d_st = {"S1": 10_000.0, "S2": 10_000.0, "S3": 10_000.0}
    s0_st = {"S1": 4_000.0, "S2": 1_000.0, "S3": 500.0}
    pol = CFG.policy.model_copy(update={"state_max_share": 0.60, "state_min_budget_inr": 0.0})
    alloc = split_national(budget, curves, d_st, s0_st, pol, alpha_override=alpha)

    assert len(alloc) == 3
    assert sum(alloc.values()) <= budget + 1.0
    assert all(v >= -1e-6 for v in alloc.values())
    assert all(v <= 0.60 * budget + 1.0 for v in alloc.values())


def test_b02_alpha_fairness_increases_share_of_underserved_state() -> None:
    # Identical marginal returns & demands, but S_LOW starts with far lower Sigma_0
    curves = {
        "S_HIGH": _curve("S_HIGH", 5_000_000.0, 0.0020, 5_000_000.0, 0.0010),
        "S_LOW": _curve("S_LOW", 5_000_000.0, 0.0019, 5_000_000.0, 0.0009),
        "S_MID": _curve("S_MID", 5_000_000.0, 0.0018, 5_000_000.0, 0.0008),
    }
    d_st = {"S_HIGH": 10_000.0, "S_LOW": 30_000.0, "S_MID": 10_000.0}
    s0_st = {"S_HIGH": 7_000.0, "S_LOW": 500.0, "S_MID": 3_000.0}
    pol = CFG.policy.model_copy(update={"state_max_share": 0.90, "state_min_budget_inr": 0.0})

    alloc_0 = split_national(3_000_000.0, curves, d_st, s0_st, pol, alpha_override=0.0)
    alloc_1 = split_national(3_000_000.0, curves, d_st, s0_st, pol, alpha_override=1.0)
    alloc_2 = split_national(3_000_000.0, curves, d_st, s0_st, pol, alpha_override=2.0)

    assert alloc_1["S_LOW"] > alloc_0["S_LOW"]
    assert alloc_2["S_LOW"] >= alloc_1["S_LOW"] - 1e2


def test_b03_synth_national_plan_invariants_i1_to_i4() -> None:
    res = plan(budget_inr_cr=25.0, scenario="base", tier="SYNTH", cfg=CFG, max_cities_per_state=2)
    assert res.total_spend_inr <= res.requested_budget_inr + 1.0
    assert res.residual_unspent_inr >= 0.0
    assert all(res.invariants.values())
    assert len(res.state_summary) >= 3
    assert len(res.city_results) >= 3


def test_b04_full_india_36_state_real_plan_invariants_pareto_and_explain() -> None:
    res = plan(budget_inr_cr=250.0, scenario="base", tier="REAL", cfg=CFG, max_cities_per_state=2)
    assert len(res.state_summary) == 36
    assert all(res.invariants.values())
    assert res.total_spend_inr > 0.0
    assert res.total_spend_inr <= res.requested_budget_inr + 1.0
    assert (res.state_summary["allocated_budget_inr"] > 0.0).sum() >= 5

    # Check site explainability on an actually funded city
    funded_cid = next(
        cid for cid, r in res.city_results.items() if any(v > 0 for v in r.o.values())
    )
    inst_c = res.city_instances[funded_cid]
    res_c = res.city_results[funded_cid]
    open_site = next(i for i, v in res_c.o.items() if v > 0)
    exp = explain_site(inst_c, res_c, open_site)
    assert exp.is_open
    assert exp.site_cost_inr > 0.0
    assert exp.marginal_sigma_kwh >= 0.0
    assert exp.lp_dual_per_kwh >= 0.0

    # Check AUGMECON Pareto frontier monotonicity on XS instance
    xs_inst = make_instance("XS", seed=19, budget_frac=0.45, cfg=CFG)
    frontier = augmecon_pareto_sweep(xs_inst, n_points=4, time_limit_per_point_s=10.0, seed=19)
    assert len(frontier) >= 2
    assert frontier[-1].o1_sigma >= frontier[0].o1_sigma
    # Match unconstrained MILP at top of frontier
    milp_full = MILPPlacer(enforce_cov_floor=False, lexicographic_min_cost=True).solve(
        xs_inst, time_limit_s=10.0, seed=19
    )
    assert frontier[-1].o1_sigma == pytest.approx(milp_full.objective["O1_sigma"], rel=1e-3)
