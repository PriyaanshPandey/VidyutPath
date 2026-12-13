"""W-01..W-05: Weighting methods, H4 four-stage pipeline, simplex-box projection & suite checks."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from evplan.config import load_config
from evplan.criteria import (
    ahp_weights,
    compute_h4_weights,
    critic_weights,
    entropy_weights,
    equal_weights,
    evaluate_weight_suite,
    hybrid_weights,
    lp_dual_weights,
    pca_weights,
    project_simplex_box,
    roc_weights,
)

CFG = load_config()


def _synthetic_feature_tables(seed: int = 42) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    criteria = list(CFG.weights.criteria_order)
    tables: dict[str, pd.DataFrame] = {}
    for setting in CFG.weights.ranks_by_setting:
        x = rng.uniform(0.1, 1.0, size=(30, len(criteria)))
        # Create realistic trade-off correlation across columns
        x[:, 1] = 0.7 * x[:, 0] + 0.3 * rng.uniform(0.0, 1.0, size=30)
        tables[setting] = pd.DataFrame(x, columns=criteria)
    return tables


def test_w01_all_weighting_methods_valid_simplex_and_ahp_cr() -> None:
    tables = _synthetic_feature_tables()
    criteria = list(CFG.weights.criteria_order)
    df = tables["urban"]
    ranks = CFG.weights.ranks_by_setting["urban"]

    for w in [
        equal_weights(criteria),
        roc_weights(ranks, criteria),
        entropy_weights(df, criteria),
        critic_weights(df, criteria),
        pca_weights(df, criteria),
        hybrid_weights(df, ranks, criteria, lam=0.5),
        lp_dual_weights(df, df[criteria[0]].to_numpy() * 2.0, criteria),
    ]:
        assert set(w.keys()) == set(criteria)
        assert sum(w.values()) == pytest.approx(1.0, abs=1e-6)
        assert all(v >= 0.0 for v in w.values())

    # Consistent AHP matrix (CR == 0) from ratio vector
    prior = np.array([float(len(criteria) + 1 - ranks[c]) for c in criteria], dtype=float)
    pw = prior[:, None] / prior[None, :]
    w_ahp, cr = ahp_weights(pw, criteria, strict=True)
    assert cr < 0.01
    assert sum(w_ahp.values()) == pytest.approx(1.0, abs=1e-6)


def test_w02_h4_projection_respects_simplex_and_box_bounds() -> None:
    tables = _synthetic_feature_tables()
    for setting in CFG.weights.ranks_by_setting:
        res = compute_h4_weights(tables, setting, CFG)
        assert sum(res.w_final.values()) == pytest.approx(1.0, abs=1e-6)
        for c in res.criteria:
            assert res.lower_bounds[c] - 1e-6 <= res.w_final[c] <= res.upper_bounds[c] + 1e-6

    proj = project_simplex_box(
        np.array([0.8, 0.1, 0.1]), np.array([0.2, 0.2, 0.1]), np.array([0.6, 0.6, 0.5])
    )
    assert np.sum(proj) == pytest.approx(1.0, abs=1e-6)
    assert np.all(proj >= np.array([0.2, 0.2, 0.1]) - 1e-6)


def test_w03_w05_evaluation_suite_executes_cleanly() -> None:
    tables = _synthetic_feature_tables(seed=7)
    suite = evaluate_weight_suite(tables, CFG, setting="urban", seed=7)
    assert suite.metrics["a1_spearman"] >= 0.70
    assert suite.metrics["a3_stability_tau"] >= 0.80
    assert suite.metrics["a5_max_min_ratio"] >= 2.0
    assert suite.metrics["b4_lofo_retention"] >= 0.60
