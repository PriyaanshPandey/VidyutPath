"""Spatial fairness & equity metrics: weighted Gini, Atkinson, Lorenz, and urban-rural gap (METHODOLOGY §8)."""

from __future__ import annotations

from typing import Any

import numpy as np
from numpy.typing import ArrayLike


def _clean_values_weights(
    values: ArrayLike,
    weights: ArrayLike | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    x = np.asarray(values, dtype=float).ravel()
    if x.size == 0:
        return np.zeros(0, dtype=float), np.zeros(0, dtype=float)
    w = (
        np.ones_like(x, dtype=float)
        if weights is None
        else np.asarray(weights, dtype=float).ravel()
    )
    w = np.maximum(0.0, w)
    mask = np.isfinite(x) & np.isfinite(w) & (w > 0.0)
    return x[mask], w[mask]


def gini(values: ArrayLike, weights: ArrayLike | None = None) -> float:
    """Compute exact weighted Gini coefficient in [0, 1] (invariant to positive scaling)."""
    x, w = _clean_values_weights(values, weights)
    if x.size <= 1:
        return 0.0
    x = np.maximum(0.0, x)
    mu = float(np.sum(w * x) / np.sum(w))
    if mu <= 1e-12:
        return 0.0
    order = np.argsort(x)
    x_s = x[order]
    w_s = w[order] / np.sum(w)
    # Weighted covariance/Lorenz identity: G = 1 - sum_i w_i * (2 * B_i - w_i * x_i / mu)
    cum_w_prev = np.concatenate([[0.0], np.cumsum(w_s[:-1])])
    cum_w_curr = np.cumsum(w_s)
    # Using trapezoidal area under Lorenz curve L(cum_w) vs cum_w
    y_share = (w_s * x_s) / mu
    cum_y_prev = np.concatenate([[0.0], np.cumsum(y_share[:-1])])
    cum_y_curr = np.cumsum(y_share)
    area_under_lorenz = float(np.sum(0.5 * (cum_y_prev + cum_y_curr) * (cum_w_curr - cum_w_prev)))
    return float(max(0.0, min(1.0, 1.0 - 2.0 * area_under_lorenz)))


def atkinson(
    values: ArrayLike,
    epsilon: float = 0.5,
    weights: ArrayLike | None = None,
) -> float:
    """Compute weighted Atkinson inequality index A_eps in [0, 1] for epsilon > 0."""
    if epsilon <= 0.0:
        raise ValueError(f"Atkinson epsilon must be > 0, got {epsilon}")
    x, w = _clean_values_weights(values, weights)
    if x.size <= 1:
        return 0.0
    x = np.maximum(0.0, x)
    w_norm = w / np.sum(w)
    mu = float(np.sum(w_norm * x))
    if mu <= 1e-12:
        return 0.0
    x_safe = np.maximum(x, 1e-12 * mu)
    if abs(epsilon - 1.0) <= 1e-8:
        geom = float(np.exp(np.sum(w_norm * np.log(x_safe))))
        return float(max(0.0, min(1.0, 1.0 - geom / mu)))
    p = 1.0 - float(epsilon)
    ede = float(np.sum(w_norm * np.power(x_safe, p)) ** (1.0 / p))
    return float(max(0.0, min(1.0, 1.0 - ede / mu)))


def lorenz_curve(
    values: ArrayLike,
    weights: ArrayLike | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Return Lorenz coordinates `(cum_pop_share, cum_service_share)` starting at (0, 0)."""
    x, w = _clean_values_weights(values, weights)
    if x.size == 0:
        return np.array([0.0, 1.0]), np.array([0.0, 1.0])
    x = np.maximum(0.0, x)
    order = np.argsort(x)
    x_s = x[order]
    w_s = w[order] / np.sum(w)
    tot_wx = float(np.sum(w_s * x_s))
    if tot_wx <= 1e-12:
        cum_p = np.concatenate([[0.0], np.cumsum(w_s)])
        return cum_p, cum_p.copy()
    y_s = (w_s * x_s) / tot_wx
    return np.concatenate([[0.0], np.cumsum(w_s)]), np.concatenate([[0.0], np.cumsum(y_s)])


def bottom_decile_acc(
    acc_values: ArrayLike,
    weights: ArrayLike | None = None,
    *,
    quantile: float = 0.10,
) -> float:
    """Weighted mean accessibility across the bottom `quantile` fraction of population/demand."""
    x, w = _clean_values_weights(acc_values, weights)
    if x.size == 0:
        return 0.0
    order = np.argsort(x)
    x_s = x[order]
    w_s = w[order]
    cutoff = float(quantile) * float(np.sum(w_s))
    if cutoff <= 0.0:
        return float(x_s[0])
    cum = np.cumsum(w_s)
    idx = np.searchsorted(cum, cutoff, side="right")
    acc_w = 0.0
    acc_val = 0.0
    for k in range(len(x_s)):
        take = min(float(w_s[k]), max(0.0, cutoff - acc_w))
        if take <= 0.0 and k > idx:
            break
        acc_w += take
        acc_val += take * float(x_s[k])
        if acc_w >= cutoff - 1e-12:
            break
    return float(acc_val / max(1e-12, acc_w))


def urban_rural_gap(
    acc_values: ArrayLike,
    region_groups: ArrayLike,
    weights: ArrayLike | None = None,
) -> dict[str, float]:
    """Compute weighted urban vs non-urban/rural accessibility gap."""
    x, w = _clean_values_weights(acc_values, weights)
    grps = np.asarray(region_groups).astype(str).ravel()
    if x.size == 0 or grps.size != len(np.asarray(acc_values).ravel()):
        return {
            "urban_mean": 0.0,
            "rural_mean": 0.0,
            "urban_minus_rural": 0.0,
            "urban_rural_ratio": 1.0,
        }
    raw_x = np.asarray(acc_values, dtype=float).ravel()
    raw_w = (
        np.ones_like(raw_x, dtype=float)
        if weights is None
        else np.maximum(0.0, np.asarray(weights, dtype=float).ravel())
    )
    valid = np.isfinite(raw_x) & np.isfinite(raw_w) & (raw_w > 0.0)
    vx = raw_x[valid]
    vw = raw_w[valid]
    vg = np.char.lower(grps[valid].astype(str))

    is_urb = vg == "urban"
    is_rur = np.isin(vg, ["rural", "semi_urban", "highway", "village", "non_urban"])
    if not np.any(is_rur):
        is_rur = ~is_urb

    u_mean = (
        float(np.sum(vw[is_urb] * vx[is_urb]) / np.sum(vw[is_urb]))
        if np.any(is_urb)
        else float(np.sum(vw * vx) / np.sum(vw))
    )
    r_mean = (
        float(np.sum(vw[is_rur] * vx[is_rur]) / np.sum(vw[is_rur])) if np.any(is_rur) else u_mean
    )
    return {
        "urban_mean": u_mean,
        "rural_mean": r_mean,
        "urban_minus_rural": u_mean - r_mean,
        "urban_rural_ratio": float(u_mean / max(1e-9, r_mean)),
    }


def underserved_share(
    values: ArrayLike,
    weights: ArrayLike | None = None,
    *,
    threshold: float = 0.5,
) -> float:
    """Weighted share of population/demand with metric strictly below `threshold`."""
    x, w = _clean_values_weights(values, weights)
    if x.size == 0:
        return 0.0
    return float(np.sum(w[x < float(threshold)]) / np.sum(w))


def fairness_report(
    acc_values: ArrayLike,
    *,
    weights: ArrayLike | None = None,
    region_groups: ArrayLike | None = None,
    epsilon: float = 0.5,
    underserved_threshold: float = 0.5,
) -> dict[str, Any]:
    """Assemble full spatial equity summary dictionary (`METHODOLOGY §8`)."""
    out: dict[str, Any] = {
        "gini": gini(acc_values, weights),
        "atkinson": atkinson(acc_values, epsilon=epsilon, weights=weights),
        "bottom_decile_acc": bottom_decile_acc(acc_values, weights),
        "underserved_share": underserved_share(
            acc_values, weights, threshold=underserved_threshold
        ),
    }
    if region_groups is not None:
        out.update(urban_rural_gap(acc_values, region_groups, weights))
    return out
