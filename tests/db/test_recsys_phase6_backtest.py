"""Tests for Phase 6 Spatial-Block Backtest, Baselines, Sensitivity, and Ablations."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from db.connection import get_engine
from evplan.recsys.backtest import (
    evaluate_hit_metrics,
    run_backtest_suite,
    run_weight_sensitivity,
    split_stations_h3_blocks,
    ux_service_heuristic_score,
)
from evplan.recsys.schemas import load_recsys_policy, load_scoring_weights_v2


def test_h3_block_split_zero_overlap_and_determinism() -> None:
    """Train and held-out H3 res-4 spatial blocks must be completely disjoint and reproducible."""
    df = pd.DataFrame(
        [
            {"station_id": f"S{i}", "lat": 18.5 + 0.35 * (i // 3), "lon": 73.0 + 0.35 * (i % 3)}
            for i in range(30)
        ]
    )
    tr1, ho1, blk1 = split_stations_h3_blocks(df, state_id="MH", h3_res=4, held_out_fraction=0.20, seed=42)
    tr2, ho2, blk2 = split_stations_h3_blocks(df, state_id="MH", h3_res=4, held_out_fraction=0.20, seed=42)

    assert blk1 == blk2
    assert len(blk1) >= 1
    assert set(tr1["station_id"]).isdisjoint(set(ho1["station_id"]))
    assert set(tr1["h3_block"]).isdisjoint(set(ho1["h3_block"]))
    assert len(tr1) + len(ho1) == len(df)
    assert tr1["station_id"].tolist() == tr2["station_id"].tolist()


def test_evaluate_hit_metrics_and_ux_heuristic() -> None:
    """Verify exact 500 m / 1 km hit rates, mean distance, and ux_service heuristic."""
    rec_xy = np.array([[0.0, 0.0], [800.0, 0.0], [2000.0, 0.0]], dtype=float)
    held_xy = np.array([[100.0, 0.0], [850.0, 0.0]], dtype=float)
    m = evaluate_hit_metrics(rec_xy, held_xy, radii_m=(500.0, 1000.0))
    # distances: [100m (<=500 & <=1000), 50m (<=500 & <=1000), 1150m (>1000)]
    assert m["hit_rate_500m_pct"] == pytest.approx(66.667, abs=1e-2)
    assert m["hit_rate_1km_pct"] == pytest.approx(66.667, abs=1e-2)
    assert m["mean_nearest_heldout_m"] == pytest.approx((100.0 + 50.0 + 1150.0) / 3.0, abs=0.1)
    assert m["heldout_recall_1km_pct"] == pytest.approx(100.0)

    df = pd.DataFrame(
        {
            "traffic_proxy": [10000.0, 0.0],
            "pop_density": [36315.0, 0.0],
            "nightlights": [25.0, 0.0],
            "grid_dist_m": [0.0, 12000.0],
        }
    )
    sc = ux_service_heuristic_score(df)
    assert sc[0] == pytest.approx(1.0, abs=1e-3)
    assert sc[1] == pytest.approx(0.05, abs=1e-6)


def test_weight_sensitivity_reproducible_and_bounded() -> None:
    """200-draw Monte Carlo +/-20% perturbation must stay within [0, 100]% and match seed."""
    eng = get_engine()
    w_cfg = load_scoring_weights_v2()
    pol = load_recsys_policy()
    s1, d1 = run_weight_sensitivity(
        eng,
        state_id="93758946B23411113809708",
        state_name="Maharashtra",
        horizon_year=2030,
        weights_cfg=w_cfg,
        n_draws=int(pol.backtest.monte_carlo_draws),
        perturb_frac=float(pol.backtest.weight_perturbation_frac),
        top_k=int(pol.backtest.top_k_stability),
        seed=42,
    )
    s2, _ = run_weight_sensitivity(
        eng,
        state_id="93758946B23411113809708",
        state_name="Maharashtra",
        horizon_year=2030,
        weights_cfg=w_cfg,
        n_draws=int(pol.backtest.monte_carlo_draws),
        perturb_frac=float(pol.backtest.weight_perturbation_frac),
        top_k=int(pol.backtest.top_k_stability),
        seed=42,
    )
    assert len(d1) == 200
    assert s1["mean_stability_pct"] == s2["mean_stability_pct"]
    assert 0.0 <= s1["min_stability_pct"] <= s1["mean_stability_pct"] <= 100.0


def test_backtest_suite_outputs_and_charts(tmp_path: Path) -> None:
    """End-to-end validation run on compact state Goa must write CSVs, JSON, 3 PNG charts, and MD report."""
    eng = get_engine()
    out_dir = tmp_path / "results"
    rep_md = tmp_path / "validation_report.md"

    summary = run_backtest_suite(
        ["Goa"],
        horizon_year=2030,
        results_dir=out_dir,
        report_path=rep_md,
        engine=eng,
    )
    assert summary["states"] == ["Goa"]
    methods = {r["method"] for r in summary["backtest_metrics"]}
    assert methods == {"v2", "ux_service", "population_only", "random"}
    variants = {r["variant"] for r in summary["ablations"]}
    assert variants == {"full_v2", "no_ml_prior", "no_compliance_stage", "no_grid_cost"}
    assert len(summary["policy_compliance_v2_vs_v1"]) == 1
    assert len(summary["milp_pilot_gaps"]) == 1

    for fname in (
        "backtest_summary.json",
        "backtest_metrics.csv",
        "policy_compliance_v2_vs_v1.csv",
        "milp_pilot_gaps.csv",
        "sensitivity_draws.csv",
        "ablation_metrics.csv",
        "chart1_hit_rate_bars.png",
        "chart2_compliance_per_rupee.png",
        "chart3_rank_stability.png",
    ):
        p = out_dir / fname
        assert p.exists(), f"Missing artifact: {fname}"
        assert p.stat().st_size > 100, f"Empty artifact: {fname}"

    assert rep_md.exists() and "Spatial-Block Backtest" in rep_md.read_text(encoding="utf-8")
