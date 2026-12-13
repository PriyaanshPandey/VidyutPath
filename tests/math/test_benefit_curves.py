"""M-03: Upper concave envelope benefit curve property tests (METHODOLOGY §6.1, TESTING.md)."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from evplan.alloc_city import benefit_curve, check_concave, surrogate_curve
from evplan.placement import Increment


@given(
    costs=st.lists(st.floats(min_value=1e4, max_value=5e6), min_size=1, max_size=20),
    gains=st.lists(st.floats(min_value=1.0, max_value=500.0), min_size=1, max_size=20),
)
def test_m03_benefit_curve_concavity_and_decreasing_slopes(
    costs: list[float], gains: list[float]
) -> None:
    k = min(len(costs), len(gains))
    trace = [
        Increment(
            inc_id=i,
            site_idx=i,
            site_id=f"S_{i}",
            charger_type="DC_30",
            add_units=1,
            grid_tier=1,
            delta_cost_inr=costs[i],
            delta_sigma=gains[i],
            delta_cov_pop=0.05,
        )
        for i in range(k)
    ]
    curve = benefit_curve(trace, region_id="C_TEST")
    assert check_concave(curve)
    assert curve.eval_at(0.0) == 0.0
    assert curve.eval_at(curve.max_budget) >= 0.0


def test_surrogate_curve_properties() -> None:
    sc = surrogate_curve(1000.0, 5000.0, region_id="C_SURR")
    assert check_concave(sc)
    assert sc.eval_at(2_500_000.0) == 500.0
    assert sc.eval_at(10_000_000.0) == 1000.0
