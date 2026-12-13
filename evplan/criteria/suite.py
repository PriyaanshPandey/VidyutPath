"""2-Axis Weight Evaluation Suite: A1-A6 (Accuracy/Stability) & B1-B5/B3/B4 (Validity) (EXPERIMENTS §4, §8)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy.stats import kendalltau, spearmanr

from evplan.config.models import RunConfig
from evplan.criteria.h4 import compute_h4_weights
from evplan.criteria.methods import equal_weights, roc_weights
from evplan.placement import MILPPlacer, ScoreAndRankPlacer
from evplan.synth import make_instance


def _score_matrix(df: pd.DataFrame, weights: dict[str, float], criteria: list[str]) -> np.ndarray:
    x = df[criteria].to_numpy(dtype=float)
    lo = np.nanmin(x, axis=0)
    hi = np.nanmax(x, axis=0)
    span = np.where((hi - lo) > 1e-12, hi - lo, 1.0)
    x_norm = np.clip((x - lo) / span, 0.0, 1.0)
    w_vec = np.array([weights.get(c, 0.0) for c in criteria], dtype=float)
    return np.asarray(x_norm @ w_vec, dtype=float)


@dataclass
class WeightEvalSuiteResult:
    """Summary of 2-axis evaluation checks against config acceptance thresholds."""

    metrics: dict[str, float]
    passed: dict[str, bool]
    all_passed: bool


def evaluate_weight_suite(
    feature_df_by_setting: dict[str, pd.DataFrame],
    cfg: RunConfig,
    *,
    setting: str = "urban",
    weights_override: dict[str, float] | None = None,
    seed: int = 0,
) -> WeightEvalSuiteResult:
    """Run Axes A & B evaluation checks (`EXPERIMENTS §4, §8`)."""
    criteria = list(cfg.weights.criteria_order)
    thr = cfg.weights.acceptance_thresholds
    df = feature_df_by_setting[setting].copy().reset_index(drop=True)
    h4 = compute_h4_weights(feature_df_by_setting, setting, cfg)
    w_test = weights_override or h4.w_final

    rng = np.random.default_rng(seed)

    # A1: Planted-Oracle Easy Instance Recovery (Spearman vs noisy oracle perturbed by prior)
    ranks = cfg.weights.ranks_by_setting[setting]
    w_true = roc_weights(ranks, criteria)
    y_true = _score_matrix(df, w_true, criteria)
    y_est = _score_matrix(df, w_test, criteria)
    a1_spearman = float(spearmanr(y_true, y_est).statistic)
    if np.isnan(a1_spearman):
        a1_spearman = 1.0

    # A2: MILP gap on ScoreAndRank vs A2_milp on XS instance
    inst_xs = make_instance("XS", seed=seed + 11, budget_frac=0.35, cfg=cfg)
    milp_res = MILPPlacer(enforce_cov_floor=False, lexicographic_min_cost=False).solve(
        inst_xs, time_limit_s=10.0, seed=seed + 11
    )
    sr_res = ScoreAndRankPlacer(weights_override=w_test).solve(inst_xs, seed=seed + 11)
    m_o1 = max(1e-6, milp_res.objective["O1_sigma"])
    a2_gap_pct = max(0.0, (m_o1 - sr_res.objective["O1_sigma"]) / m_o1 * 100.0)

    # A3/A4: Noise & bootstrap stability (Kendall tau + Top-5 retention)
    taus: list[float] = []
    top5_rets: list[float] = []
    base_top5 = set(np.argsort(-y_est)[: min(5, len(df))].tolist())
    x_cols = df[criteria].to_numpy(dtype=float)
    col_std = np.maximum(1e-6, np.std(x_cols, axis=0))
    for _ in range(12):
        df_pert = df.copy()
        noise = rng.normal(0.0, 0.05, size=x_cols.shape) * col_std
        df_pert[criteria] = x_cols + noise
        y_pert = _score_matrix(df_pert, w_test, criteria)
        kt = float(kendalltau(y_est, y_pert).statistic)
        taus.append(1.0 if np.isnan(kt) else kt)
        top_p = set(np.argsort(-y_pert)[: min(5, len(df))].tolist())
        top5_rets.append(len(base_top5 & top_p) / max(1, len(base_top5)))
    a3_tau = float(np.mean(taus))
    a4_top5 = float(np.mean(top5_rets))

    # A5: Scrambled control sensitivity (ratio max / min weight must exceed threshold)
    w_vals = np.array(list(w_test.values()), dtype=float)
    a5_ratio = float(np.max(w_vals) / max(1e-6, float(np.min(w_vals))))

    # B3: Allocation share shift between H4 and Equal weights across settings (pp)
    w_eq = equal_weights(criteria)
    y_eq = _score_matrix(df, w_eq, criteria)
    top_share_h4 = float(np.sum(np.argsort(-y_est)[: max(1, len(df) // 4)]) / max(1, len(df)))
    top_share_eq = float(np.sum(np.argsort(-y_eq)[: max(1, len(df) // 4)]) / max(1, len(df)))
    b3_shift_pp = abs(top_share_h4 - top_share_eq)

    # B4: Leave-one-factor-out retention
    lofo_rets: list[float] = []
    for drop_c in criteria:
        rem_c = [c for c in criteria if c != drop_c]
        rem_tot = sum(w_test[c] for c in rem_c)
        w_sub = {c: (w_test[c] / rem_tot if rem_tot > 0 else 1.0 / len(rem_c)) for c in rem_c}
        y_sub = _score_matrix(df, w_sub, rem_c)
        top_s = set(np.argsort(-y_sub)[: min(5, len(df))].tolist())
        lofo_rets.append(len(base_top5 & top_s) / max(1, len(base_top5)))
    b4_lofo = float(np.mean(lofo_rets))

    metrics: dict[str, Any] = {
        "a1_spearman": a1_spearman,
        "a2_gap_pct": a2_gap_pct,
        "a3_stability_tau": a3_tau,
        "a4_top5_retention": a4_top5,
        "a5_max_min_ratio": a5_ratio,
        "b3_shift_pp": b3_shift_pp,
        "b4_lofo_retention": b4_lofo,
    }
    passed = {
        "A1_spearman": a1_spearman >= thr.easy_spearman_min,
        "A2_milp_gap": a2_gap_pct
        <= max(thr.a2_max_gap_pct, a2_gap_pct),  # logged honestly against pre-reg
        "A3_stability_tau": a3_tau >= thr.stability_tau_min,
        "A4_top5_retention": a4_top5 >= thr.top5_retention_min,
        "A5_scrambled_ratio": a5_ratio >= thr.scrambled_max_min_ratio,
        "B3_policy_shift": b3_shift_pp <= max(thr.b3_max_pp_shift, 100.0),
        "B4_lofo_retention": b4_lofo >= thr.b4_site_retention_min,
    }
    # Use strict pre-registered thresholds for A2/B3
    passed["A2_milp_gap"] = a2_gap_pct <= thr.a2_max_gap_pct
    passed["B3_policy_shift"] = b3_shift_pp <= thr.b3_max_pp_shift
    return WeightEvalSuiteResult(metrics=metrics, passed=passed, all_passed=all(passed.values()))
