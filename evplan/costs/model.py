"""Heterogeneous site, grid-tier, and equipment cost functions (METHODOLOGY §11)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from evplan.config.models import CostsConfig, GridTierSpec, RunConfig

M_PER_KM = 1000.0


@dataclass(frozen=True)
class CostBreakdown:
    """Decomposed INR cost for opening and equipping a charging site."""

    site_inr: float
    grid_inr: float
    equipment_inr: float
    total_inr: float


def get_grid_tier(costs_cfg: CostsConfig, tier: int) -> GridTierSpec:
    """Return configured grid tier specification by integer tier index."""
    for spec in costs_cfg.grid_tiers:
        if spec.tier == tier:
            return spec
    raise KeyError(f"Unknown grid tier {tier}")


def grid_connection_cost(
    *,
    tier: int,
    grid_dist_m: float,
    costs_cfg: CostsConfig,
) -> float:
    """Compute C_grid_{im} = fixed_m + per_km_m * l_i * 1[m > 0] + transformer_m (METHODOLOGY §11)."""
    spec = get_grid_tier(costs_cfg, tier)
    dist_km = max(0.0, float(grid_dist_m)) / M_PER_KM
    line_cost = spec.per_km_inr * dist_km if tier > 0 else 0.0
    return float(spec.fixed_inr + line_cost + spec.transformer_inr)


def site_civil_cost(
    *,
    parcel_type: str,
    costs_cfg: CostsConfig,
    region_multiplier: float = 1.0,
) -> float:
    """Compute C_site_i = c_civil(parcel) * mu_region + c_land + c_comm (METHODOLOGY §11)."""
    spec = costs_cfg.site_costs.get(parcel_type, costs_cfg.site_costs["default"])
    return float(spec.civil_inr * region_multiplier + spec.land_inr + spec.comm_inr)


def equipment_cost(
    charger_counts: dict[str, int],
    costs_cfg: CostsConfig,
) -> float:
    """Compute sum_k (unit_cost_k + install_k) * n_ik."""
    total = 0.0
    for ctype, count in charger_counts.items():
        if count <= 0:
            continue
        spec = costs_cfg.equipment_costs[ctype]
        total += float(count) * (spec.unit_cost_inr + spec.install_inr)
    return float(total)


def site_cost(
    *,
    parcel_type: str,
    grid_dist_m: float,
    tier: int,
    charger_counts: dict[str, int],
    cfg: RunConfig,
    region_multiplier: float = 1.0,
    cost_multiplier: float = 1.0,
) -> CostBreakdown:
    """Compute full heterogeneous site cost breakdown (METHODOLOGY §11)."""
    c_site = (
        site_civil_cost(
            parcel_type=parcel_type,
            costs_cfg=cfg.costs,
            region_multiplier=region_multiplier,
        )
        * cost_multiplier
    )
    c_grid = (
        grid_connection_cost(
            tier=tier,
            grid_dist_m=grid_dist_m,
            costs_cfg=cfg.costs,
        )
        * cost_multiplier
    )
    c_eq = equipment_cost(charger_counts, cfg.costs) * cost_multiplier
    return CostBreakdown(
        site_inr=c_site,
        grid_inr=c_grid,
        equipment_inr=c_eq,
        total_inr=c_site + c_grid + c_eq,
    )


def sample_site_cost_uncertainty(
    *,
    parcel_type: str,
    grid_dist_m: float,
    grid_known: bool,
    tier: int,
    charger_counts: dict[str, int],
    cfg: RunConfig,
    n_draws: int = 200,
    seed: int | None = None,
    region_multiplier: float = 1.0,
) -> np.ndarray:
    """Sample log-normal cost draws, widening grid sigma when `grid_known=False` (A-10, METHODOLOGY §11)."""
    rng = np.random.default_rng(seed if seed is not None else cfg.params.seed)
    base = site_cost(
        parcel_type=parcel_type,
        grid_dist_m=grid_dist_m,
        tier=tier,
        charger_counts=charger_counts,
        cfg=cfg,
        region_multiplier=region_multiplier,
    )

    s_spec = cfg.costs.site_costs.get(parcel_type, cfg.costs.site_costs["default"])
    g_spec = get_grid_tier(cfg.costs, tier)
    g_sigma = g_spec.sigma * (1.0 if grid_known else cfg.costs.unknown_grid_sigma_multiplier)

    site_draws = base.site_inr * rng.lognormal(-0.5 * s_spec.sigma**2, s_spec.sigma, size=n_draws)
    grid_draws = base.grid_inr * rng.lognormal(-0.5 * g_sigma**2, g_sigma, size=n_draws)

    eq_draws = np.zeros(n_draws, dtype=float)
    for ctype, cnt in charger_counts.items():
        if cnt <= 0:
            continue
        espec = cfg.costs.equipment_costs[ctype]
        eq_base = float(cnt) * (espec.unit_cost_inr + espec.install_inr)
        eq_draws += eq_base * rng.lognormal(
            -0.5 * espec.unit_cost_sigma**2, espec.unit_cost_sigma, size=n_draws
        )

    return np.asarray(site_draws + grid_draws + eq_draws, dtype=float)
