"""Coverage, capacity-aware E2SFCA accessibility, effective service flow LP, and gap vectors (METHODOLOGY §4)."""

from evplan.gap.access import compute_coverage, compute_coverage_from_tau, compute_e2sfca
from evplan.gap.flow import FlowResult, effective_service, gap_vector, requirement

__all__ = [
    "FlowResult",
    "compute_coverage",
    "compute_coverage_from_tau",
    "compute_e2sfca",
    "effective_service",
    "gap_vector",
    "requirement",
]
