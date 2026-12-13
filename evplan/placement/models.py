"""Canonical placement interfaces and dataclasses (OPTIMISATION_SPECIFICATION §1)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np
import pandas as pd
from scipy import sparse

from evplan.config.models import RunConfig
from evplan.spatial.decay import DecayFn


@dataclass(frozen=True)
class PlacementParams:
    """Site placement constraint and objective parameters."""

    eps_cov: float = 0.85
    eps_eq: float = 0.50
    spacing_min_m: float = 300.0
    tau0_min: float = 3.0
    tau1_min: float = 10.0
    cov_slack_penalty: float = 100.0
    cost_multiplier: float = 1.0
    seed: int = 0
    region_id: str = "city"


@dataclass(frozen=True)
class Increment:
    """Single atomic placement increment emitted by greedy/curve builders."""

    inc_id: int
    site_idx: int
    site_id: str
    charger_type: str
    add_units: int
    grid_tier: int
    delta_cost_inr: float
    delta_sigma: float
    delta_cov_pop: float


@dataclass(frozen=True)
class PlacementInstance:
    """Immutable, content-hashable site placement problem instance (OPTIMISATION_SPECIFICATION §1)."""

    cells: pd.DataFrame
    existing: pd.DataFrame
    candidates: pd.DataFrame
    types: pd.DataFrame
    tau: sparse.csr_matrix
    decay: DecayFn
    budget: float
    params: PlacementParams
    cfg: RunConfig
    groups: tuple[str, ...] = ("LEV", "LMV", "HD")
    candidate_dist_m: np.ndarray | None = None

    def decay_matrices(self) -> tuple[sparse.csr_matrix, sparse.csr_matrix]:
        """Return `(a_existing, a_candidates)` sparse CSR decay matrices in [0, 1]."""
        n_ex = len(self.existing)
        n_cand = len(self.candidates)
        tau_csr = self.tau.tocsr()
        a_full = tau_csr.copy()
        if a_full.nnz > 0:
            a_full.data = np.clip(self.decay(a_full.data), 0.0, 1.0)
            a_full.eliminate_zeros()
        a_ex = a_full[:, :n_ex].tocsr() if n_ex > 0 else sparse.csr_matrix((len(self.cells), 0))
        a_cand = (
            a_full[:, n_ex : n_ex + n_cand].tocsr()
            if n_cand > 0
            else sparse.csr_matrix((len(self.cells), 0))
        )
        return a_ex, a_cand

    def content_hash(self) -> str:
        """Return a stable SHA-256 prefix summarizing instance dimensions, budget, and config."""
        payload = {
            "n_cells": len(self.cells),
            "n_existing": len(self.existing),
            "n_candidates": len(self.candidates),
            "n_types": len(self.types),
            "budget": round(float(self.budget), 2),
            "tau_nnz": int(self.tau.nnz),
            "region_id": self.params.region_id,
            "run_id": self.cfg.run_id,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]


@dataclass
class PlacementResult:
    """Unified output returned by every Placer via shared `evaluate()`."""

    o: dict[int, int]
    n: dict[tuple[int, int], int]
    grid_tier: dict[int, int]
    flows: sparse.csr_matrix | np.ndarray
    objective: dict[str, float]
    spend: float
    ledger: pd.DataFrame
    trace: list[Increment]
    status: str
    gap: float | None
    runtime_s: float
    extra: dict[str, Any] = field(default_factory=dict)


class Placer(Protocol):
    """Protocol implemented by all candidate placement algorithms A0-A6."""

    name: str

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float,
        seed: int,
    ) -> PlacementResult: ...
