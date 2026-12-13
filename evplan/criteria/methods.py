"""Multi-criteria weighting algorithms: Equal, Entropy, CRITIC, PCA, AHP, ROC, Hybrid, and LP-dual."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import nnls

from evplan.exceptions import DataValidationError

# Saaty Random Index table for n = 1..10
_AHP_RI = {1: 0.0, 2: 0.0, 3: 0.58, 4: 0.90, 5: 1.12, 6: 1.24, 7: 1.32, 8: 1.41, 9: 1.45, 10: 1.49}


def _normalize_weights(vals: np.ndarray, criteria: list[str]) -> dict[str, float]:
    w = np.maximum(0.0, np.asarray(vals, dtype=float))
    s = float(np.sum(w))
    if s <= 1e-12 or not np.isfinite(s):
        w = np.full(len(criteria), 1.0 / max(1, len(criteria)), dtype=float)
    else:
        w = w / s
    return {c: float(w[i]) for i, c in enumerate(criteria)}


def _minmax_matrix(df: pd.DataFrame, criteria: list[str]) -> np.ndarray:
    x = df[criteria].to_numpy(dtype=float)
    lo = np.nanmin(x, axis=0)
    hi = np.nanmax(x, axis=0)
    span = hi - lo
    norm = np.where(span > 1e-12, (x - lo) / np.where(span > 1e-12, span, 1.0), 0.5)
    return np.clip(np.nan_to_num(norm, nan=0.5), 0.0, 1.0)


def equal_weights(criteria: list[str]) -> dict[str, float]:
    """Uniform 1/K weights across `criteria`."""
    if not criteria:
        return {}
    return dict.fromkeys(criteria, 1.0 / float(len(criteria)))


def roc_weights(ranks: dict[str, int], criteria: list[str]) -> dict[str, float]:
    """Rank Order Centroid exact closed-form weights (`METHODOLOGY §10.1`)."""
    k_cnt = len(criteria)
    if k_cnt == 0:
        return {}
    raw = np.zeros(k_cnt, dtype=float)
    for idx, cname in enumerate(criteria):
        r = max(1, min(k_cnt, int(ranks.get(cname, k_cnt))))
        raw[idx] = sum(1.0 / float(j) for j in range(r, k_cnt + 1)) / float(k_cnt)
    return _normalize_weights(raw, criteria)


def entropy_weights(df: pd.DataFrame, criteria: list[str]) -> dict[str, float]:
    """Shannon entropy objective criterion weights over normalized decision matrix."""
    if df.empty or len(df) < 2 or not criteria:
        return equal_weights(criteria)
    x = _minmax_matrix(df, criteria) + 1e-9
    col_sums = np.sum(x, axis=0)
    p = x / np.where(col_sums > 1e-12, col_sums, 1.0)
    k_inv = 1.0 / float(np.log(len(df)))
    e_j = -k_inv * np.sum(np.where(p > 1e-12, p * np.log(p), 0.0), axis=0)
    d_j = np.maximum(0.0, 1.0 - e_j)
    return _normalize_weights(d_j, criteria)


def critic_weights(df: pd.DataFrame, criteria: list[str]) -> dict[str, float]:
    """CRITIC objective weights combining contrast intensity std_j and conflict sum(1 - rho_jk)."""
    if df.empty or len(df) < 2 or not criteria:
        return equal_weights(criteria)
    x = _minmax_matrix(df, criteria)
    std_j = np.std(x, axis=0, ddof=0)
    k_cnt = len(criteria)
    if k_cnt == 1:
        return {criteria[0]: 1.0}
    corr = np.corrcoef(x, rowvar=False)
    corr = np.nan_to_num(corr, nan=0.0)
    conflict = np.sum(np.maximum(0.0, 1.0 - corr), axis=1)
    c_j = np.maximum(0.0, std_j * conflict)
    return _normalize_weights(c_j, criteria)


def pca_weights(
    df: pd.DataFrame, criteria: list[str], *, var_target: float = 0.80
) -> dict[str, float]:
    """Variance-weighted absolute PCA loading weights up to `var_target` explained variance."""
    if df.empty or len(df) < 2 or not criteria:
        return equal_weights(criteria)
    x = _minmax_matrix(df, criteria)
    x_c = x - np.mean(x, axis=0)
    cov = np.cov(x_c, rowvar=False)
    if cov.ndim == 0:
        return {criteria[0]: 1.0}
    eigvals, eigvecs = np.linalg.eigh(cov)
    order = np.argsort(-eigvals)
    eigvals = np.maximum(0.0, eigvals[order])
    eigvecs = eigvecs[:, order]
    tot_v = float(np.sum(eigvals))
    if tot_v <= 1e-12:
        return equal_weights(criteria)
    cum = np.cumsum(eigvals) / tot_v
    n_keep = int(np.searchsorted(cum, var_target) + 1)
    n_keep = max(1, min(len(criteria), n_keep))
    scores = np.sum((eigvecs[:, :n_keep] ** 2) * eigvals[:n_keep], axis=1)
    return _normalize_weights(scores, criteria)


def ahp_weights(
    pairwise_matrix: np.ndarray,
    criteria: list[str],
    *,
    cr_threshold: float = 0.10,
    strict: bool = False,
) -> tuple[dict[str, float], float]:
    """Principal eigenvector AHP weights plus Saaty Consistency Ratio `CR`."""
    mat = np.asarray(pairwise_matrix, dtype=float)
    n = len(criteria)
    if mat.shape != (n, n):
        raise ValueError(f"AHP pairwise matrix must be ({n}, {n}), got {mat.shape}")
    eigvals, eigvecs = np.linalg.eig(mat)
    top_idx = int(np.argmax(np.real(eigvals)))
    lam_max = float(np.real(eigvals[top_idx]))
    vec = np.abs(np.real(eigvecs[:, top_idx]))
    w_dict = _normalize_weights(vec, criteria)

    if n <= 2:
        cr = 0.0
    else:
        ci = max(0.0, (lam_max - float(n)) / float(n - 1))
        ri = _AHP_RI.get(n, 1.49)
        cr = float(ci / ri) if ri > 0.0 else 0.0
    if strict and cr >= cr_threshold:
        raise DataValidationError(
            f"AHP Consistency Ratio {cr:.4f} >= threshold {cr_threshold}",
            details={"cr": cr, "threshold": cr_threshold},
        )
    return w_dict, cr


def hybrid_weights(
    df: pd.DataFrame,
    ranks: dict[str, int],
    criteria: list[str],
    *,
    lam: float = 0.5,
) -> dict[str, float]:
    """Blend subjective ROC prior with objective CRITIC weights."""
    w_sub = roc_weights(ranks, criteria)
    w_obj = critic_weights(df, criteria)
    l_clamped = max(0.0, min(1.0, float(lam)))
    blended = np.array(
        [(1.0 - l_clamped) * w_sub[c] + l_clamped * w_obj[c] for c in criteria],
        dtype=float,
    )
    return _normalize_weights(blended, criteria)


def lp_dual_weights(
    df: pd.DataFrame,
    dual_values: np.ndarray,
    criteria: list[str],
) -> dict[str, float]:
    """Optimisation-implied non-negative least-squares weights aligned with LP shadow duals."""
    if df.empty or len(dual_values) != len(df) or not criteria:
        return equal_weights(criteria)
    x = _minmax_matrix(df, criteria)
    y = np.maximum(0.0, np.asarray(dual_values, dtype=float))
    if float(np.sum(y)) <= 1e-12:
        return equal_weights(criteria)
    coef, _ = nnls(x, y)
    if float(np.sum(coef)) <= 1e-12:
        return equal_weights(criteria)
    return _normalize_weights(coef, criteria)
