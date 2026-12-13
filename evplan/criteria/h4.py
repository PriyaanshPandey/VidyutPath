"""H4 Four-Stage MCDA Weighting Pipeline (METHODOLOGY §10.1, config/weights.yaml)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from evplan.config.models import RunConfig
from evplan.criteria.methods import critic_weights, roc_weights


@dataclass(frozen=True)
class H4WeightsResult:
    """Full auditable output from all 4 stages of the H4 weighting pipeline."""

    setting: str
    criteria: list[str]
    w_prior: dict[str, float]
    w_obj: dict[str, float]
    w_final: dict[str, float]
    lower_bounds: dict[str, float]
    upper_bounds: dict[str, float]
    payoff_table: pd.DataFrame
    lambda_blend: float


def project_simplex_box(
    v: np.ndarray,
    lb: np.ndarray,
    ub: np.ndarray,
) -> np.ndarray:
    """Project vector `v` onto `{w : sum(w) == 1, lb <= w <= ub}` in Euclidean norm."""
    k = len(v)
    lb_c = np.maximum(0.0, np.asarray(lb, dtype=float))
    ub_c = np.minimum(1.0, np.asarray(ub, dtype=float))
    if float(np.sum(lb_c)) > 1.0 + 1e-9:
        lb_c = lb_c / float(np.sum(lb_c)) * 0.99
    if float(np.sum(ub_c)) < 1.0 - 1e-9:
        ub_c = np.ones(k, dtype=float)

    x0 = np.clip(v, lb_c, ub_c)
    x0 = x0 / max(1e-12, float(np.sum(x0)))

    res = minimize(
        lambda w: 0.5 * float(np.sum((w - v) ** 2)),
        x0,
        jac=lambda w: w - v,
        method="SLSQP",
        bounds=list(zip(lb_c, ub_c, strict=True)),
        constraints=[{"type": "eq", "fun": lambda w: float(np.sum(w) - 1.0)}],
        options={"ftol": 1e-10, "maxiter": 300},
    )
    w_out = np.clip(np.asarray(res.x if res.success else x0, dtype=float), lb_c, ub_c)
    s = float(np.sum(w_out))
    return w_out / s if s > 1e-12 else np.full(k, 1.0 / k)


def build_payoff_table(df: pd.DataFrame, criteria: list[str]) -> pd.DataFrame:
    """Construct `(K+1 x K)` payoff matrix across single-criterion anchors + balanced compromise."""
    if df.empty:
        return pd.DataFrame(np.zeros((len(criteria), len(criteria))), columns=criteria)
    x = df[criteria].to_numpy(dtype=float)
    lo = np.nanmin(x, axis=0)
    hi = np.nanmax(x, axis=0)
    span = np.where((hi - lo) > 1e-12, hi - lo, 1.0)
    x_norm = (x - lo) / span

    rows = []
    for k_idx in range(len(criteria)):
        best_row = int(np.argmax(x_norm[:, k_idx]))
        rows.append(x_norm[best_row])
    comp_row = int(np.argmax(x_norm.mean(axis=1)))
    rows.append(x_norm[comp_row])
    return pd.DataFrame(rows, columns=criteria)


def compute_h4_weights(
    feature_df_by_setting: dict[str, pd.DataFrame],
    setting: str,
    cfg: RunConfig,
    *,
    lambda_override: float | None = None,
) -> H4WeightsResult:
    """Run the 4-stage H4 weighting pipeline (`METHODOLOGY §10.1`).

    Stage 1: ROC prior `w_0` + box bounds `[L_k, U_k]` from `config/weights.yaml`.
    Stage 2: Normalized payoff table for target `setting`.
    Stage 3: Pooled CRITIC `w_obj` across all standardized setting payoff/feature matrices.
    Stage 4: Convex blend `(1 - lambda)*w_0 + lambda*w_obj` projected onto `simplex ∩ [L_k, U_k]`.
    """
    criteria = list(cfg.weights.criteria_order)
    ranks = cfg.weights.ranks_by_setting.get(
        setting, next(iter(cfg.weights.ranks_by_setting.values()))
    )
    w_prior = roc_weights(ranks, criteria)

    delta = float(cfg.weights.delta_half_width)
    lb_arr = np.array([max(0.01, w_prior[c] * (1.0 - delta)) for c in criteria], dtype=float)
    ub_arr = np.array([min(0.95, w_prior[c] * (1.0 + delta)) for c in criteria], dtype=float)

    target_df = feature_df_by_setting.get(setting, next(iter(feature_df_by_setting.values())))
    payoff = build_payoff_table(target_df, criteria)

    # Pooled standardized matrices across settings for CRITIC stage 3
    pooled_parts = [
        build_payoff_table(sdf, criteria) for sdf in feature_df_by_setting.values() if not sdf.empty
    ]
    pooled_df = pd.concat(pooled_parts, ignore_index=True) if pooled_parts else payoff
    w_obj = critic_weights(pooled_df, criteria)

    lam = float(cfg.weights.lambda_blend if lambda_override is None else lambda_override)
    lam = max(0.0, min(1.0, lam))
    v_blend = np.array(
        [(1.0 - lam) * w_prior[c] + lam * w_obj[c] for c in criteria],
        dtype=float,
    )
    w_proj = project_simplex_box(v_blend, lb_arr, ub_arr)
    w_final = {c: float(w_proj[i]) for i, c in enumerate(criteria)}

    return H4WeightsResult(
        setting=setting,
        criteria=criteria,
        w_prior=w_prior,
        w_obj=w_obj,
        w_final=w_final,
        lower_bounds={c: float(lb_arr[i]) for i, c in enumerate(criteria)},
        upper_bounds={c: float(ub_arr[i]) for i, c in enumerate(criteria)},
        payoff_table=payoff,
        lambda_blend=lam,
    )
