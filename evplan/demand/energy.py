"""EV fleet to public charging energy demand estimation and uncertainty ranges (METHODOLOGY §3.1)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from evplan.config.models import RunConfig, VehicleParamConfig

WH_PER_KWH = 1000.0


def _resolve_vehicle_params(
    cfg: RunConfig,
    overrides: dict[str, VehicleParamConfig] | None = None,
) -> dict[str, VehicleParamConfig]:
    params = dict(cfg.params.demand.vehicle_params)
    if overrides:
        params.update(overrides)
    return params


def public_energy_demand(
    registrations_df: pd.DataFrame,
    cfg: RunConfig,
    *,
    region_col: str = "state_code",
    kappa_day: float | None = None,
    survival_by_cat: dict[str, float] | None = None,
    home_share_by_region: dict[tuple[str, str], float] | None = None,
    vehicle_overrides: dict[str, VehicleParamConfig] | None = None,
    include_charge_eff: bool = True,
) -> pd.DataFrame:
    """Compute EV electricity demand and public charging energy demand (kWh/day) per region & category.

    Implements METHODOLOGY §3.1:
        D_{v,c,t} = kappa_day * (N_{v,c,t} * d_v * e_v / eta_chg_v) * (1 - H_{v,c} * phi_v)
    """
    k_day = float(kappa_day if kappa_day is not None else cfg.params.demand.kappa_day)
    surv_default = float(cfg.params.demand.survival_default)
    vparams = _resolve_vehicle_params(cfg, vehicle_overrides)

    df = registrations_df.copy()
    if df.empty:
        return pd.DataFrame(
            columns=[
                region_col,
                "category",
                "group",
                "active_evs",
                "total_energy_kwh_day",
                "public_share",
                "public_demand_kwh_day",
                "provenance",
            ]
        )

    grouped = (
        df.groupby([region_col, "category"], as_index=False)["registrations"]
        .sum()
        .rename(columns={"registrations": "raw_registrations"})
    )

    rows: list[dict[str, Any]] = []
    for _, row in grouped.iterrows():
        reg_id = str(row[region_col])
        cat = str(row["category"])
        if cat not in vparams:
            continue
        vp = vparams[cat]
        surv = float((survival_by_cat or {}).get(cat, surv_default))
        active_n = float(row["raw_registrations"]) * surv
        h_val = float((home_share_by_region or {}).get((reg_id, cat), vp.home_share_prior))
        public_share = max(0.0, min(1.0, 1.0 - h_val * vp.home_energy_share))
        eff = vp.charge_eff if include_charge_eff else 1.0
        total_energy = k_day * active_n * vp.daily_km * vp.kwh_per_km / eff
        public_energy = total_energy * public_share
        rows.append(
            {
                region_col: reg_id,
                "category": cat,
                "group": vp.group,
                "active_evs": active_n,
                "total_energy_kwh_day": float(total_energy),
                "public_share": float(public_share),
                "public_demand_kwh_day": float(public_energy),
                "provenance": "MODEL",
            }
        )

    return pd.DataFrame(rows)


def aggregate_demand_by_group(
    demand_df: pd.DataFrame,
    *,
    region_col: str = "state_code",
) -> pd.DataFrame:
    """Aggregate public energy demand (kWh/day) to `(region_col, group)`."""
    if demand_df.empty:
        return pd.DataFrame(
            columns=[region_col, "group", "active_evs", "demand_kwh_day", "provenance"]
        )
    agg = demand_df.groupby([region_col, "group"], as_index=False).agg(
        active_evs=("active_evs", "sum"),
        demand_kwh_day=("public_demand_kwh_day", "sum"),
    )
    agg["provenance"] = "MODEL"
    return agg


def demand_uncertainty_ranges(
    registrations_df: pd.DataFrame,
    cfg: RunConfig,
    *,
    region_col: str = "state_code",
    n_draws: int | None = None,
    seed: int | None = None,
) -> pd.DataFrame:
    """Propagate parameter uncertainty (daily_km, kwh_per_km, public_share) via Monte Carlo (Pitch PDF §5.2).

    Returns P10, P50, and P90 total public energy demand (kWh/day) per region.
    """
    draws = int(n_draws if n_draws is not None else cfg.scenarios.n_lhs_draws)
    rng = np.random.default_rng(seed if seed is not None else cfg.params.seed)
    vparams = cfg.params.demand.vehicle_params
    k_day = float(cfg.params.demand.kappa_day)
    surv = float(cfg.params.demand.survival_default)

    grouped = registrations_df.groupby([region_col, "category"], as_index=False)[
        "registrations"
    ].sum()
    regions = sorted(grouped[region_col].astype(str).unique().tolist())
    reg_to_idx = {r: idx for idx, r in enumerate(regions)}
    sim_totals = np.zeros((len(regions), draws), dtype=float)

    for cat, vp in vparams.items():
        sub = grouped[grouped["category"] == cat]
        if sub.empty:
            continue
        # Log-normal multipliers around 1.0 for daily_km and kwh_per_km
        km_sigma = float(np.sqrt(np.log1p(vp.daily_km_cv**2)))
        e_sigma = float(np.sqrt(np.log1p(vp.kwh_per_km_cv**2)))
        km_draws = vp.daily_km * rng.lognormal(mean=-0.5 * km_sigma**2, sigma=km_sigma, size=draws)
        e_draws = vp.kwh_per_km * rng.lognormal(mean=-0.5 * e_sigma**2, sigma=e_sigma, size=draws)

        # Beta prior on home charging share -> public share uncertainty
        mean_h = float(np.clip(vp.home_share_prior, 0.05, 0.95))
        conc = 12.0
        h_draws = rng.beta(mean_h * conc, (1.0 - mean_h) * conc, size=draws)
        pub_draws = np.clip(1.0 - h_draws * vp.home_energy_share, 0.0, 1.0)

        unit_demand = k_day * surv * (km_draws * e_draws / vp.charge_eff) * pub_draws
        for _, row in sub.iterrows():
            r_idx = reg_to_idx[str(row[region_col])]
            sim_totals[r_idx, :] += float(row["registrations"]) * unit_demand

    out_rows: list[dict[str, Any]] = []
    for r_idx, reg in enumerate(regions):
        vals = sim_totals[r_idx, :]
        out_rows.append(
            {
                region_col: reg,
                "demand_p10_kwh_day": float(np.percentile(vals, 10)),
                "demand_p50_kwh_day": float(np.percentile(vals, 50)),
                "demand_p90_kwh_day": float(np.percentile(vals, 90)),
                "demand_mean_kwh_day": float(np.mean(vals)),
                "provenance": "MODEL",
            }
        )
    return pd.DataFrame(out_rows)
