"""National-to-state alpha-fair convex budget allocator (METHODOLOGY §6.3)."""

from __future__ import annotations

import cvxpy as cp
import numpy as np
from scipy import sparse

from evplan.alloc_city.curves import BenefitCurve, check_concave
from evplan.config.models import PolicyConfig
from evplan.exceptions import InvariantViolation, SolverError


def _solve_alpha_fair_convex(
    budget_inr: float,
    state_ids: list[str],
    state_curves: dict[str, BenefitCurve],
    d_states: dict[str, float],
    sigma0_states: dict[str, float],
    alpha: float,
    state_floors: dict[str, float],
    state_caps: dict[str, float],
) -> tuple[dict[str, float], float]:
    n_s = len(state_ids)
    b_scale = max(1.0, float(budget_inr))
    b_scaled_total = float(budget_inr) / b_scale

    d_vec = np.array([max(1e-6, float(d_states.get(s, 1.0))) for s in state_ids], dtype=float)
    d_scale = max(1.0, float(np.median(d_vec)))
    d_norm = d_vec / d_scale

    s0_norm = np.array(
        [max(0.0, float(sigma0_states.get(s, 0.0))) / d_scale for s in state_ids], dtype=float
    )
    floor_scaled = np.array([state_floors[s] / b_scale for s in state_ids], dtype=float)
    cap_scaled = np.array(
        [min(state_caps[s], state_curves[s].max_budget) / b_scale for s in state_ids], dtype=float
    )

    b_var = cp.Variable(n_s, nonneg=True)
    g_var = cp.Variable(n_s, nonneg=True)

    constraints: list[cp.Constraint] = [
        cp.sum(b_var) <= b_scaled_total,
        b_var >= floor_scaled,
        b_var <= cap_scaled,
    ]

    row_ids: list[int] = []
    col_ids: list[int] = []
    b_slope_vals: list[float] = []
    g_one_vals: list[float] = []
    rhs_vals: list[float] = []
    zero_g_indices: list[int] = []
    max_g_upper = np.array(
        [
            float(state_curves[sid].max_gain) / d_scale if state_curves[sid].segments else 0.0
            for sid in state_ids
        ],
        dtype=float,
    )

    r_idx = 0
    for idx, sid in enumerate(state_ids):
        curve = state_curves[sid]
        if not curve.segments:
            zero_g_indices.append(idx)
            continue
        for seg in curve.segments:
            slope_scaled = float(seg.slope) * (b_scale / d_scale)
            b0_scaled = float(seg.b_start) / b_scale
            g0_scaled = float(seg.gain_start) / d_scale
            row_ids.append(r_idx)
            col_ids.append(idx)
            g_one_vals.append(1.0)
            b_slope_vals.append(-slope_scaled)
            rhs_vals.append(g0_scaled - slope_scaled * b0_scaled)
            r_idx += 1

    constraints.append(g_var <= max_g_upper)
    if zero_g_indices:
        constraints.append(g_var[zero_g_indices] == 0.0)
    if r_idx > 0:
        g_mat = sparse.csr_matrix((g_one_vals, (row_ids, col_ids)), shape=(r_idx, n_s))
        b_mat = sparse.csr_matrix((b_slope_vals, (row_ids, col_ids)), shape=(r_idx, n_s))
        constraints.append(g_mat @ g_var + b_mat @ b_var <= np.asarray(rhs_vals, dtype=float))

    eps_floor = 1e-4
    r_terms = [
        (s0_norm[idx] + eps_floor * d_norm[idx] + g_var[idx]) / d_norm[idx] for idx in range(n_s)
    ]

    if alpha <= 1e-9:
        obj: cp.Maximize | cp.Minimize = cp.Maximize(cp.sum(g_var) - 1e-7 * cp.sum(b_var))
    elif abs(alpha - 1.0) <= 1e-6:
        obj = cp.Maximize(
            cp.sum([d_norm[i] * cp.log(r_terms[i]) for i in range(n_s)]) - 1e-7 * cp.sum(b_var)
        )
    elif alpha < 1.0:
        one_minus_a = 1.0 - alpha
        obj = cp.Maximize(
            cp.sum(
                [d_norm[i] * cp.power(r_terms[i], one_minus_a) / one_minus_a for i in range(n_s)]
            )
            - 1e-7 * cp.sum(b_var)
        )
    else:
        a_minus_one = alpha - 1.0
        obj = cp.Minimize(
            cp.sum(
                [d_norm[i] * cp.power(r_terms[i], -a_minus_one) / a_minus_one for i in range(n_s)]
            )
            + 1e-7 * cp.sum(b_var)
        )

    prob = cp.Problem(obj, constraints)
    solved = False
    for solver_name in (cp.CLARABEL, cp.SCS, cp.ECOS):
        try:
            prob.solve(solver=solver_name, verbose=False)
            if prob.status in {cp.OPTIMAL, cp.OPTIMAL_INACCURATE} and b_var.value is not None:
                solved = True
                break
        except Exception:
            continue

    if not solved or b_var.value is None:
        raise SolverError(
            f"National alpha-fair convex allocator failed (status={prob.status}, alpha={alpha})"
        )

    b_raw = np.maximum(np.asarray(b_var.value, dtype=float), 0.0) * b_scale
    b_raw = np.minimum(
        b_raw, np.array([min(state_caps[s], state_curves[s].max_budget) for s in state_ids])
    )
    # Trim any floating overshoot on total budget
    tot = float(np.sum(b_raw))
    if tot > budget_inr and tot > 0.0:
        b_raw *= float(budget_inr) / tot

    alloc = {sid: float(b_raw[i]) for i, sid in enumerate(state_ids)}
    welfare_val = float(prob.value) if prob.value is not None else 0.0
    return alloc, welfare_val


