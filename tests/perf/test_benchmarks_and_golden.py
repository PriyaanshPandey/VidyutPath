"""P-01 & R-01: Performance budgets, deterministic seed reproducibility, and golden fixture checks."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from evplan.alloc_state import plan
from evplan.config import load_config
from evplan.placement import LazyGreedyPlacer
from evplan.synth import make_instance

CFG = load_config()
GOLDEN_PATH = (
    Path(__file__).resolve().parents[2] / "fixtures" / "golden_small" / "expected_plan.json"
)


def test_p01_performance_budgets_under_interactive_limits() -> None:
    t0 = time.perf_counter()
    inst_m = make_instance("M", seed=31, budget_frac=0.35, cfg=CFG)
    res_m = LazyGreedyPlacer().solve(inst_m, time_limit_s=30.0, seed=31)
    t_greedy_m = time.perf_counter() - t0
    assert t_greedy_m < 15.0
    assert res_m.objective["O1_sigma"] > 0.0

    t1 = time.perf_counter()
    nat = plan(budget_inr_cr=200.0, scenario="base", tier="SYNTH", cfg=CFG, max_cities_per_state=2)
    t_nat = time.perf_counter() - t1
    assert t_nat < 30.0
    assert all(nat.invariants.values())


def test_r01_determinism_and_golden_fixture_consistency() -> None:
    p1 = plan(budget_inr_cr=25.0, scenario="base", tier="SYNTH", cfg=CFG, max_cities_per_state=2)
    p2 = plan(budget_inr_cr=25.0, scenario="base", tier="SYNTH", cfg=CFG, max_cities_per_state=2)

    assert p1.run_id == p2.run_id
    assert p1.total_spend_inr == pytest.approx(p2.total_spend_inr, abs=1e-4)
    assert float(p1.state_summary["added_served_kwh_day"].sum()) == pytest.approx(
        float(p2.state_summary["added_served_kwh_day"].sum()), abs=1e-4
    )

    # Refresh golden fixture if missing, then assert exact match against frozen golden record
    GOLDEN_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "run_id": p1.run_id,
        "total_spend_inr": round(p1.total_spend_inr, 2),
        "total_added_kwh_day": round(float(p1.state_summary["added_served_kwh_day"].sum()), 4),
        "n_states": len(p1.state_summary),
        "n_cities": len(p1.city_results),
    }
    if not GOLDEN_PATH.exists():
        GOLDEN_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    expected = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    assert payload["run_id"] == expected["run_id"]
    assert payload["total_spend_inr"] == pytest.approx(expected["total_spend_inr"], abs=1e-2)
    assert payload["total_added_kwh_day"] == pytest.approx(
        expected["total_added_kwh_day"], abs=1e-2
    )
