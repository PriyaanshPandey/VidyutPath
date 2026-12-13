"""Seeded benchmark PlacementInstance generator (XS/S/M/L) (OPTIMISATION_SPECIFICATION §4)."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from scipy import sparse

from evplan.config import RunConfig, load_config
from evplan.demand import linear_unit_capacity
from evplan.placement.models import PlacementInstance, PlacementParams
from evplan.spatial.decay import make_decay_fn

SizeClass = Literal["XS", "S", "M", "L", "XL"]
LayoutType = Literal["uniform", "monocentric", "polycentric", "corridor"]
CostCVType = Literal["low", "high"]

CLASS_DIMS: dict[str, tuple[int, int, int]] = {
    "XS": (15, 40, 2),
    "S": (50, 150, 3),
    "M": (200, 800, 4),
    "L": (800, 4000, 5),
    "XL": (3000, 20000, 5),
}


def make_instance(
    size_class: SizeClass = "S",
    *,
    seed: int = 20261212,
    layout: LayoutType = "monocentric",
    cost_cv: CostCVType = "low",
    budget_frac: float = 0.40,
    n_existing: int | None = None,
    cfg: RunConfig | None = None,
) -> PlacementInstance:
    """Create a reproducible `PlacementInstance` for algorithm benchmarking & unit tests."""
    run_cfg = cfg or load_config()
    n_cand, n_cells, n_types = CLASS_DIMS[size_class]
    n_ex = n_existing if n_existing is not None else max(1, n_cand // 10)
    rng = np.random.default_rng(seed)

    # Spatial coordinates on a ~10 km x 10 km synthetic domain
    cell_xy = rng.uniform(0.0, 10.0, size=(n_cells, 2))
    cand_xy = rng.uniform(0.2, 9.8, size=(n_cand, 2))
    ex_xy = rng.uniform(1.0, 9.0, size=(n_ex, 2))

    # Demand spatial profile
    if layout == "uniform":
        weights = rng.uniform(0.7, 1.3, size=n_cells)
    elif layout == "monocentric":
        dist_center = np.hypot(cell_xy[:, 0] - 5.0, cell_xy[:, 1] - 5.0)
        weights = np.exp(-0.35 * dist_center) + 0.1
    elif layout == "polycentric":
        c1 = np.exp(-0.5 * np.hypot(cell_xy[:, 0] - 3.0, cell_xy[:, 1] - 3.0))
        c2 = np.exp(-0.5 * np.hypot(cell_xy[:, 0] - 7.5, cell_xy[:, 1] - 7.0))
        weights = c1 + c2 + 0.1
    else:  # corridor
        dist_line = np.abs(cell_xy[:, 1] - cell_xy[:, 0]) / np.sqrt(2.0)
        weights = np.exp(-0.6 * dist_line) + 0.1

    base_dem = weights * rng.uniform(35.0, 75.0, size=n_cells)
    cells_df = pd.DataFrame(
        {
            "h3_id": [f"H_{h:05d}" for h in range(n_cells)],
            "pop": base_dem * 10.0,
            "region_group": ["core" if i % 3 != 0 else "periphery" for i in range(n_cells)],
            "d_LEV": base_dem * 0.55,
            "d_LMV": base_dem * 0.35,
            "d_HD": base_dem * 0.10,
            "lat": 20.0 + cell_xy[:, 1] * 0.01,
            "lon": 78.0 + cell_xy[:, 0] * 0.01,
        }
    )

    # Charger types subset
    all_ctypes = list(run_cfg.charger_types.charger_types.keys())[:n_types]
    type_rows = []
    for ctype in all_ctypes:
        spec = run_cfg.charger_types.charger_types[ctype]
        eq = run_cfg.costs.equipment_costs[ctype]
        type_rows.append(
            {
                "charger_type": ctype,
                "power_kw": spec.power_kw,
                "q_kwh_day": linear_unit_capacity(ctype, run_cfg),
                "groups": list(spec.compatible_groups),
                "c_eq_inr": eq.unit_cost_inr + eq.install_inr,
                "max_units_per_site": spec.max_units_per_site,
            }
        )
    types_df = pd.DataFrame(type_rows)

    q_ref = float(types_df["q_kwh_day"].mean())
    ex_df = pd.DataFrame(
        {
            "station_id": [f"EX_{j:03d}" for j in range(n_ex)],
            "S_LEV": np.full(n_ex, q_ref * 0.8),
            "S_LMV": np.full(n_ex, q_ref * 0.6),
            "S_HD": np.full(n_ex, q_ref * 0.2),
            "lat": 20.0 + ex_xy[:, 1] * 0.01,
            "lon": 78.0 + ex_xy[:, 0] * 0.01,
        }
    )

    parcel_choices = ["fuel_pump", "parking", "mall", "demand_seed"]
    reg_mults = (
        rng.uniform(0.9, 1.1, size=n_cand)
        if cost_cv == "low"
        else rng.lognormal(mean=0.0, sigma=0.65, size=n_cand)
    )
    grid_dists = (
        rng.uniform(20.0, 250.0, size=n_cand)
        if cost_cv == "low"
        else rng.uniform(50.0, 1800.0, size=n_cand)
    )
    cand_df = pd.DataFrame(
        {
            "site_id": [f"CAND_{i:04d}" for i in range(n_cand)],
            "parcel_type": [parcel_choices[int(i % len(parcel_choices))] for i in range(n_cand)],
            "bays_max": rng.integers(3, 8, size=n_cand),
            "grid_dist_m": grid_dists,
            "grid_known": rng.random(n_cand) > 0.15,
            "spare_kw": rng.choice([0.0, 45.0], size=n_cand),
            "region_multiplier": reg_mults,
            "lat": 20.0 + cand_xy[:, 1] * 0.01,
            "lon": 78.0 + cand_xy[:, 0] * 0.01,
        }
    )

    # Travel time tau[h, f] in minutes using perturbed road speed (~25 kph => ~2.4 min/km)
    tau0_min = float(run_cfg.params.spatial.decay_thresholds["urban"].tau0_min)
    tau1_min = float(run_cfg.params.spatial.decay_thresholds["urban"].tau1_min)
    all_fac_xy = np.vstack([ex_xy, cand_xy])
    dists_km = np.hypot(
        cell_xy[:, 0:1] - all_fac_xy[:, 0:1].T,
        cell_xy[:, 1:2] - all_fac_xy[:, 1:2].T,
    )
    circuity = rng.uniform(1.15, 1.45, size=dists_km.shape)
    tau_dense = dists_km * circuity * (60.0 / 22.0)
    tau_dense = np.where(tau_dense <= tau1_min, np.maximum(tau_dense, 1e-4), 0.0)
    tau_csr = sparse.csr_matrix(tau_dense)

    # Approximate saturation budget to scale `budget_frac` cleanly
    avg_site_open_cost = 1.6e6
    sat_sites = min(n_cand, max(3, int(np.ceil(base_dem.sum() / (q_ref * 3.0)))))
    budget = max(avg_site_open_cost * 1.2, float(budget_frac) * sat_sites * avg_site_open_cost)

    decay_fn = make_decay_fn(
        family=run_cfg.params.spatial.decay_family,
        tau0_min=tau0_min,
        tau1_min=tau1_min,
    )
    params = PlacementParams(
        eps_cov=run_cfg.policy.eps_cov,
        eps_eq=run_cfg.policy.eps_eq,
        spacing_min_m=run_cfg.params.spatial.min_candidate_spacing_m,
        tau0_min=tau0_min,
        tau1_min=tau1_min,
        seed=seed,
        region_id=f"SYN_{size_class}_{seed}",
    )

    return PlacementInstance(
        cells=cells_df,
        existing=ex_df,
        candidates=cand_df,
        types=types_df,
        tau=tau_csr,
        decay=decay_fn,
        budget=budget,
        params=params,
        cfg=run_cfg,
    )
