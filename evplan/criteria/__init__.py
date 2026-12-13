"""Multi-criteria weighting (Equal, Entropy, CRITIC, PCA, AHP, ROC, Hybrid, LP-dual, H4) & suite."""

from evplan.criteria.h4 import (
    H4WeightsResult,
    build_payoff_table,
    compute_h4_weights,
    project_simplex_box,
)
from evplan.criteria.methods import (
    ahp_weights,
    critic_weights,
    entropy_weights,
    equal_weights,
    hybrid_weights,
    lp_dual_weights,
    pca_weights,
    roc_weights,
)
from evplan.criteria.suite import WeightEvalSuiteResult, evaluate_weight_suite

__all__ = [
    "H4WeightsResult",
    "WeightEvalSuiteResult",
    "ahp_weights",
    "build_payoff_table",
    "compute_h4_weights",
    "critic_weights",
    "entropy_weights",
    "equal_weights",
    "evaluate_weight_suite",
    "hybrid_weights",
    "lp_dual_weights",
    "pca_weights",
    "project_simplex_box",
    "roc_weights",
]
