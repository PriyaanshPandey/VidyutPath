"""State-to-city budget splitter via exact slope-merge & semi-continuous MILP (METHODOLOGY §6.2)."""

from __future__ import annotations

import numpy as np
from scipy import sparse
from scipy.optimize import Bounds, LinearConstraint, milp

from evplan.alloc_city.curves import BenefitCurve, CurveSegment, check_concave
from evplan.exceptions import InvariantViolation, SolverError


def merge_city_curves(
    curves: dict[str, BenefitCurve],
    state_id: str,
    *,
    state_budget_cap: float | None = None,
) -> BenefitCurve:
    """Aggregate city-level concave benefit curves into a state-level concave curve F_s(B_s).

    Merges all piecewise-linear segments in descending order of marginal gain per INR.
    """
    all_segs: list[tuple[float, float]] = []
    for cname in sorted(curves):
        curve = curves[cname]
        if not check_concave(curve):
            raise InvariantViolation(f"Non-concave city benefit curve for '{cname}'")
        for seg in curve.segments:
            if seg.width > 0.0 and seg.slope > 0.0:
                all_segs.append((float(seg.slope), float(seg.width)))

    if not all_segs or (state_budget_cap is not None and state_budget_cap <= 0.0):
        return BenefitCurve(region_id=state_id, points=[(0.0, 0.0)], segments=[])

    all_segs.sort(key=lambda x: -x[0])

    # Coalesce near-identical slopes to keep national epigraph matrices compact
    merged: list[tuple[float, float]] = []
    for slope, width in all_segs:
        if state_budget_cap is not None:
            used_b = sum(w for _, w in merged)
            rem = max(0.0, float(state_budget_cap) - used_b)
            if rem <= 1e-6:
                break
            width = min(width, rem)
        if merged and abs(merged[-1][0] - slope) <= 1e-12 * max(1.0, abs(slope)):
            prev_s, prev_w = merged[-1]
            merged[-1] = (prev_s, prev_w + width)
        else:
            merged.append((slope, width))

    pts: list[tuple[float, float]] = [(0.0, 0.0)]
    segs_out: list[CurveSegment] = []
    cum_b = 0.0
    cum_g = 0.0
    for idx, (slope, width) in enumerate(merged):
        b_next = cum_b + width
        g_next = cum_g + slope * width
        segs_out.append(
            CurveSegment(
                region_id=state_id,
                seg_idx=idx,
                b_start=cum_b,
                b_end=b_next,
                width=width,
                gain_start=cum_g,
                gain_end=g_next,
                slope=slope,
                increment_ids=(),
                unit_mix={},
            )
        )
        cum_b = b_next
        cum_g = g_next
        pts.append((cum_b, cum_g))

    return BenefitCurve(region_id=state_id, points=pts, segments=segs_out)


def _split_state_slope_merge(
    state_budget_inr: float,
    curves: dict[str, BenefitCurve],
    caps: dict[str, float],
) -> dict[str, float]:
    alloc = dict.fromkeys(curves, 0.0)
    entries: list[tuple[float, str, float]] = []
    for cname in sorted(curves):
        curve = curves[cname]
        rem_cap = max(0.0, caps[cname])
        for seg in curve.segments:
            if rem_cap <= 1e-9:
                break
            w = min(float(seg.width), rem_cap)
            if w > 1e-9 and seg.slope > 0.0:
                entries.append((float(seg.slope), cname, w))
                rem_cap -= w

    # Deterministic descending slope sort (tie-break by city id)
    entries.sort(key=lambda x: (-x[0], x[1]))

    rem_budget = float(state_budget_inr)
    for _, cname, w in entries:
        if rem_budget <= 1e-9:
            break
        take = min(w, rem_budget)
        alloc[cname] += take
        rem_budget -= take
    return alloc


