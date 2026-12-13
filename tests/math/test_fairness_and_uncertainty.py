"""F-01, F-02, U-10: Weighted Gini/Atkinson/Lorenz fairness axioms & LHS/SAA+CVaR tests."""

from __future__ import annotations

import numpy as np
import pytest

from evplan.config import load_config
from evplan.evaluate import (
    atkinson,
    bottom_decile_acc,
    fairness_report,
    gini,
    lorenz_curve,
    underserved_share,
    urban_rural_gap,
)
from evplan.placement import LazyGreedyPlacer
from evplan.robust import (
    lhs_draws,
    minimax_regret_selection,
    missing_data_masking_test,
    propagate_uncertainty,
    solve_saa_cvar,
)
from evplan.synth import make_instance

CFG = load_config()


def test_f01_f02_fairness_axioms_scale_invariance_and_pigou_dalton() -> None:
    equal = np.array([10.0, 10.0, 10.0, 10.0])
    assert gini(equal) == pytest.approx(0.0, abs=1e-9)
    assert atkinson(equal, epsilon=0.5) == pytest.approx(0.0, abs=1e-9)
    assert atkinson(equal, epsilon=1.0) == pytest.approx(0.0, abs=1e-9)

    unequal = np.array([2.0, 6.0, 12.0, 20.0])
    assert gini(unequal * 5.0) == pytest.approx(gini(unequal), abs=1e-6)
    assert atkinson(unequal * 5.0, epsilon=0.5) == pytest.approx(
        atkinson(unequal, epsilon=0.5), abs=1e-6
    )

    # Pigou-Dalton transfer from rich to poor strictly reduces Gini and Atkinson
    transferred = np.array([4.0, 6.0, 12.0, 18.0])
    assert gini(transferred) < gini(unequal)
    assert atkinson(transferred, epsilon=0.5) < atkinson(unequal, epsilon=0.5)

    lx, ly = lorenz_curve(unequal)
    assert lx[0] == 0.0 and ly[0] == 0.0 and lx[-1] == 1.0 and ly[-1] == 1.0
    assert bottom_decile_acc(unequal) == pytest.approx(2.0, abs=1e-6)
    assert underserved_share(np.array([0.2, 0.4, 0.7, 0.9]), threshold=0.5) == pytest.approx(0.5)
    gap = urban_rural_gap(
        np.array([0.8, 0.9, 0.3, 0.4]), np.array(["urban", "urban", "rural", "rural"])
    )
    assert gap["urban_minus_rural"] == pytest.approx(0.5, abs=1e-6)
    rep = fairness_report(unequal, region_groups=np.array(["urban", "urban", "rural", "rural"]))
    assert "gini" in rep and "atkinson" in rep


def test_u10_lhs_uncertainty_propagation_saa_cvar_and_masking() -> None:
    draws = lhs_draws(40, seed=11, cfg=CFG)
    assert len(draws) == 40
    assert (
        (draws[["daily_km_mult", "kwh_per_km_mult", "site_cost_mult", "grid_cost_mult"]] > 0)
        .all()
        .all()
    )

    inst = make_instance("XS", seed=12, budget_frac=0.35, cfg=CFG)
    res = LazyGreedyPlacer().solve(inst, time_limit_s=10.0, seed=12)
    unc = propagate_uncertainty(inst, res, CFG, n_draws=30, seed=12)
    for key in ("demand_kwh_day", "spend_inr", "O1_sigma"):
        b = unc[key]
        assert b.p10 <= b.p50 <= b.p90

    # SAA+CVaR vs minimax regret on 3 policies across 5 scenarios
    o1_mat = np.array(
        [
            [100.0, 100.0, 95.0, 90.0, 90.0],  # safe robust policy
            [130.0, 130.0, 80.0, 20.0, 10.0],  # risky peaky policy
            [105.0, 102.0, 96.0, 88.0, 85.0],
        ]
    )
    cvar_res = solve_saa_cvar(o1_mat, ["Safe", "Risky", "Balanced"], beta=0.80, lambda_r=0.80)
    assert cvar_res.chosen_name in {"Safe", "Balanced"}
    _, reg_name, max_reg = minimax_regret_selection(o1_mat, ["Safe", "Risky", "Balanced"])
    assert reg_name in {"Safe", "Balanced", "Risky"} and max_reg >= 0.0

    mask_df = missing_data_masking_test(inst, mask_fractions=(0.25,), seed=12)
    assert len(mask_df) == 2
