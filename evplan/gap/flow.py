"""Effective service flow LP (Sigma_0), gap vectors, and unconstrained requirements (METHODOLOGY §4.3, §4.4)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
from scipy import sparse
from scipy.optimize import linprog

from evplan.config.models import RunConfig
from evplan.exceptions import SolverError


@dataclass
class FlowResult:
    """Result of the effective-service flow LP (METHODOLOGY §4.3)."""

    sigma_0: float
    total_demand: float
    unmet_demand: float
    g_eff: float
    served_by_cell: np.ndarray
    status: str
    flows: np.ndarray


def effective_service(
    d_hg: np.ndarray,
    s_supply: np.ndarray,
    a_csr: sparse.csr_matrix,
) -> FlowResult:
    """Solve the sparse effective-service flow LP via HiGHS (METHODOLOGY §4.3).

    Supports:
    - `d_hg`: shape `(n_cells,)` or `(n_cells, n_groups)`
    - `s_supply`: shape `(n_facilities,)` (pooled) or `(n_facilities, n_groups)` (per-group)
    - `a_csr`: sparse decay credit matrix `(n_cells, n_facilities)` in `[0, 1]`
    """
    d_arr = np.asarray(d_hg, dtype=float)
    d_mat = d_arr[:, np.newaxis] if d_arr.ndim == 1 else d_arr

    n_cells, n_groups = d_mat.shape
    total_d = float(np.sum(d_mat))

    s_arr = np.asarray(s_supply, dtype=float)
    per_group_supply = s_arr.ndim == 2
    n_fac = s_arr.shape[0]

    coo = a_csr.tocoo()
    pos_mask = coo.data > 0.0
    h_idx = coo.row[pos_mask]
    j_idx = coo.col[pos_mask]
    a_vals = coo.data[pos_mask]
    nnz = len(a_vals)

    if nnz == 0 or total_d <= 0.0 or float(np.sum(s_arr)) <= 0.0:
        return FlowResult(
            sigma_0=0.0,
            total_demand=total_d,
            unmet_demand=total_d,
            g_eff=1.0 if total_d > 0.0 else 0.0,
            served_by_cell=np.zeros(n_cells, dtype=float),
            status="OPTIMAL",
            flows=np.zeros(0, dtype=float),
        )

    # Variables: x_{e, g} for e in 0..nnz-1, g in 0..n_groups-1 -> var = e * n_groups + g
    n_vars = nnz * n_groups
    c = np.repeat(-a_vals, n_groups)

    # Build sparse A_ub matrix: demand rows + supply rows
    edge_ids = np.arange(nnz, dtype=int)
    rows_list: list[np.ndarray] = []
    cols_list: list[np.ndarray] = []
    vals_list: list[np.ndarray] = []

    for g in range(n_groups):
        var_g = edge_ids * n_groups + g
        # Demand row: h * n_groups + g
        rows_list.append(h_idx * n_groups + g)
        cols_list.append(var_g)
        vals_list.append(np.ones(nnz, dtype=float))

        # Supply row offset by n_cells * n_groups
        base_sup = n_cells * n_groups
        if per_group_supply:
            rows_list.append(base_sup + j_idx * n_groups + g)
        else:
            rows_list.append(base_sup + j_idx)
        cols_list.append(var_g)
        vals_list.append(np.ones(nnz, dtype=float))

    n_dem_rows = n_cells * n_groups
    n_sup_rows = (n_fac * n_groups) if per_group_supply else n_fac
    n_rows = n_dem_rows + n_sup_rows

    a_ub = sparse.csc_matrix(
        (
            np.concatenate(vals_list),
            (np.concatenate(rows_list), np.concatenate(cols_list)),
        ),
        shape=(n_rows, n_vars),
        dtype=float,
    )
    b_ub = np.concatenate([d_mat.ravel(), s_arr.ravel()])

    res = linprog(c, A_ub=a_ub, b_ub=b_ub, bounds=(0.0, None), method="highs")
    if not res.success:
        raise SolverError(
            f"Effective service LP failed: {res.message}",
            details={"status": int(res.status), "message": res.message},
        )

    flows = np.maximum(np.asarray(res.x, dtype=float), 0.0)
    sigma_0 = float(-res.fun)
    sigma_0 = max(0.0, min(total_d, sigma_0))
    unmet = max(0.0, total_d - sigma_0)
    g_eff = float(unmet / total_d) if total_d > 0.0 else 0.0

    # Aggregate raw served kWh/day per cell
    flows_2d = flows.reshape(nnz, n_groups).sum(axis=1)
    served_cell = np.bincount(h_idx, weights=flows_2d * a_vals, minlength=n_cells)

    return FlowResult(
        sigma_0=sigma_0,
        total_demand=total_d,
        unmet_demand=unmet,
        g_eff=g_eff,
        served_by_cell=served_cell,
        status="OPTIMAL",
        flows=flows,
    )


def gap_vector(
    *,
    ev_population: float,
    energy_demand_kwh_day: float,
    existing_effective_supply_kwh_day: float,
    cov_c: float,
    g_acc: float,
    sigma_0: float | None = None,
    cfg: RunConfig,
) -> dict[str, Any]:
    """Assemble canonical gap vector and 'capacity-sufficient but spatially deficient' flag (METHODOLOGY §4.4)."""
    d = max(0.0, float(energy_demand_kwh_day))
    s = max(0.0, float(existing_effective_supply_kwh_day))

    g_cap = max(0.0, min(1.0, (d - s) / d)) if d > 0.0 else 0.0

    g_cov = max(0.0, min(1.0, 1.0 - float(cov_c)))
    g_acc_clamped = max(0.0, min(1.0, float(g_acc)))

    if sigma_0 is not None and d > 0.0:
        unmet = max(0.0, d - float(sigma_0))
        g_eff = max(0.0, min(1.0, unmet / d))
    else:
        # Regional aggregate fallback when spatial flow LP is unavailable
        unmet = max(0.0, d - s)
        g_eff = g_cap

    flag_spatial = bool(
        (g_cap < cfg.params.spatial.gap_cap_eps) and (g_cov > cfg.params.spatial.gap_cov_theta)
    )
    return {
        "ev_population": float(ev_population),
        "demand_kwh_day": d,
        "required_capacity_kwh_day": d,
        "existing_effective_capacity_kwh_day": s,
        "unmet_demand_kwh_day": unmet,
        "g_cap": float(g_cap),
        "g_cov": float(g_cov),
        "g_acc": float(g_acc_clamped),
        "g_eff": float(g_eff),
        "capacity_sufficient_spatially_deficient": flag_spatial,
        "provenance": "MODEL",
    }


def requirement(
    energy_demand_kwh_day: float,
    existing_supply_kwh_day: float,
    unit_q_kwh_day: float,
    *,
    coverage_additional_units: int = 0,
) -> dict[str, float]:
    """Compute unconstrained energy vs coverage requirement (METHODOLOGY §4.4, Pitch PDF §6.3)."""
    net_energy_gap = max(0.0, float(energy_demand_kwh_day) - float(existing_supply_kwh_day))
    energy_units = net_energy_gap / max(1e-6, float(unit_q_kwh_day))
    cov_units = float(max(0, coverage_additional_units))
    return {
        "net_energy_gap_kwh_day": net_energy_gap,
        "energy_required_units": energy_units,
        "coverage_required_units": cov_units,
        "final_required_units": max(energy_units, cov_units),
    }
