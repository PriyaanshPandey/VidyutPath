"""Distance-decay functions and sparse matrix builders (METHODOLOGY §4.1)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy import sparse

DecayFamily = Literal["linear", "exponential", "gaussian"]
DecayFn = Callable[[np.ndarray], np.ndarray]


def decay(
    tau_min: np.ndarray | float,
    *,
    family: DecayFamily = "linear",
    tau0_min: float = 3.0,
    tau1_min: float = 10.0,
) -> np.ndarray | float:
    """Compute distance-decay credit a(tau) in [0, 1] (METHODOLOGY §4.1, invariant I8).

    - `tau <= tau0_min` receives credit `1.0`.
    - `tau >= tau1_min` receives credit `0.0`.
    - Between `tau0_min` and `tau1_min`, credit decays according to `family`.
    """
    if tau1_min <= tau0_min:
        raise ValueError(f"tau1_min ({tau1_min}) must exceed tau0_min ({tau0_min})")

    scalar = np.isscalar(tau_min)
    arr = np.asarray(tau_min, dtype=float)
    out = np.zeros_like(arr, dtype=float)

    span = tau1_min - tau0_min
    within = (arr >= 0.0) & (arr < tau1_min)
    full = (arr >= 0.0) & (arr <= tau0_min)
    taper = within & (~full)

    out[full] = 1.0
    if np.any(taper):
        u = (arr[taper] - tau0_min) / span  # in (0, 1)
        if family == "linear":
            out[taper] = 1.0 - u
        elif family == "exponential":
            # Smooth exponential calibrated so value at u=1 tapers near 0.05 before cutoff
            k = 3.0
            raw = np.exp(-k * u)
            floor = np.exp(-k)
            out[taper] = np.clip((raw - floor) / (1.0 - floor), 0.0, 1.0)
        elif family == "gaussian":
            sigma = 0.4
            raw = np.exp(-0.5 * (u / sigma) ** 2)
            floor = np.exp(-0.5 * (1.0 / sigma) ** 2)
            out[taper] = np.clip((raw - floor) / (1.0 - floor), 0.0, 1.0)
        else:
            raise ValueError(f"Unsupported decay family: {family}")

    out = np.clip(out, 0.0, 1.0)
    return float(out.item()) if scalar else out


@dataclass(frozen=True)
class ConfigurableDecayFn:
    """Picklable vectorised decay callable a(tau) with fixed parameters."""

    family: DecayFamily = "linear"
    tau0_min: float = 3.0
    tau1_min: float = 10.0

    def __call__(self, tau_arr: np.ndarray) -> np.ndarray:
        res = decay(tau_arr, family=self.family, tau0_min=self.tau0_min, tau1_min=self.tau1_min)
        return np.asarray(res, dtype=float)


def make_decay_fn(
    *,
    family: DecayFamily = "linear",
    tau0_min: float = 3.0,
    tau1_min: float = 10.0,
) -> DecayFn:
    """Return a vectorised decay callable a(tau) configured with fixed parameters."""
    return ConfigurableDecayFn(family=family, tau0_min=tau0_min, tau1_min=tau1_min)


def decay_matrix(
    tau_csr: sparse.csr_matrix,
    *,
    family: DecayFamily = "linear",
    tau0_min: float = 3.0,
    tau1_min: float = 10.0,
) -> sparse.csr_matrix:
    """Apply `decay()` elementwise to stored entries of a sparse travel-time matrix.

    Note: assumes stored entries represent reachable pairs (e.g. co-located pairs stored
    with `tau = 1e-6` min so they remain structural nonzeros in CSR).
    """
    tau_copy = tau_csr.tocsr().copy()
    if tau_copy.nnz == 0:
        return tau_copy
    vals = np.asarray(
        decay(tau_copy.data, family=family, tau0_min=tau0_min, tau1_min=tau1_min),
        dtype=float,
    )
    tau_copy.data = vals
    tau_copy.eliminate_zeros()
    return tau_copy
