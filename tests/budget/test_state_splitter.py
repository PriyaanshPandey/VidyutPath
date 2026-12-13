"""M-04 & B-01: State-to-city slope-merge splitter vs independent LP oracle & semi-continuous floors."""

from __future__ import annotations

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy.optimize import linprog

from evplan.alloc_city import BenefitCurve, CurveSegment, merge_city_curves, split_state


def _make_concave_curve(
    region_id: str, widths: list[float], raw_slopes: list[float]
) -> BenefitCurve:
    slopes = sorted([max(1e-6, float(s)) for s in raw_slopes], reverse=True)
    segs: list[CurveSegment] = []
    pts: list[tuple[float, float]] = [(0.0, 0.0)]
    cum_b = 0.0
    cum_g = 0.0
    for idx, (w, sl) in enumerate(zip(widths, slopes, strict=False)):
        wf = max(100.0, float(w))
        dg = wf * sl
        segs.append(
            CurveSegment(
                region_id=region_id,
                seg_idx=idx,
                b_start=cum_b,
                b_end=cum_b + wf,
                width=wf,
                gain_start=cum_g,
                gain_end=cum_g + dg,
                slope=sl,
                increment_ids=(),
            )
        )
        cum_b += wf
        cum_g += dg
        pts.append((cum_b, cum_g))
    return BenefitCurve(region_id=region_id, points=pts, segments=segs)


@settings(max_examples=200, deadline=None)
@given(
    budget=st.floats(min_value=0.0, max_value=25_000_000.0),
    w1=st.lists(st.floats(min_value=200_000.0, max_value=3_000_000.0), min_size=3, max_size=5),
    s1=st.lists(st.floats(min_value=0.0001, max_value=0.01), min_size=3, max_size=5),
    w2=st.lists(st.floats(min_value=200_000.0, max_value=3_000_000.0), min_size=3, max_size=5),
    s2=st.lists(st.floats(min_value=0.0001, max_value=0.01), min_size=3, max_size=5),
)
def test_m04_slope_merge_matches_independent_lp_oracle(
    budget: float,
    w1: list[float],
    s1: list[float],
    w2: list[float],
    s2: list[float],
) -> None:
    k1 = min(len(w1), len(s1))
    k2 = min(len(w2), len(s2))
    curves = {
        "C1": _make_concave_curve("C1", w1[:k1], s1[:k1]),
        "C2": _make_concave_curve("C2", w2[:k2], s2[:k2]),
    }
    alloc = split_state(budget, curves)
    total_alloc = sum(alloc.values())
    assert total_alloc <= budget + 1e-3
    assert all(v >= -1e-9 for v in alloc.values())

    obj_split = sum(curves[cid].eval_at(b_val) for cid, b_val in alloc.items())

    # Independent continuous LP oracle over piecewise linear segments
    seg_slopes = []
    seg_bounds = []
    for cid in ["C1", "C2"]:
        for seg in curves[cid].segments:
            seg_slopes.append(-seg.slope)
            seg_bounds.append((0.0, seg.width))
    lp_res = linprog(
        c=np.array(seg_slopes),
        A_ub=np.ones((1, len(seg_slopes))),
        b_ub=np.array([budget]),
        bounds=seg_bounds,
        method="highs",
    )
    assert lp_res.success
    obj_lp = float(-lp_res.fun)
    assert obj_split == pytest.approx(obj_lp, rel=1e-6, abs=1e-4)


def test_split_state_with_semi_continuous_floors_and_merge() -> None:
    c1 = _make_concave_curve("C1", [1_000_000.0, 1_000_000.0], [0.005, 0.002])
    c2 = _make_concave_curve("C2", [1_000_000.0, 1_000_000.0], [0.004, 0.001])
    alloc = split_state(
        1_200_000.0,
        {"C1": c1, "C2": c2},
        city_floors={"C1": 800_000.0, "C2": 800_000.0},
    )
    assert sum(alloc.values()) <= 1_200_000.0 + 1e-3
    # Only one city can clear the 800k semi-continuous floor under 1.2M budget
    assert alloc["C1"] >= 800_000.0 - 1e-3
    assert alloc["C2"] == pytest.approx(0.0, abs=1e-3)

    merged = merge_city_curves({"C1": c1, "C2": c2}, "S_TEST")
    assert merged.eval_at(1_200_000.0) == pytest.approx(5800.0, abs=1.0)