def _split_state_with_floors(
    state_budget_inr: float,
    curves: dict[str, BenefitCurve],
    floors: dict[str, float],
    caps: dict[str, float],
) -> dict[str, float]:
    city_names = sorted(curves)
    seg_meta: list[tuple[int, float, float]] = []  # (city_idx, slope, width)
    for c_idx, cname in enumerate(city_names):
        rem_cap = max(0.0, caps[cname])
        for seg in curves[cname].segments:
            if rem_cap <= 1e-9:
                break
            w = min(float(seg.width), rem_cap)
            if w > 1e-9 and seg.slope > 0.0:
                seg_meta.append((c_idx, float(seg.slope), w))
                rem_cap -= w

    n_c = len(city_names)
    n_seg = len(seg_meta)
    if n_seg == 0:
        return dict.fromkeys(city_names, 0.0)

    # Variables: [w_0..w_{n_seg-1}, z_0..z_{n_c-1}]
    n_vars = n_seg + n_c
    c_obj = np.zeros(n_vars, dtype=float)
    lb = np.zeros(n_vars, dtype=float)
    ub = np.zeros(n_vars, dtype=float)
    integrality = np.zeros(n_vars, dtype=int)

    for m, (_, slope, width) in enumerate(seg_meta):
        c_obj[m] = -(slope + 1e-12)
        ub[m] = width
    for c_idx, cname in enumerate(city_names):
        integrality[n_seg + c_idx] = 1
        ub[n_seg + c_idx] = 1.0 if caps[cname] >= floors[cname] - 1e-6 else 0.0

    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []
    c_lb: list[float] = []
    c_ub: list[float] = []

    # Budget cap row 0: sum_m w_m <= state_budget_inr
    for m in range(n_seg):
        rows.append(0)
        cols.append(m)
        vals.append(1.0)
    c_lb.append(-np.inf)
    c_ub.append(float(state_budget_inr))

    row_id = 1
    segs_by_city: list[list[int]] = [[] for _ in range(n_c)]
    for m, (c_idx, _, _) in enumerate(seg_meta):
        segs_by_city[c_idx].append(m)

    for c_idx, cname in enumerate(city_names):
        ms = segs_by_city[c_idx]
        cap_c = max(0.0, float(caps[cname]))
        fl_c = max(0.0, float(floors[cname]))
        # sum w - cap_c * z <= 0
        for m in ms:
            rows.append(row_id)
            cols.append(m)
            vals.append(1.0)
        rows.append(row_id)
        cols.append(n_seg + c_idx)
        vals.append(-cap_c)
        c_lb.append(-np.inf)
        c_ub.append(0.0)
        row_id += 1

        if fl_c > 0.0:
            # sum w - fl_c * z >= 0
            for m in ms:
                rows.append(row_id)
                cols.append(m)
                vals.append(1.0)
            rows.append(row_id)
            cols.append(n_seg + c_idx)
            vals.append(-fl_c)
            c_lb.append(0.0)
            c_ub.append(np.inf)
            row_id += 1

    mat = sparse.csc_matrix((vals, (rows, cols)), shape=(row_id, n_vars), dtype=float)
    res = milp(
        c=c_obj,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(mat, c_lb, c_ub),
    )
    if not res.success:
        raise SolverError(f"State-to-city floor MILP failed: {res.message}")

    x = np.maximum(np.asarray(res.x, dtype=float), 0.0)
    alloc = dict.fromkeys(city_names, 0.0)
    for m, (c_idx, _, _) in enumerate(seg_meta):
        alloc[city_names[c_idx]] += float(x[m])
    return alloc


def split_state(
    state_budget_inr: float,
    curves: dict[str, BenefitCurve],
    *,
    city_floors: dict[str, float] | None = None,
    city_caps: dict[str, float] | None = None,
) -> dict[str, float]:
    """Optimally distribute state budget across cities via concave benefit curves (METHODOLOGY §6.2).

    Uses exact slope-merge when semi-continuous floors are inactive, and HiGHS MILP otherwise.
    """
    if state_budget_inr < -1e-6:
        raise InvariantViolation(f"Negative state budget passed to split_state: {state_budget_inr}")
    if not curves or state_budget_inr <= 0.0:
        return dict.fromkeys(curves, 0.0)

    floors: dict[str, float] = {}
    caps: dict[str, float] = {}
    for cname, curve in curves.items():
        if not check_concave(curve):
            raise InvariantViolation(f"City benefit curve '{cname}' is not concave")
        floors[cname] = max(0.0, float(city_floors.get(cname, 0.0) if city_floors else 0.0))
        raw_cap = float(city_caps.get(cname, np.inf) if city_caps else np.inf)
        caps[cname] = min(raw_cap, float(curve.max_budget))

    if any(v > 0.0 for v in floors.values()):
        return _split_state_with_floors(float(state_budget_inr), curves, floors, caps)
    return _split_state_slope_merge(float(state_budget_inr), curves, caps)
