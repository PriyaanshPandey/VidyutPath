"""Queue-safe Erlang-C charger effective capacity (METHODOLOGY §3.2)."""

from __future__ import annotations

import pandas as pd

from evplan.config.models import RunConfig


def erlang_c(n: int, offered_load: float) -> float:
    """Exact Erlang-C waiting probability C(n, A) for n >= 1 servers and offered load 0 <= A < n.

    Uses recurrence ratios to remain numerically stable for any n without factorial overflow.
    """
    if n < 1:
        raise ValueError(f"Number of servers n must be >= 1, got {n}")
    if offered_load <= 0.0:
        return 0.0
    if offered_load >= float(n):
        return 1.0

    # Compute P0 = [ sum_{m=0}^{n-1} A^m/m! + (A^n/n!) * n/(n-A) ]^{-1}
    # Normalize by term_n_minus_1 to avoid overflow when A is large
    term = 1.0  # A^0 / 0!
    inv_terms_sum = term
    for m in range(1, n):
        term *= offered_load / float(m)
        inv_terms_sum += term
    # term is now A^(n-1)/(n-1)!
    last_term = (term * (offered_load / float(n))) * (float(n) / (float(n) - offered_load))
    total = inv_terms_sum + last_term
    prob = last_term / total
    return float(max(0.0, min(1.0, prob)))


def rho_star(n: int, eps_wait: float = 0.05, *, tol: float = 1e-7) -> float:
    """Find max utilisation rho* in (0, 1) such that Erlang-C(n, n*rho*) <= eps_wait."""
    if n < 1:
        raise ValueError(f"n must be >= 1, got {n}")
    if not (0.0 < eps_wait < 1.0):
        raise ValueError(f"eps_wait must be in (0, 1), got {eps_wait}")

    lo, hi = 0.0, 1.0 - 1e-9
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if erlang_c(n, float(n) * mid) <= eps_wait:
            lo = mid
        else:
            hi = mid
        if hi - lo < tol:
            break
    return float(lo)


def effective_capacity(
    power_kw: float,
    eta: float,
    n: int,
    *,
    phi_pk: float = 0.10,
    eps_wait: float = 0.05,
    rho_override: float | None = None,
) -> float:
    """Compute queue-safe deliverable energy Q_k(n) in kWh/day (METHODOLOGY §3.2):

    Q_k(n) = (n * P_k * eta_k * rho*(n)) / phi_pk
    """
    if power_kw <= 0.0 or eta <= 0.0 or phi_pk <= 0.0 or n < 1:
        raise ValueError("power_kw, eta, phi_pk must be > 0 and n >= 1")
    rho = float(rho_override) if rho_override is not None else rho_star(n, eps_wait)
    return float(n * power_kw * eta * rho / phi_pk)


def linear_unit_capacity(
    charger_type: str,
    cfg: RunConfig,
) -> float:
    """Return conservative linear per-unit capacity Q_k := Q_k(n_ref) / n_ref (METHODOLOGY §3.2)."""
    spec = cfg.charger_types.charger_types[charger_type]
    n_ref = int(cfg.params.demand.n_ref)
    return effective_capacity(
        spec.power_kw,
        spec.eta,
        n_ref,
        phi_pk=cfg.params.demand.phi_pk,
        eps_wait=cfg.params.demand.eps_wait,
    ) / float(n_ref)


def all_linear_unit_capacities(cfg: RunConfig) -> dict[str, float]:
    """Return {charger_type: Q_k} for every configured charger type."""
    return {ctype: linear_unit_capacity(ctype, cfg) for ctype in cfg.charger_types.charger_types}


def station_effective_supply(
    stations_df: pd.DataFrame,
    units_df: pd.DataFrame,
    cfg: RunConfig,
) -> pd.DataFrame:
    """Compute S_j = a_up_j * sum_k n_{jk} * Q_k for each existing station (METHODOLOGY §3.2)."""
    q_map = all_linear_unit_capacities(cfg)
    u = units_df.copy()
    u["unit_q_kwh_day"] = u["charger_type"].map(q_map).fillna(0.0)
    # Fallback for custom/unlisted ratings using reference rho*(n_ref)
    missing_q = u["unit_q_kwh_day"] <= 0.0
    if bool(missing_q.any()):
        n_ref = int(cfg.params.demand.n_ref)
        rho_ref = rho_star(n_ref, cfg.params.demand.eps_wait)
        u.loc[missing_q, "unit_q_kwh_day"] = (
            u.loc[missing_q, "power_kw"] * 0.92 * rho_ref / cfg.params.demand.phi_pk
        )
    u["raw_supply_kwh_day"] = u["count"].astype(float) * u["unit_q_kwh_day"]

    # Map each charger type to compatibility groups (split evenly if multi-group for group supply)
    grp_lookup = {
        ctype: spec.compatible_groups for ctype, spec in cfg.charger_types.charger_types.items()
    }
    for grp in ("LEV", "LMV", "HD"):
        u[f"supply_{grp}"] = u.apply(
            lambda r, g=grp: (
                float(r["raw_supply_kwh_day"])
                / max(1, len(grp_lookup.get(str(r["charger_type"]), ["LMV"])))
                if g in grp_lookup.get(str(r["charger_type"]), ["LMV"])
                else 0.0
            ),
            axis=1,
        )

    stn_agg = u.groupby("station_id", as_index=False).agg(
        raw_supply_kwh_day=("raw_supply_kwh_day", "sum"),
        supply_LEV=("supply_LEV", "sum"),
        supply_LMV=("supply_LMV", "sum"),
        supply_HD=("supply_HD", "sum"),
    )

    out = stations_df[["station_id", "state_code", "lat", "lon", "uptime"]].merge(
        stn_agg, on="station_id", how="left"
    )
    for col in ["raw_supply_kwh_day", "supply_LEV", "supply_LMV", "supply_HD"]:
        out[col] = out[col].fillna(0.0) * out["uptime"].astype(float)
    out = out.rename(columns={"raw_supply_kwh_day": "effective_supply_kwh_day"})
    for grp in ("LEV", "LMV", "HD"):
        out[f"supply_{grp}"] = out[f"supply_{grp}"].astype(float)
    out["provenance"] = "MODEL"
    return out


def session_length_hours(power_kw: float, eta: float, session_energy_kwh: float) -> float:
    """Average charging session duration S_k = E_bar / (P_k * eta_k) in hours."""
    return float(session_energy_kwh / max(1e-6, power_kw * eta))
