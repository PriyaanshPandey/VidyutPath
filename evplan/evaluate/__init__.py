"""Evaluation, site explainability, and spatial equity metrics (METHODOLOGY §8, §12)."""

from evplan.evaluate.explain import AlternativeSite, SiteExplanation, explain_site
from evplan.evaluate.fairness import (
    atkinson,
    bottom_decile_acc,
    fairness_report,
    gini,
    lorenz_curve,
    underserved_share,
    urban_rural_gap,
)

__all__ = [
    "AlternativeSite",
    "SiteExplanation",
    "atkinson",
    "bottom_decile_acc",
    "explain_site",
    "fairness_report",
    "gini",
    "lorenz_curve",
    "underserved_share",
    "urban_rural_gap",
]
