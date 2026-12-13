"""Algorithm router dispatching by instance size class from saved NB13 tournament results (P05 §5)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from evplan.placement.baselines import (
    PopProportionalPlacer,
    RandomFeasiblePlacer,
    ScoreAndRankPlacer,
)
from evplan.placement.greedy import GreedySwapPlacer, LazyGreedyPlacer
from evplan.placement.metaheuristics import (
    GeneticAlgorithmPlacer,
    PMedianPlacer,
    SimulatedAnnealingPlacer,
)
from evplan.placement.milp import LPRelaxationPlacer, MILPPlacer
from evplan.placement.models import PlacementInstance, PlacementResult, Placer


def classify_instance(inst: PlacementInstance) -> str:
    """Classify instance size (XS/S/M/L/XL) from candidate site count |I|."""
    n_cand = len(inst.candidates)
    if n_cand <= 20:
        return "XS"
    if n_cand <= 80:
        return "S"
    if n_cand <= 350:
        return "M"
    if n_cand <= 1200:
        return "L"
    return "XL"


def get_placer_by_name(name: str) -> Placer:
    """Instantiate a registered Placer by canonical algorithm ID."""
    registry: dict[str, type[Any] | Any] = {
        "A0a_random": RandomFeasiblePlacer,
        "A0b_pop_proportional": PopProportionalPlacer,
        "A0c_score_rank": ScoreAndRankPlacer,
        "A1_greedy": LazyGreedyPlacer,
        "A1b_greedy_swap": GreedySwapPlacer,
        "A2_milp": MILPPlacer,
        "A2b_lp_relax": LPRelaxationPlacer,
        "A3_sa": SimulatedAnnealingPlacer,
        "A4_ga": GeneticAlgorithmPlacer,
        "A5_pmedian": PMedianPlacer,
    }
    if name not in registry:
        raise KeyError(f"Unknown placer algorithm '{name}'. Available: {sorted(registry)}")
    cls = registry[name]
    return cls()  # type: ignore[no-any-return]


def default_winners_path() -> Path:
    """Canonical path to saved NB13 tournament winner routing table."""
    return Path(__file__).resolve().parents[2] / "experiments" / "results" / "NB13" / "winners.json"


def load_tournament_winners(winners_path: Path | str | None = None) -> dict[str, str]:
    """Read `{size_class: algorithm_name}` from saved NB13 tournament output (no hardcoding)."""
    path = Path(winners_path) if winners_path is not None else default_winners_path()
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "winners_by_class" in data:
            return {str(k): str(v) for k, v in data["winners_by_class"].items()}
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    return {}


def route(
    inst: PlacementInstance,
    *,
    winners_path: Path | str | None = None,
    time_limit_s: float | None = None,
    seed: int | None = None,
) -> PlacementResult:
    """Select and run the tournament-winning algorithm for `inst` size class."""
    size_cls = classify_instance(inst)
    winners = load_tournament_winners(winners_path)
    algo_name = winners.get(size_cls)
    if algo_name is None:
        # Operational fallback before NB13 winners.json exists
        algo_name = "A2_milp" if size_cls in {"XS", "S"} else "A1_greedy"

    placer = get_placer_by_name(algo_name)
    t_lim = float(
        time_limit_s
        if time_limit_s is not None
        else inst.cfg.solver.time_limits_s.get(size_cls, 60.0)
    )
    run_seed = int(seed if seed is not None else inst.params.seed)
    result = placer.solve(inst, time_limit_s=t_lim, seed=run_seed)
    result.extra["routed_algorithm"] = algo_name
    result.extra["size_class"] = size_cls
    return result
