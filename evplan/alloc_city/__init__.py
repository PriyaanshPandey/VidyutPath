"""City benefit curves and slope-merge state-to-city budget allocation (METHODOLOGY §6.1, §6.2)."""

from evplan.alloc_city.curves import (
    BenefitCurve,
    CurveSegment,
    benefit_curve,
    check_concave,
    surrogate_curve,
)
from evplan.alloc_city.splitter import merge_city_curves, split_state

__all__ = [
    "BenefitCurve",
    "CurveSegment",
    "benefit_curve",
    "check_concave",
    "merge_city_curves",
    "split_state",
    "surrogate_curve",
]
