"""Site placement solvers (A0-A6), shared evaluator, and tournament router (METHODOLOGY §7, OPTIMISATION_SPECIFICATION)."""

from evplan.placement.baselines import (
    PopProportionalPlacer,
    RandomFeasiblePlacer,
    ScoreAndRankPlacer,
)
from evplan.placement.evaluate import (
    evaluate,
    solve_joint_flow_lp,
    solve_joint_flow_with_residual,
)
from evplan.placement.greedy import GreedySwapPlacer, LazyGreedyPlacer
from evplan.placement.metaheuristics import (
    GeneticAlgorithmPlacer,
    PMedianPlacer,
    SimulatedAnnealingPlacer,
)
from evplan.placement.milp import (
    LPRelaxationPlacer,
    MILPPlacer,
    brute_force_xs_oracle,
    solve_ortools_crosscheck,
)
from evplan.placement.models import (
    Increment,
    PlacementInstance,
    PlacementParams,
    PlacementResult,
    Placer,
)
from evplan.placement.pareto import ParetoPoint, augmecon_pareto_sweep
from evplan.placement.router import (
    classify_instance,
    get_placer_by_name,
    load_tournament_winners,
    route,
)

__all__ = [
    "GeneticAlgorithmPlacer",
    "GreedySwapPlacer",
    "Increment",
    "LPRelaxationPlacer",
    "LazyGreedyPlacer",
    "MILPPlacer",
    "PMedianPlacer",
    "ParetoPoint",
    "PlacementInstance",
    "PlacementParams",
    "PlacementResult",
    "Placer",
    "PopProportionalPlacer",
    "RandomFeasiblePlacer",
    "ScoreAndRankPlacer",
    "SimulatedAnnealingPlacer",
    "augmecon_pareto_sweep",
    "brute_force_xs_oracle",
    "classify_instance",
    "evaluate",
    "get_placer_by_name",
    "load_tournament_winners",
    "route",
    "solve_joint_flow_lp",
    "solve_joint_flow_with_residual",
    "solve_ortools_crosscheck",
]
