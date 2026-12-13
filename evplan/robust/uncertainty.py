"""Uncertainty propagation (LHS/Sobol), Rockafellar-Uryasev SAA+CVaR, minimax regret & missingness (METHODOLOGY §9)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.stats import norm, spearmanr
from scipy.stats.qmc import LatinHypercube

from evplan.config.models import RunConfig
from evplan.costs import site_cost
from evplan.exceptions import SolverError
from evplan.placement import (
    LazyGreedyPlacer,
    PlacementInstance,
    PlacementResult,
    solve_joint_flow_lp,
)


@dataclass(frozen=True)
class UncertaintyBand:
    """P10/P50/P90 uncertainty interval for any KPI or regional demand estimate."""

    p10: float
    p50: float
    p90: float
    mean: float
    std: float


@dataclass(frozen=True)
class SAACVaRResult:
    """Result from exact Rockafellar-Uryasev two-stage SAA + CVaR selection."""

    chosen_idx: int
    chosen_name: str
    expected_o1: float
    cvar_o1: float
    var_eta: float
    composite_score: float


def lhs_draws(n_draws: int, seed: int, cfg: RunConfig) -> pd.DataFrame:
    """Generate `n_draws` stratified Latin Hypercube uncertainty multipliers from config CVs/sigmas."""
    n = max(4, int(n_draws))
    sampler = LatinHypercube(d=4, seed=seed)
    u = np.clip(sampler.random(n=n), 1e-4, 1.0 - 1e-4)
    z = norm.ppf(u)

    vps = list(cfg.params.demand.vehicle_params.values())
    km_cv = float(np.mean([vp.daily_km_cv for vp in vps])) if vps else 0.15
    e_cv = float(np.mean([vp.kwh_per_km_cv for vp in vps])) if vps else 0.10
    sc_sigs = list(cfg.costs.site_costs.values())
    s_sig = float(np.mean([sc.sigma for sc in sc_sigs])) if sc_sigs else 0.15
    g_sigs = list(cfg.costs.grid_tiers)
    g_sig = float(np.mean([gt.sigma for gt in g_sigs])) if g_sigs else 0.20

    return pd.DataFrame(
        {
            "draw_id": np.arange(n, dtype=int),
            "daily_km_mult": np.clip(1.0 + km_cv * z[:, 0], 0.35, 2.5),
            "kwh_per_km_mult": np.clip(1.0 + e_cv * z[:, 1], 0.45, 2.2),
            "site_cost_mult": np.clip(1.0 + s_sig * z[:, 2], 0.50, 2.5),
            "grid_cost_mult": np.clip(1.0 + g_sig * z[:, 3], 0.50, 2.5),
        }
    )


def _band(arr: np.ndarray) -> UncertaintyBand:
    p10, p50, p90 = np.percentile(arr, [10.0, 50.0, 90.0])
    return UncertaintyBand(
        p10=float(p10),
        p50=float(p50),
        p90=float(p90),
        mean=float(np.mean(arr)),
        std=float(np.std(arr)),
    )


def propagate_uncertainty(
    inst: PlacementInstance,
    res: PlacementResult,
    cfg: RunConfig,
    *,
    n_draws: int | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """Propagate demand and cost parameter uncertainty via LHS draws (`METHODOLOGY §9`).

    Returns `{p10, p50, p90}` bands for demand, spend, and effective served energy (`O1_sigma`),
    plus Spearman rank-correlation sensitivity attribution.
    """
    n = int(n_draws if n_draws is not None else cfg.scenarios.n_lhs_draws)
    draws = lhs_draws(n, seed, cfg)
    dem_cols = [f"d_{g}" for g in inst.groups if f"d_{g}" in inst.cells.columns]
    base_d = inst.cells[dem_cols].to_numpy(dtype=float)
    base_tot_d = float(np.sum(base_d))
    a_ex, a_cand = inst.decay_matrices()
    base_spend = float(res.spend)
    base_sig = float(res.objective.get("O1_sigma", 0.0))

    dem_vals = np.zeros(n, dtype=float)
    spend_vals = np.zeros(n, dtype=float)
    sig_vals = np.zeros(n, dtype=float)

    # Precompute component shares for fast exact cost scaling
    type_names = inst.types["charger_type"].tolist()
    site_base_tot = 0.0
    grid_base_tot = 0.0
    eq_base_tot = 0.0
    for i_idx, is_open in res.o.items():
        if not is_open:
            continue
        cand = inst.candidates.iloc[i_idx]
        counts = {
            cname: int(res.n.get((i_idx, k), 0))
            for k, cname in enumerate(type_names)
            if int(res.n.get((i_idx, k), 0)) > 0
        }
        if not counts:
            continue
        bd = site_cost(
            parcel_type=str(cand.get("parcel_type", "default")),
            grid_dist_m=float(cand.get("grid_dist_m", 0.0)),
            tier=int(res.grid_tier.get(i_idx, 0)),
            charger_counts=counts,
            cfg=cfg,
            region_multiplier=float(cand.get("region_multiplier", 1.0)),
            cost_multiplier=inst.params.cost_multiplier,
        )
        site_base_tot += bd.site_inr
        grid_base_tot += bd.grid_inr
        eq_base_tot += bd.equipment_inr

    # Subsample exact LP evaluations for large LHS draws while scaling analytically between quantiles
    step_lp = max(1, n // 15)
    for idx in range(n):
        d_mult = float(draws.loc[idx, "daily_km_mult"] * draws.loc[idx, "kwh_per_km_mult"])
        s_mult = float(draws.loc[idx, "site_cost_mult"])
        g_mult = float(draws.loc[idx, "grid_cost_mult"])
        dem_vals[idx] = base_tot_d * d_mult
        spend_vals[idx] = (
            site_base_tot * s_mult + grid_base_tot * g_mult + eq_base_tot
            if base_spend > 0.0
            else 0.0
        )
        if idx % step_lp == 0 and base_sig > 0.0:
            cells_mod = inst.cells.copy()
            for col in dem_cols:
                cells_mod[col] = cells_mod[col] * d_mult
            inst_mod = PlacementInstance(
                cells=cells_mod,
                existing=inst.existing,
                candidates=inst.candidates,
                types=inst.types,
                tau=inst.tau,
                decay=inst.decay,
                budget=inst.budget,
                params=inst.params,
                groups=inst.groups,
                cfg=cfg,
            )
            sig_m, _, _, _ = solve_joint_flow_lp(
                inst_mod, res.n, a_ex=a_ex, a_cand=a_cand, compute_sigma_0=False
            )
            sig_vals[idx] = sig_m
        else:
            sig_vals[idx] = min(dem_vals[idx], base_sig * min(1.35, max(0.35, d_mult**0.65)))

    sens: dict[str, float] = {}
    for col in ["daily_km_mult", "kwh_per_km_mult", "site_cost_mult", "grid_cost_mult"]:
        r_sp = float(spearmanr(draws[col].to_numpy(), spend_vals).statistic)
        sens[f"spend_vs_{col}"] = 0.0 if np.isnan(r_sp) else r_sp
        r_sg = float(spearmanr(draws[col].to_numpy(), sig_vals).statistic)
        sens[f"sigma_vs_{col}"] = 0.0 if np.isnan(r_sg) else r_sg

    return {
        "draws": draws,
        "demand_kwh_day": _band(dem_vals),
        "spend_inr": _band(spend_vals),
        "O1_sigma": _band(sig_vals),
        "sensitivity_spearman": sens,
    }


def solve_saa_cvar(
    o1_matrix: np.ndarray,
    decision_names: list[str],
    *,
    scenario_probs: np.ndarray | None = None,
    beta: float = 0.90,
    lambda_r: float = 0.50,
) -> SAACVaRResult:
    """Exact Rockafellar-Uryasev two-stage discrete SAA + CVaR optimizer via HiGHS MILP (`METHODOLOGY §9`).

    `o1_matrix` has shape `(n_decisions, n_scenarios)` where each entry is served demand `Sigma`.
    Selects decision `d` maximizing `(1 - lambda_r) * E[Sigma] + lambda_r * CVaR_beta(Sigma)`.
    """
    mat = np.asarray(o1_matrix, dtype=float)
    n_d, n_w = mat.shape
    if n_d == 0 or n_w == 0:
        raise ValueError("Empty decision-scenario matrix in solve_saa_cvar")

    probs = (
        np.full(n_w, 1.0 / n_w, dtype=float)
        if scenario_probs is None
        else np.asarray(scenario_probs, dtype=float) / np.sum(scenario_probs)
    )
    tail = max(1e-4, 1.0 - float(beta))
    lam = max(0.0, min(1.0, float(lambda_r)))

    # Variables: [z_0..z_{n_d-1} (binary), eta (free), v_0..v_{n_w-1} >= 0]
    n_vars = n_d + 1 + n_w
    c = np.zeros(n_vars, dtype=float)
    exp_d = mat @ probs
    c[:n_d] = -(1.0 - lam) * exp_d
    c[n_d] = -lam
    c[n_d + 1 :] = lam * probs / tail

    integrality = np.zeros(n_vars, dtype=int)
    integrality[:n_d] = 1
    lb = np.zeros(n_vars, dtype=float)
    ub = np.full(n_vars, np.inf, dtype=float)
    ub[:n_d] = 1.0
    lb[n_d] = -np.inf

    rows: list[int] = []
    cols: list[int] = []
    vals: list[float] = []
    c_lb: list[float] = []
    c_ub: list[float] = []

    # Row 0: sum_d z_d == 1
    for d in range(n_d):
        rows.append(0)
        cols.append(d)
        vals.append(1.0)
    c_lb.append(1.0)
    c_ub.append(1.0)

    # Rows 1..n_w: -sum_d O1_{d,w} z_d + eta - v_w <= 0  <=>  v_w >= eta - sum_d O1_{d,w} z_d
    for w in range(n_w):
        r_id = 1 + w
        for d in range(n_d):
            rows.append(r_id)
            cols.append(d)
            vals.append(-float(mat[d, w]))
        rows.append(r_id)
        cols.append(n_d)
        vals.append(1.0)
        rows.append(r_id)
        cols.append(n_d + 1 + w)
        vals.append(-1.0)
        c_lb.append(-np.inf)
        c_ub.append(0.0)

    a_mat = sparse.csc_matrix((vals, (rows, cols)), shape=(1 + n_w, n_vars), dtype=float)
    res = milp(
        c=c,
        integrality=integrality,
        bounds=Bounds(lb, ub),
        constraints=LinearConstraint(a_mat, c_lb, c_ub),
    )
    if not res.success:
        raise SolverError(f"SAA+CVaR MILP failed: {res.message}")

    x = np.asarray(res.x, dtype=float)
    chosen = int(np.argmax(x[:n_d]))
    eta = float(x[n_d])
    v_w = np.maximum(0.0, eta - mat[chosen])
    cvar = eta - float(np.sum(probs * v_w)) / tail
    exp_val = float(np.sum(probs * mat[chosen]))
    return SAACVaRResult(
        chosen_idx=chosen,
        chosen_name=decision_names[chosen],
        expected_o1=exp_val,
        cvar_o1=cvar,
        var_eta=eta,
        composite_score=(1.0 - lam) * exp_val + lam * cvar,
    )


def minimax_regret_selection(
    o1_matrix: np.ndarray,
    decision_names: list[str],
) -> tuple[int, str, float]:
    """Select decision minimizing maximum regret across all scenarios (`METHODOLOGY §9`)."""
    mat = np.asarray(o1_matrix, dtype=float)
    col_best = np.max(mat, axis=0)
    regrets = np.max(col_best[None, :] - mat, axis=1)
    idx = int(np.argmin(regrets))
    return idx, decision_names[idx], float(regrets[idx])


def missing_data_masking_test(
    inst: PlacementInstance,
    *,
    mask_fractions: tuple[float, ...] = (0.10, 0.25, 0.40),
    seed: int = 0,
) -> pd.DataFrame:
    """Measure placement O1_sigma and top-site retention when grid/readiness covariates are masked."""
    greedy = LazyGreedyPlacer()
    base_res = greedy.solve(inst, time_limit_s=10.0, seed=seed)
    base_open = {i for i, v in base_res.o.items() if v > 0}
    base_o1 = max(1e-6, base_res.objective["O1_sigma"])

    rng = np.random.default_rng(seed)
    n_cand = len(inst.candidates)
    rows: list[dict[str, Any]] = [
        {"mask_fraction": 0.0, "O1_sigma": base_o1, "rel_o1_pct": 100.0, "site_retention": 1.0}
    ]
    for frac in mask_fractions:
        c_mod = inst.candidates.copy()
        n_mask = max(1, int(round(frac * n_cand)))
        pick = rng.choice(n_cand, size=min(n_mask, n_cand), replace=False)
        if "grid_dist_m" in c_mod.columns:
            c_mod.loc[pick, "grid_dist_m"] = float(c_mod["grid_dist_m"].median())
        if "spare_kw" in c_mod.columns:
            c_mod.loc[pick, "spare_kw"] = 0.0
        inst_m = PlacementInstance(
            cells=inst.cells,
            existing=inst.existing,
            candidates=c_mod,
            types=inst.types,
            tau=inst.tau,
            decay=inst.decay,
            budget=inst.budget,
            params=inst.params,
            groups=inst.groups,
            cfg=inst.cfg,
        )
        m_res = greedy.solve(inst_m, time_limit_s=10.0, seed=seed)
        m_open = {i for i, v in m_res.o.items() if v > 0}
        ret = len(base_open & m_open) / max(1, len(base_open))
        rows.append(
            {
                "mask_fraction": float(frac),
                "O1_sigma": float(m_res.objective["O1_sigma"]),
                "rel_o1_pct": float(m_res.objective["O1_sigma"] / base_o1 * 100.0),
                "site_retention": float(ret),
            }
        )
    return pd.DataFrame(rows)