def split_national(
    budget_inr: float,
    state_curves: dict[str, BenefitCurve],
    d_states: dict[str, float],
    sigma0_states: dict[str, float],
    policy: PolicyConfig,
    *,
    alpha_override: float | None = None,
) -> dict[str, float]:
    """Allocate national budget across all states maximizing alpha-fair social welfare (METHODOLOGY §6.3).

    Supports utilitarian (`alpha=0`), Nash log-welfare (`alpha=1`), inequality-averse (`alpha>1`),
    per-state maximum share cap (`state_max_share`), and optional semi-continuous state minimum floors.
    """
    if budget_inr < -1e-6:
        raise InvariantViolation(f"Negative national budget passed to split_national: {budget_inr}")
    if not state_curves or budget_inr <= 0.0:
        return dict.fromkeys(state_curves, 0.0)

    for sid, curve in state_curves.items():
        if not check_concave(curve):
            raise InvariantViolation(f"State benefit curve '{sid}' is not concave")

    alpha = float(policy.alpha if alpha_override is None else alpha_override)
    state_ids = sorted(state_curves)
    max_share_cap = float(policy.state_max_share) * float(budget_inr)
    state_caps = {sid: max_share_cap for sid in state_ids}

    min_floor = max(0.0, float(policy.state_min_budget_inr))
    if min_floor <= 0.0:
        alloc, _ = _solve_alpha_fair_convex(
            float(budget_inr),
            state_ids,
            state_curves,
            d_states,
            sigma0_states,
            alpha,
            dict.fromkeys(state_ids, 0.0),
            state_caps,
        )
        return alloc

    # Active-set resolution for semi-continuous floor B_s in {0} U [min_floor, state_cap]
    active_caps = {
        sid: (state_caps[sid] if state_curves[sid].max_budget >= min_floor - 1e-6 else 0.0)
        for sid in state_ids
    }
    forced_floors = dict.fromkeys(state_ids, 0.0)
    for _ in range(len(state_ids) + 1):
        alloc, _ = _solve_alpha_fair_convex(
            float(budget_inr),
            state_ids,
            state_curves,
            d_states,
            sigma0_states,
            alpha,
            forced_floors,
            active_caps,
        )
        violating = [
            sid
            for sid, b in alloc.items()
            if 1.0 < b < min_floor - 1.0 and forced_floors[sid] == 0.0
        ]
        if not violating:
            return alloc
        # Drop weakest violating state if sum(forced) + min_floor exceeds budget, else drop weakest fractional recipient
        violating.sort(key=lambda s: alloc[s])
        rem_b = float(budget_inr) - sum(forced_floors.values())
        if len(violating) > 1 or rem_b < min_floor:
            active_caps[violating[0]] = 0.0
        else:
            forced_floors[violating[0]] = min_floor
    return alloc
