"""Site and decision explainability with LP shadow duals & counterfactual ranking (METHODOLOGY §12)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import sparse
from scipy.optimize import linprog

from evplan.costs import get_grid_tier, site_cost
from evplan.placement.evaluate import (
    _existing_supply_matrix,
    _group_demand_matrix,
    _type_group_compat,
)
from evplan.placement.greedy import _extract_arrays, _fast_marginal_sigma, _feasible_tier_fast
from evplan.placement.models import PlacementInstance, PlacementResult


@dataclass(frozen=True)
class AlternativeSite:
    """Unselected counterfactual candidate site ranked by marginal efficiency."""

    site_idx: int
    site_id: str
    estimated_sigma_gain: float
    estimated_open_cost_inr: float
    gain_per_lakh_inr: float


@dataclass(frozen=True)
class SiteExplanation:
    """Auditable per-site explanation payload (`METHODOLOGY §12`, `API_DESIGN §3`)."""

    site_idx: int
    site_id: str
    is_open: bool
    charger_mix: dict[str, int]
    grid_tier: int
    site_cost_inr: float
    cost_breakdown_inr: dict[str, float]
    marginal_sigma_kwh: float
    marginal_gain_per_lakh_inr: float
    lp_dual_per_kwh: float
    binding_constraints: list[str]
    alternatives: list[AlternativeSite]
    bootstrap_inclusion_freq: float | None = None


def _compute_c3b_duals_and_residual(
    inst: PlacementInstance,
    n: dict[tuple[int, int], int],
) -> tuple[dict[tuple[int, int], float], np.ndarray]:
    """Solve joint flow LP and return `(dual_by_site_type, residual_hg)`."""
    a_ex, a_cand = inst.decay_matrices()
    d_hg = _group_demand_matrix(inst)
    s_jg = _existing_supply_matrix(inst)
    n_cells, n_groups = d_hg.shape
    n_ex = len(inst.existing)
    n_types = len(inst.types)
    q_k = inst.types["q_kwh_day"].to_numpy(dtype=float)
    compat = _type_group_compat(inst)

    active_cands = sorted({i for (i, _), cnt in n.items() if cnt > 0})
    n_act = len(active_cands)
    a_cand_act = (
        a_cand[:, active_cands].tocsr()
        if n_act > 0
        else sparse.csr_matrix((n_cells, 0), dtype=float)
    )

    coo_ex = a_ex.tocoo()
    ex_m = coo_ex.data > 0.0
    ex_h, ex_j, ex_a = coo_ex.row[ex_m], coo_ex.col[ex_m], coo_ex.data[ex_m]
    nnz_ex = len(ex_a)

    coo_ca = a_cand_act.tocoo()
    ca_m = coo_ca.data > 0.0
    ca_h, ca_l, ca_a = coo_ca.row[ca_m], coo_ca.col[ca_m], coo_ca.data[ca_m]
    nnz_ca = len(ca_a)

    n_x_ex = nnz_ex * n_groups
    n_x_ca = nnz_ca * n_groups

    q_meta: list[tuple[int, int, int]] = []
    q_lookup: dict[tuple[int, int, int], int] = {}
    for l_idx, i_idx in enumerate(active_cands):
        for k_idx in range(n_types):
            if int(n.get((i_idx, k_idx), 0)) <= 0:
                continue
            for g_idx in range(n_groups):
                if compat[k_idx, g_idx]:
                    vid = n_x_ex + n_x_ca + len(q_meta)
                    q_lookup[(l_idx, k_idx, g_idx)] = vid
                    q_meta.append((l_idx, k_idx, g_idx))

    n_vars = n_x_ex + n_x_ca + len(q_meta)
    if n_vars == 0:
        return {}, d_hg.copy()

    c = np.zeros(n_vars, dtype=float)
    if nnz_ex > 0:
        c[:n_x_ex] = np.repeat(-ex_a, n_groups)
    if nnz_ca > 0:
        c[n_x_ex : n_x_ex + n_x_ca] = np.repeat(-ca_a, n_groups)

    rows: list[np.ndarray] = []
    cols: list[np.ndarray] = []
    vals: list[np.ndarray] = []
    rhs: list[np.ndarray] = []
    row_offset = 0

    if nnz_ex > 0:
        e_ex = np.arange(nnz_ex, dtype=int)
        for g in range(n_groups):
            rows.append(row_offset + ex_h * n_groups + g)
            cols.append(e_ex * n_groups + g)
            vals.append(np.ones(nnz_ex, dtype=float))
    if nnz_ca > 0:
        e_ca = np.arange(nnz_ca, dtype=int)
        for g in range(n_groups):
            rows.append(row_offset + ca_h * n_groups + g)
            cols.append(n_x_ex + e_ca * n_groups + g)
            vals.append(np.ones(nnz_ca, dtype=float))
    rhs.append(d_hg.ravel())
    row_offset += n_cells * n_groups

    if n_ex > 0 and nnz_ex > 0:
        e_ex = np.arange(nnz_ex, dtype=int)
        for g in range(n_groups):
            rows.append(row_offset + ex_j * n_groups + g)
            cols.append(e_ex * n_groups + g)
            vals.append(np.ones(nnz_ex, dtype=float))
        rhs.append(s_jg.ravel())
        row_offset += n_ex * n_groups

    c3b_row_keys: list[tuple[int, tuple[int, int]]] = []
    if n_act > 0:
        if nnz_ca > 0:
            e_ca = np.arange(nnz_ca, dtype=int)
            for g in range(n_groups):
                rows.append(row_offset + ca_l * n_groups + g)
                cols.append(n_x_ex + e_ca * n_groups + g)
                vals.append(np.ones(nnz_ca, dtype=float))
        if q_meta:
            rows.append(np.array([row_offset + li * n_groups + gi for (li, _, gi) in q_meta]))
            cols.append(np.arange(n_x_ex + n_x_ca, n_vars, dtype=int))
            vals.append(-np.ones(len(q_meta), dtype=float))
        rhs.append(np.zeros(n_act * n_groups, dtype=float))
        row_offset += n_act * n_groups

        c3b_rows: list[int] = []
        c3b_cols: list[int] = []
        c3b_vals: list[float] = []
        c3b_rhs: list[float] = []
        r_loc = 0
        for l_idx, i_idx in enumerate(active_cands):
            for k_idx in range(n_types):
                cnt = int(n.get((i_idx, k_idx), 0))
                if cnt <= 0:
                    continue
                linked = [
                    q_lookup[(l_idx, k_idx, g)]
                    for g in range(n_groups)
                    if (l_idx, k_idx, g) in q_lookup
                ]
                if linked:
                    for vid in linked:
                        c3b_rows.append(row_offset + r_loc)
                        c3b_cols.append(vid)
                        c3b_vals.append(1.0)
                    c3b_rhs.append(float(cnt) * float(q_k[k_idx]))
                    c3b_row_keys.append((row_offset + r_loc, (i_idx, k_idx)))
                    r_loc += 1
        if r_loc > 0:
            rows.append(np.array(c3b_rows, dtype=int))
            cols.append(np.array(c3b_cols, dtype=int))
            vals.append(np.array(c3b_vals, dtype=float))
            rhs.append(np.array(c3b_rhs, dtype=float))
            row_offset += r_loc

    a_ub = sparse.csc_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
        shape=(row_offset, n_vars),
        dtype=float,
    )
    res = linprog(c, A_ub=a_ub, b_ub=np.concatenate(rhs), bounds=(0.0, None), method="highs")
    duals: dict[tuple[int, int], float] = {}
    served = np.zeros((n_cells, n_groups), dtype=float)
    if res.success and res.x is not None:
        x_sol = np.maximum(np.asarray(res.x, dtype=float), 0.0)
        if nnz_ex > 0:
            x_ex_m = x_sol[:n_x_ex].reshape(nnz_ex, n_groups)
            for g in range(n_groups):
                np.add.at(served[:, g], ex_h, x_ex_m[:, g])
        if nnz_ca > 0:
            x_ca_m = x_sol[n_x_ex : n_x_ex + n_x_ca].reshape(nnz_ca, n_groups)
            for g in range(n_groups):
                np.add.at(served[:, g], ca_h, x_ca_m[:, g])
        if (
            hasattr(res, "ineqlin")
            and res.ineqlin is not None
            and res.ineqlin.marginals is not None
        ):
            marg = np.asarray(res.ineqlin.marginals, dtype=float)
            for r_idx, key in c3b_row_keys:
                # Dual of max Sigma w.r.t. capacity RHS is -marginal
                duals[key] = max(0.0, float(-marg[r_idx]))
    residual = np.maximum(0.0, d_hg - served)
    return duals, residual


def explain_site(
    inst: PlacementInstance,
    res: PlacementResult,
    site_idx: int,
    *,
    top_alternatives: int = 3,
    bootstrap_inclusion_freq: float | None = None,
) -> SiteExplanation:
    """Produce a complete auditable explanation for candidate site `site_idx`."""
    cand = inst.candidates.iloc[site_idx]
    site_id = str(cand["site_id"])
    is_open = res.o.get(site_idx, 0) > 0
    arrs = _extract_arrays(inst)

    charger_mix: dict[str, int] = {}
    total_units = 0
    total_kw = 0.0
    total_supply_kwh = 0.0
    for k_idx, cname in enumerate(arrs.type_names):
        cnt = int(res.n.get((site_idx, k_idx), 0))
        if cnt > 0:
            charger_mix[cname] = cnt
            total_units += cnt
            total_kw += cnt * float(arrs.type_kw[k_idx])
            total_supply_kwh += cnt * float(arrs.type_q[k_idx])

    tier = int(res.grid_tier.get(site_idx, 0)) if is_open else 0
    if is_open and charger_mix:
        bd = site_cost(
            parcel_type=arrs.cand_parcel[site_idx],
            grid_dist_m=float(arrs.cand_grid_dist[site_idx]),
            tier=tier,
            charger_counts=charger_mix,
            cfg=inst.cfg,
            region_multiplier=float(arrs.cand_reg_mult[site_idx]),
            cost_multiplier=inst.params.cost_multiplier,
        )
        cost_tot = bd.total_inr
        cost_bd = {
            "site_civil_land_inr": bd.site_inr,
            "grid_connection_inr": bd.grid_inr,
            "equipment_inr": bd.equipment_inr,
        }
    else:
        cost_tot = 0.0
        cost_bd = {"site_civil_land_inr": 0.0, "grid_connection_inr": 0.0, "equipment_inr": 0.0}

    duals, resid_full = _compute_c3b_duals_and_residual(inst, res.n)
    site_duals = [v for (si, _), v in duals.items() if si == site_idx]
    lp_dual = float(max(site_duals)) if site_duals else 0.0

    # Site marginal contribution computed from trace or supply x dual estimate
    trace_sig = sum(inc.delta_sigma for inc in res.trace if inc.site_idx == site_idx)
    marg_sig = trace_sig if trace_sig > 0.0 else total_supply_kwh * lp_dual
    inr_per_lakh = 100.0 * 1000.0
    gain_per_lakh = (marg_sig / max(1.0, cost_tot)) * inr_per_lakh if cost_tot > 0.0 else 0.0

    binding: list[str] = []
    bays_max = int(arrs.cand_bays[site_idx])
    if is_open:
        if total_units >= bays_max:
            binding.append("C4_bays_max_reached")
        tier_spec = get_grid_tier(inst.cfg.costs, tier)
        if total_kw >= 0.90 * tier_spec.kw_cap:
            binding.append(f"C4_grid_tier_{tier}_kw_cap")
        if lp_dual > 1e-6:
            binding.append("C3_supply_capacity_binding")
        else:
            binding.append("C1_local_demand_saturated")
        if inst.budget - res.spend <= 10.0 * 1000.0:
            binding.append("C5_budget_tight")

    # Top-K unchosen counterfactual alternatives from residual unmet demand
    _, a_cand = inst.decay_matrices()
    a_cand_csc = a_cand.tocsc()
    alts: list[AlternativeSite] = []
    for j_idx in range(len(inst.candidates)):
        if res.o.get(j_idx, 0) > 0:
            continue
        start, end = a_cand_csc.indptr[j_idx], a_cand_csc.indptr[j_idx + 1]
        c_cells = a_cand_csc.indices[start:end]
        a_vals = a_cand_csc.data[start:end]
        order = np.argsort(-a_vals)
        best_sig = 0.0
        best_cost = 1.0
        for k_idx, cname in enumerate(arrs.type_names):
            t_j = _feasible_tier_fast(arrs.tier_specs, float(arrs.type_kw[k_idx]))
            if t_j is None:
                continue
            sig_est = _fast_marginal_sigma(
                c_cells[order],
                a_vals[order],
                resid_full,
                arrs.type_compat[k_idx],
                float(arrs.type_q[k_idx]),
            )
            c_est = site_cost(
                parcel_type=arrs.cand_parcel[j_idx],
                grid_dist_m=float(arrs.cand_grid_dist[j_idx]),
                tier=t_j,
                charger_counts={cname: 1},
                cfg=inst.cfg,
                region_multiplier=float(arrs.cand_reg_mult[j_idx]),
                cost_multiplier=inst.params.cost_multiplier,
            ).total_inr
            if sig_est / max(1.0, c_est) > best_sig / best_cost:
                best_sig = sig_est
                best_cost = c_est
        if best_sig > 0.0:
            alts.append(
                AlternativeSite(
                    site_idx=j_idx,
                    site_id=arrs.cand_ids[j_idx],
                    estimated_sigma_gain=float(best_sig),
                    estimated_open_cost_inr=float(best_cost),
                    gain_per_lakh_inr=float((best_sig / best_cost) * inr_per_lakh),
                )
            )
    alts.sort(key=lambda a: -a.gain_per_lakh_inr)

    return SiteExplanation(
        site_idx=site_idx,
        site_id=site_id,
        is_open=is_open,
        charger_mix=charger_mix,
        grid_tier=tier,
        site_cost_inr=float(cost_tot),
        cost_breakdown_inr=cost_bd,
        marginal_sigma_kwh=float(marg_sig),
        marginal_gain_per_lakh_inr=float(gain_per_lakh),
        lp_dual_per_kwh=float(lp_dual),
        binding_constraints=binding,
        alternatives=alts[:top_alternatives],
        bootstrap_inclusion_freq=bootstrap_inclusion_freq,
    )
