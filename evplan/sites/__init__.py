"""Candidate site generation, real POI extraction, filtering, and dominance pruning (METHODOLOGY §5)."""

from evplan.sites.candidates import filter_candidates, generate_candidates, prune_dominated
from evplan.sites.real_candidates import build_or_load_real_candidates

__all__ = [
    "build_or_load_real_candidates",
    "filter_candidates",
    "generate_candidates",
    "prune_dominated",
]
