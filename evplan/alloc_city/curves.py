"""Benefit curves (upper concave envelope over greedy traces) (METHODOLOGY §6.1, OPTIMISATION_SPECIFICATION §3.2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from evplan.placement.models import Increment


@dataclass(frozen=True)
class CurveSegment:
    """Single linear segment of an upper concave benefit curve."""

    region_id: str
    seg_idx: int
    b_start: float
    b_end: float
    width: float
    gain_start: float
    gain_end: float
    slope: float
    increment_ids: tuple[int, ...]
    unit_mix: dict[str, int] = field(default_factory=dict)


@dataclass
class BenefitCurve:
    """Piecewise-linear concave spend -> gain curve with retained increment metadata."""

    region_id: str
    points: list[tuple[float, float]]
    segments: list[CurveSegment]

    @property
    def max_budget(self) -> float:
        return self.points[-1][0] if self.points else 0.0

    @property
    def max_gain(self) -> float:
        return self.points[-1][1] if self.points else 0.0

    def eval_at(self, budget: float) -> float:
        """Evaluate piecewise-linear concave benefit curve F_c(b) at budget `b >= 0`."""
        b = max(0.0, float(budget))
        if not self.points:
            return 0.0
        if b >= self.points[-1][0]:
            return float(self.points[-1][1])
        for seg in self.segments:
            if seg.b_start <= b <= seg.b_end + 1e-9:
                return float(seg.gain_start + seg.slope * (b - seg.b_start))
        return float(self.points[-1][1])


def benefit_curve(
    trace: list[Increment],
    *,
    region_id: str = "city",
) -> BenefitCurve:
    """Build upper concave envelope from a greedy `trace` (OPTIMISATION_SPECIFICATION §3.2).

    Slopes are strictly non-increasing; segments retain spanned `increment_ids` and unit mixes.
    """
    if not trace:
        return BenefitCurve(region_id=region_id, points=[(0.0, 0.0)], segments=[])

    # Cumulative (cost, gain) points starting at (0, 0)
    raw_pts: list[tuple[float, float, int | None, Increment | None]] = [(0.0, 0.0, None, None)]
    cum_b = 0.0
    cum_g = 0.0
    for inc in trace:
        if inc.delta_cost_inr <= 0.0 or inc.delta_sigma <= 0.0:
            continue
        cum_b += float(inc.delta_cost_inr)
        cum_g += float(inc.delta_sigma)
        raw_pts.append((cum_b, cum_g, inc.inc_id, inc))

    if len(raw_pts) <= 1:
        return BenefitCurve(region_id=region_id, points=[(0.0, 0.0)], segments=[])

    # Upper hull via monotone chain (slopes non-increasing)
    hull: list[int] = []
    for idx, (bx, gx, _, _) in enumerate(raw_pts):
        while len(hull) >= 2:
            i1, i2 = hull[-2], hull[-1]
            b1, g1, _, _ = raw_pts[i1]
            b2, g2, _, _ = raw_pts[i2]
            # Remove middle point i2 if slope(i1->i2) <= slope(i2->idx) (concave check)
            slope_12 = (g2 - g1) / max(1e-9, b2 - b1)
            slope_23 = (gx - g2) / max(1e-9, bx - b2)
            if slope_12 <= slope_23 + 1e-12:
                hull.pop()
            else:
                break
        hull.append(idx)

    pts_env = [(raw_pts[i][0], raw_pts[i][1]) for i in hull]
    segments: list[CurveSegment] = []
    for s_idx in range(len(hull) - 1):
        i_start, i_end = hull[s_idx], hull[s_idx + 1]
        b0, g0, _, _ = raw_pts[i_start]
        b1, g1, _, _ = raw_pts[i_end]
        width = max(1e-9, b1 - b0)
        slope = (g1 - g0) / width
        spanned_list: list[int] = []
        mix: dict[str, int] = {}
        for k in range(i_start + 1, i_end + 1):
            inc_id_val = raw_pts[k][2]
            if inc_id_val is not None:
                spanned_list.append(inc_id_val)
            inc_obj = raw_pts[k][3]
            if inc_obj is not None:
                mix[inc_obj.charger_type] = mix.get(inc_obj.charger_type, 0) + inc_obj.add_units
        spanned = tuple(spanned_list)
        segments.append(
            CurveSegment(
                region_id=region_id,
                seg_idx=s_idx,
                b_start=float(b0),
                b_end=float(b1),
                width=float(width),
                gain_start=float(g0),
                gain_end=float(g1),
                slope=float(slope),
                increment_ids=spanned,
                unit_mix=mix,
            )
        )

    return BenefitCurve(region_id=region_id, points=pts_env, segments=segments)


def surrogate_curve(
    unmet_demand_kwh_day: float,
    cheapest_inr_per_kwh: float,
    *,
    region_id: str = "city",
) -> BenefitCurve:
    """Linear-capped surrogate curve for cities lacking spatial data (METHODOLOGY §6.1)."""
    u_c = max(0.0, float(unmet_demand_kwh_day))
    gamma = max(1.0, float(cheapest_inr_per_kwh))
    if u_c <= 0.0:
        return BenefitCurve(region_id=region_id, points=[(0.0, 0.0)], segments=[])
    b_sat = u_c * gamma
    seg = CurveSegment(
        region_id=region_id,
        seg_idx=0,
        b_start=0.0,
        b_end=b_sat,
        width=b_sat,
        gain_start=0.0,
        gain_end=u_c,
        slope=1.0 / gamma,
        increment_ids=(),
        unit_mix={},
    )
    return BenefitCurve(region_id=region_id, points=[(0.0, 0.0), (b_sat, u_c)], segments=[seg])


def check_concave(curve: BenefitCurve) -> bool:
    """Return True if segment slopes are positive and non-increasing."""
    if len(curve.segments) <= 1:
        return True
    slopes = np.array([s.slope for s in curve.segments], dtype=float)
    return bool(np.all(np.diff(slopes) <= 1e-9) and np.all(slopes >= -1e-9))


__all__: list[Any] = [
    "BenefitCurve",
    "CurveSegment",
    "benefit_curve",
    "check_concave",
    "surrogate_curve",
]
