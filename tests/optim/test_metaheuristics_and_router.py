"""O-05, O-07: Metaheuristics determinism (I10), planted-truth recovery, p-median, and tournament router."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from evplan.config import load_config
from evplan.placement import (
    GeneticAlgorithmPlacer,
    MILPPlacer,
    PMedianPlacer,
    SimulatedAnnealingPlacer,
    classify_instance,
    route,
)
from evplan.synth import make_instance

CFG = load_config()


def test_o05_seed_determinism_for_sa_and_ga() -> None:
    inst = make_instance("XS", seed=123, budget_frac=0.35, cfg=CFG)
    sa = SimulatedAnnealingPlacer(iterations=60, warm_start=False)
    r1 = sa.solve(inst, time_limit_s=15.0, seed=7)
    r2 = sa.solve(inst, time_limit_s=15.0, seed=7)
    assert r1.n == r2.n
    assert r1.spend == pytest.approx(r2.spend)
    assert r1.objective["O1_sigma"] == pytest.approx(r2.objective["O1_sigma"])

    ga = GeneticAlgorithmPlacer(pop_size=12, n_gen=6)
    g1 = ga.solve(inst, time_limit_s=15.0, seed=11)
    g2 = ga.solve(inst, time_limit_s=15.0, seed=11)
    assert g1.n == g2.n
    assert g1.spend == pytest.approx(g2.spend)
    assert g1.objective["O1_sigma"] == pytest.approx(g2.objective["O1_sigma"])


def test_o07_planted_recovery_and_pmedian_and_router(tmp_path: Path) -> None:
    inst = make_instance("XS", seed=20261212, layout="monocentric", budget_frac=0.45, cfg=CFG)
    milp_res = MILPPlacer(enforce_cov_floor=False).solve(inst, time_limit_s=20.0, seed=42)
    sa_res = SimulatedAnnealingPlacer(iterations=80, warm_start=True).solve(
        inst, time_limit_s=15.0, seed=42
    )
    pmed_res = PMedianPlacer().solve(inst, time_limit_s=15.0, seed=42)

    assert not sa_res.extra["violations"]
    assert not pmed_res.extra["violations"]
    # Warm-started SA should recover >= 90% of MILP O1 on Easy XS instance
    assert sa_res.objective["O1_sigma"] >= 0.90 * milp_res.objective["O1_sigma"]

    winners_file = tmp_path / "winners.json"
    winners_file.write_text(
        json.dumps({"winners_by_class": {"XS": "A2_milp", "S": "A1_greedy", "M": "A1_greedy"}}),
        encoding="utf-8",
    )
    assert classify_instance(inst) == "XS"
    routed = route(inst, winners_path=winners_file, time_limit_s=15.0, seed=42)
    assert routed.extra["routed_algorithm"] == "A2_milp"
    assert np.isfinite(routed.objective["O1_sigma"])
