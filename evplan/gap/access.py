"""Road-network coverage and capacity-aware E2SFCA accessibility (METHODOLOGY §4.1, §4.2)."""

from __future__ import annotations

import numpy as np
from scipy import sparse

from evplan.spatial.decay import DecayFamily, decay_matrix


def compute_coverage(
    a_csr: sparse.csr_matrix,
    cell_demand: np.ndarray,
) -> tuple[np.ndarray, float]:
    """Compute per-cell coverage cov_h = max_f a_{hf} and demand-weighted region Cov_c.

    Expects `a_csr` of shape `(n_cells, n_facilities)` with values in `[0, 1]`.
    """
    n_cells = len(cell_demand)
    if n_cells == 0:
        return np.zeros(0, dtype=float), 0.0
    if a_csr.shape[1] == 0 or a_csr.nnz == 0:
        return np.zeros(n_cells, dtype=float), 0.0

    cov_h = np.asarray(a_csr.max(axis=1).toarray()).ravel()
    cov_h = np.clip(cov_h, 0.0, 1.0)
    total_d = float(np.sum(cell_demand))
    cov_c = float(np.dot(cell_demand, cov_h) / total_d) if total_d > 0.0 else float(np.mean(cov_h))
    return cov_h, cov_c


def compute_coverage_from_tau(
    tau_csr: sparse.csr_matrix,
    cell_demand: np.ndarray,
    *,
    family: DecayFamily = "linear",
    tau0_min: float = 3.0,
    tau1_min: float = 10.0,
) -> tuple[np.ndarray, float, sparse.csr_matrix]:
    """Convenience wrapper applying decay to `tau_csr` and computing coverage."""
    a_csr = decay_matrix(tau_csr, family=family, tau0_min=tau0_min, tau1_min=tau1_min)
    cov_h, cov_c = compute_coverage(a_csr, cell_demand)
    return cov_h, cov_c, a_csr


def compute_e2sfca(
    a_csr: sparse.csr_matrix,
    cell_demand: np.ndarray,
    facility_supply: np.ndarray,
    *,
    theta_acc: float = 1.0,
) -> tuple[np.ndarray, np.ndarray, float]:
    """Compute capacity-aware Two-Step Floating Catchment Area (E2SFCA) accessibility (METHODOLOGY §4.2).

    Step 1: R_j = S_j / sum_h (d_h * a_{hj})
    Step 2: Acc_h = sum_j (a_{hj} * R_j)
    Deficit: g_acc = sum_h d_h * (1 - min(1, Acc_h / theta_acc)) / sum_h d_h
    Returns `(R_j, Acc_h, g_acc)`.
    """
    n_cells = len(cell_demand)
    n_fac = len(facility_supply)
    if n_cells == 0:
        return np.zeros(n_fac, dtype=float), np.zeros(0, dtype=float), 0.0
    if n_fac == 0 or a_csr.nnz == 0:
        return (
            np.zeros(n_fac, dtype=float),
            np.zeros(n_cells, dtype=float),
            1.0 if np.sum(cell_demand) > 0 else 0.0,
        )

    # Step 1: catchment demand per facility
    catchment_demand = np.asarray(a_csr.T.dot(cell_demand)).ravel()
    r_j = np.divide(
        facility_supply,
        catchment_demand,
        out=np.zeros_like(facility_supply, dtype=float),
        where=catchment_demand > 1e-12,
    )

    # Step 2: accessibility per cell
    acc_h = np.asarray(a_csr.dot(r_j)).ravel()

    total_d = float(np.sum(cell_demand))
    if total_d > 0.0:
        shortfall = 1.0 - np.minimum(1.0, acc_h / max(1e-9, theta_acc))
        g_acc = float(np.dot(cell_demand, shortfall) / total_d)
    else:
        g_acc = 0.0
    return r_j, acc_h, g_acc
