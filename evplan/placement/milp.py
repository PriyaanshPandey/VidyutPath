"""Exact MILP solver (A2 via highspy), LP relaxation (A2b), OR-Tools cross-check, and XS brute-force oracle (METHODOLOGY §7)."""

from __future__ import annotations

import itertools
import time
from typing import Any

import highspy
import numpy as np
from ortools.linear_solver import pywraplp
from scipy import sparse

from evplan.costs import site_cost
from evplan.placement.evaluate import (
    _existing_supply_matrix,
    _group_demand_matrix,
    _type_group_compat,
    evaluate,
    solve_joint_flow_with_residual,
)
from evplan.placement.models import PlacementInstance, PlacementResult


def _build_site_tier_costs(inst: PlacementInstance) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return `(c_site[i], c_grid[i, m], tier_kw_cap[m])` arrays from config."""
    n_cand = len(inst.candidates)
    tiers = sorted(inst.cfg.costs.grid_tiers, key=lambda t: t.tier)
    n_tiers = len(tiers)
    c_site = np.zeros(n_cand, dtype=float)
    c_grid = np.zeros((n_cand, n_tiers), dtype=float)
    tier_kw = np.array([float(t.kw_cap) for t in tiers], dtype=float)

    for i_idx, cand in inst.candidates.reset_index(drop=True).iterrows():
        ptype = str(cand.get("parcel_type", "default"))
        gdist = float(cand.get("grid_dist_m", 0.0))
        rmult = float(cand.get("region_multiplier", 1.0))
        for m_idx, tspec in enumerate(tiers):
            bd = site_cost(
                parcel_type=ptype,
                grid_dist_m=gdist,
                tier=int(tspec.tier),
                charger_counts={},
                cfg=inst.cfg,
                region_multiplier=rmult,
                cost_multiplier=inst.params.cost_multiplier,
            )
            c_site[i_idx] = bd.site_inr
            c_grid[i_idx, m_idx] = bd.grid_inr
    return c_site, c_grid, tier_kw


def _solve_highs_milp_core(
    inst: PlacementInstance,
    *,
    time_limit_s: float,
    seed: int,
    mip_gap: float,
    relax_integers: bool = False,
    enforce_cov_floor: bool = True,
    min_o1_rhs: float | None = None,
    minimize_cost: bool = False,
) -> tuple[
    dict[int, int],
    dict[tuple[int, int], int],
    dict[int, int],
    float | None,
    str,
    float | None,
    dict[str, Any],
]:
    """Construct and solve the C1-C9 MILP (or LP relaxation) via highspy."""
    a_ex, a_cand = inst.decay_matrices()
    d_hg = _group_demand_matrix(inst)
    s_jg = _existing_supply_matrix(inst)
    compat = _type_group_compat(inst)

    n_cells, n_groups = d_hg.shape
    n_ex = len(inst.existing)
    n_cand = len(inst.candidates)
    n_types = len(inst.types)
    tiers = sorted(inst.cfg.costs.grid_tiers, key=lambda t: t.tier)
    n_tiers = len(tiers)

    q_k = inst.types["q_kwh_day"].to_numpy(dtype=float)
    p_k = inst.types["power_kw"].to_numpy(dtype=float)
    c_eq_k = inst.types["c_eq_inr"].to_numpy(dtype=float) * inst.params.cost_multiplier
    bays_i = (
        inst.candidates["bays_max"].to_numpy(dtype=int)
        if "bays_max" in inst.candidates.columns
        else np.full(n_cand, 8, dtype=int)
    )
    max_ik = np.minimum(
        bays_i[:, None],
        inst.types["max_units_per_site"].to_numpy(dtype=int)[None, :]
        if "max_units_per_site" in inst.types.columns
        else np.full((1, n_types), 12, dtype=int),
    )

    c_site, c_grid, tier_kw = _build_site_tier_costs(inst)

    coo_ex = a_ex.tocoo()
    ex_mask = coo_ex.data > 0.0
    ex_h, ex_j, ex_a = coo_ex.row[ex_mask], coo_ex.col[ex_mask], coo_ex.data[ex_mask]
    nnz_ex = len(ex_a)

    coo_ca = a_cand.tocoo()
    ca_mask = coo_ca.data > 0.0
    ca_h, ca_i, ca_a = coo_ca.row[ca_mask], coo_ca.col[ca_mask], coo_ca.data[ca_mask]
    nnz_ca = len(ca_a)

    pop_h = (
        inst.cells["pop"].to_numpy(dtype=float)
        if "pop" in inst.cells.columns
        else np.ones(n_cells, dtype=float)
    )
    tau_csr = inst.tau.tocsr()
    ex_cov_bar = np.zeros(n_cells, dtype=float)
    if n_ex > 0:
        tau_ex_coo = tau_csr[:, :n_ex].tocoo()
        ex_hit = tau_ex_coo.data <= inst.params.tau0_min + 1e-9
        if np.any(ex_hit):
            ex_cov_bar[tau_ex_coo.row[ex_hit]] = 1.0

    cand_cov_reach: list[list[int]] = [[] for _ in range(n_cells)]
    if n_cand > 0:
        tau_ca_coo = tau_csr[:, n_ex : n_ex + n_cand].tocoo()
        ca_hit = tau_ca_coo.data <= inst.params.tau0_min + 1e-9
        for h_r, i_c in zip(tau_ca_coo.row[ca_hit], tau_ca_coo.col[ca_hit], strict=False):
            cand_cov_reach[int(h_r)].append(int(i_c))

    # Variable offsets
    off_o = 0
    off_n = off_o + n_cand
    off_g = off_n + n_cand * n_types
    off_x_ex = off_g + n_cand * n_tiers
    off_x_ca = off_x_ex + nnz_ex * n_groups
    off_q = off_x_ca + nnz_ca * n_groups

    q_meta: list[tuple[int, int, int]] = []
    q_lookup: dict[tuple[int, int, int], int] = {}
    for i_idx in range(n_cand):
        for k_idx in range(n_types):
            for g_idx in range(n_groups):
                if compat[k_idx, g_idx]:
                    vid = off_q + len(q_meta)
                    q_lookup[(i_idx, k_idx, g_idx)] = vid
                    q_meta.append((i_idx, k_idx, g_idx))

    off_c_cov = off_q + len(q_meta)
    off_s_cov = off_c_cov + (n_cells if enforce_cov_floor else 0)
    n_vars = off_s_cov + (1 if enforce_cov_floor else 0)

    h = highspy.Highs()
    h.setOptionValue("output_flag", False)
    h.setOptionValue("time_limit", float(time_limit_s))
    h.setOptionValue("mip_rel_gap", float(mip_gap))
    h.setOptionValue("random_seed", int(seed))
    h.setOptionValue("threads", int(inst.cfg.solver.threads))

    inf = highspy.kHighsInf
    col_cost = np.zeros(n_vars, dtype=float)
    col_lower = np.zeros(n_vars, dtype=float)
    col_upper = np.full(n_vars, inf, dtype=float)
    integrality = np.full(n_vars, highspy.HighsVarType.kContinuous, dtype=object)

    # Set bounds & integrality
    for i_idx in range(n_cand):
        col_upper[off_o + i_idx] = 1.0
        if not relax_integers:
            integrality[off_o + i_idx] = highspy.HighsVarType.kInteger
        for k_idx in range(n_types):
            vid = off_n + i_idx * n_types + k_idx
            col_upper[vid] = float(max_ik[i_idx, k_idx])
            if not relax_integers:
                integrality[vid] = highspy.HighsVarType.kInteger
        for m_idx in range(n_tiers):
            vid = off_g + i_idx * n_tiers + m_idx
            col_upper[vid] = 1.0
            if not relax_integers:
                integrality[vid] = highspy.HighsVarType.kInteger

    if enforce_cov_floor:
        for h_idx in range(n_cells):
            col_upper[off_c_cov + h_idx] = 1.0
            if not relax_integers:
                integrality[off_c_cov + h_idx] = highspy.HighsVarType.kInteger

    # Objective coefficients
    if minimize_cost:
        for i_idx in range(n_cand):
            col_cost[off_o + i_idx] = c_site[i_idx]
            for m_idx in range(n_tiers):
                col_cost[off_g + i_idx * n_tiers + m_idx] = c_grid[i_idx, m_idx]
            for k_idx in range(n_types):
                col_cost[off_n + i_idx * n_types + k_idx] = c_eq_k[k_idx]
    else:
        # Maximize O1 = sum a * x  <=> minimize -sum a * x
        if nnz_ex > 0:
            col_cost[off_x_ex : off_x_ex + nnz_ex * n_groups] = np.repeat(-ex_a, n_groups)
        if nnz_ca > 0:
            col_cost[off_x_ca : off_x_ca + nnz_ca * n_groups] = np.repeat(-ca_a, n_groups)
        if enforce_cov_floor:
            col_cost[off_s_cov] = float(inst.params.cov_slack_penalty)

    # Build sparse constraint rows
    r_idx_list: list[int] = []
    c_idx_list: list[int] = []
    v_list: list[float] = []
    row_lo: list[float] = []
    row_hi: list[float] = []

    def _add_row(cols_v: list[int], vals_v: list[float], lo: float, hi: float) -> None:
        r_id = len(row_lo)
        r_idx_list.extend([r_id] * len(cols_v))
        c_idx_list.extend(cols_v)
        v_list.extend(vals_v)
        row_lo.append(lo)
        row_hi.append(hi)

    # C1: sum_f x_{hfg} <= d_{hg}
    cell_grp_edges_ex: dict[tuple[int, int], list[int]] = {}
    for e_id, h_id in enumerate(ex_h):
        for g_id in range(n_groups):
            cell_grp_edges_ex.setdefault((int(h_id), g_id), []).append(
                off_x_ex + e_id * n_groups + g_id
            )
    cell_grp_edges_ca: dict[tuple[int, int], list[int]] = {}
    for e_id, h_id in enumerate(ca_h):
        for g_id in range(n_groups):
            cell_grp_edges_ca.setdefault((int(h_id), g_id), []).append(
                off_x_ca + e_id * n_groups + g_id
            )

    for h_id in range(n_cells):
        for g_id in range(n_groups):
            cols_c1 = cell_grp_edges_ex.get((h_id, g_id), []) + cell_grp_edges_ca.get(
                (h_id, g_id), []
            )
            if cols_c1:
                _add_row(cols_c1, [1.0] * len(cols_c1), -inf, float(d_hg[h_id, g_id]))

    # C2: sum_h x_{hjg} <= S_{jg}
    ex_grp_edges: dict[tuple[int, int], list[int]] = {}
    for e_id, j_id in enumerate(ex_j):
        for g_id in range(n_groups):
            ex_grp_edges.setdefault((int(j_id), g_id), []).append(off_x_ex + e_id * n_groups + g_id)
    for j_id in range(n_ex):
        for g_id in range(n_groups):
            cols_c2 = ex_grp_edges.get((j_id, g_id), [])
            if cols_c2:
                _add_row(cols_c2, [1.0] * len(cols_c2), -inf, float(s_jg[j_id, g_id]))

    # C3a: sum_h x_{hig} - sum_{k in K_g} q_{ikg} <= 0
    ca_grp_edges: dict[tuple[int, int], list[int]] = {}
    for e_id, i_id in enumerate(ca_i):
        for g_id in range(n_groups):
            ca_grp_edges.setdefault((int(i_id), g_id), []).append(off_x_ca + e_id * n_groups + g_id)
    for i_id in range(n_cand):
        for g_id in range(n_groups):
            cols_c3a = list(ca_grp_edges.get((i_id, g_id), []))
            vals_c3a = [1.0] * len(cols_c3a)
            for k_id in range(n_types):
                if (i_id, k_id, g_id) in q_lookup:
                    cols_c3a.append(q_lookup[(i_id, k_id, g_id)])
                    vals_c3a.append(-1.0)
            if cols_c3a:
                _add_row(cols_c3a, vals_c3a, -inf, 0.0)

    # C3b: sum_{g in G_k} q_{ikg} - Q_k n_{ik} <= 0
    for i_id in range(n_cand):
        for k_id in range(n_types):
            q_cols = [
                q_lookup[(i_id, k_id, g_id)]
                for g_id in range(n_groups)
                if (i_id, k_id, g_id) in q_lookup
            ]
            if q_cols:
                _add_row(
                    q_cols + [off_n + i_id * n_types + k_id],
                    [1.0] * len(q_cols) + [-float(q_k[k_id])],
                    -inf,
                    0.0,
                )

    # C4 & C9: bays, grid tier kW capacity, and sum_m g_{im} = o_i
    for i_id in range(n_cand):
        n_cols = [off_n + i_id * n_types + k_id for k_id in range(n_types)]
        _add_row(n_cols + [off_o + i_id], [1.0] * n_types + [-float(bays_i[i_id])], -inf, 0.0)
        g_cols = [off_g + i_id * n_tiers + m_id for m_id in range(n_tiers)]
        _add_row(
            n_cols + g_cols,
            [float(p_k[k_id]) for k_id in range(n_types)]
            + [-float(tier_kw[m_id]) for m_id in range(n_tiers)],
            -inf,
            0.0,
        )
        _add_row(g_cols + [off_o + i_id], [1.0] * n_tiers + [-1.0], 0.0, 0.0)

        # C9 per-type max when o_i = 0
        for k_id in range(n_types):
            _add_row(
                [off_n + i_id * n_types + k_id, off_o + i_id],
                [1.0, -float(max_ik[i_id, k_id])],
                -inf,
                0.0,
            )

    # C5: Budget constraint
    b_cols: list[int] = []
    b_vals: list[float] = []
    for i_id in range(n_cand):
        b_cols.append(off_o + i_id)
        b_vals.append(c_site[i_id])
        for m_id in range(n_tiers):
            b_cols.append(off_g + i_id * n_tiers + m_id)
            b_vals.append(c_grid[i_id, m_id])
        for k_id in range(n_types):
            b_cols.append(off_n + i_id * n_types + k_id)
            b_vals.append(c_eq_k[k_id])
    if b_cols:
        _add_row(b_cols, b_vals, -inf, float(inst.budget))

    # C7: Coverage floor with slack s_cov >= 0
    if enforce_cov_floor and n_cells > 0:
        for h_id in range(n_cells):
            cols_c7 = [off_c_cov + h_id] + [off_o + i_id for i_id in cand_cov_reach[h_id]]
            vals_c7 = [1.0] + [-1.0] * len(cand_cov_reach[h_id])
            _add_row(cols_c7, vals_c7, -inf, float(ex_cov_bar[h_id]))
        tot_pop = float(np.sum(pop_h))
        if tot_pop > 0.0:
            floor_cols = [off_c_cov + h_id for h_id in range(n_cells)] + [off_s_cov]
            floor_vals = [float(pop_h[h_id]) for h_id in range(n_cells)] + [1.0]
            _add_row(floor_cols, floor_vals, float(inst.params.eps_cov) * tot_pop, inf)

    # Stage 2 lexicographic O1 >= min_o1_rhs constraint
    if min_o1_rhs is not None and (nnz_ex > 0 or nnz_ca > 0):
        o1_cols = list(range(off_x_ex, off_x_ex + nnz_ex * n_groups)) + list(
            range(off_x_ca, off_x_ca + nnz_ca * n_groups)
        )
        o1_vals = np.concatenate(
            [
                np.repeat(ex_a, n_groups) if nnz_ex > 0 else np.zeros(0),
                np.repeat(ca_a, n_groups) if nnz_ca > 0 else np.zeros(0),
            ]
        ).tolist()
        _add_row(o1_cols, o1_vals, float(min_o1_rhs), inf)

    # Register model in HiGHS using CSR matrix (addRows requires row-wise CSR)
    a_csr = sparse.csr_matrix(
        (
            np.array(v_list, dtype=float),
            (np.array(r_idx_list, dtype=int), np.array(c_idx_list, dtype=int)),
        ),
        shape=(len(row_lo), n_vars),
    )

    h.addVars(n_vars, col_lower, col_upper)
    h.changeColsCost(n_vars, np.arange(n_vars, dtype=np.int32), col_cost)
    if not relax_integers:
        int_idx = np.where(integrality == highspy.HighsVarType.kInteger)[0].astype(np.int32)
        if len(int_idx) > 0:
            h.changeColsIntegrality(
                len(int_idx),
                int_idx,
                np.full(len(int_idx), int(highspy.HighsVarType.kInteger), dtype=np.uint8),
            )
    h.addRows(
        len(row_lo),
        np.array(row_lo, dtype=float),
        np.array(row_hi, dtype=float),
        a_csr.nnz,
        a_csr.indptr.astype(np.int32),
        a_csr.indices.astype(np.int32),
        a_csr.data.astype(float),
    )
    h.run()

    model_status = h.getModelStatus()
    sol = h.getSolution()
    info = h.getInfo()

    status_map = {
        highspy.HighsModelStatus.kOptimal: "OPTIMAL",
        highspy.HighsModelStatus.kTimeLimit: "TIME_LIMIT",
        highspy.HighsModelStatus.kInfeasible: "INFEASIBLE",
    }
    status_str = status_map.get(
        model_status, str(model_status).replace("HighsModelStatus.k", "").upper()
    )

    col_val = np.asarray(sol.col_value, dtype=float)
    if len(col_val) != n_vars:
        return {}, {}, {}, None, status_str, None, {}

    o_out: dict[int, int] = {}
    n_out: dict[tuple[int, int], int] = {}
    t_out: dict[int, int] = {}
    for i_id in range(n_cand):
        if col_val[off_o + i_id] > 0.5:
            o_out[i_id] = 1
            best_m = int(np.argmax(col_val[off_g + i_id * n_tiers : off_g + (i_id + 1) * n_tiers]))
            t_out[i_id] = int(tiers[best_m].tier)
            for k_id in range(n_types):
                cnt = int(round(col_val[off_n + i_id * n_types + k_id]))
                if cnt > 0:
                    n_out[(i_id, k_id)] = cnt

    mip_gap_val = (
        float(info.mip_gap) if hasattr(info, "mip_gap") and np.isfinite(info.mip_gap) else None
    )
    best_bound = (
        float(-info.mip_dual_bound)
        if hasattr(info, "mip_dual_bound")
        and np.isfinite(info.mip_dual_bound)
        and not minimize_cost
        else None
    )
    extra: dict[str, Any] = {
        "cov_slack_var": float(col_val[off_s_cov]) if enforce_cov_floor else 0.0,
        "lp_duals": np.asarray(sol.row_dual, dtype=float) if relax_integers else None,
        "lp_obj_bound": float(-info.objective_function_value) if relax_integers else best_bound,
    }
    return o_out, n_out, t_out, best_bound, status_str, mip_gap_val, extra


class MILPPlacer:
    """A2: Exact MILP placer via HiGHS with lexicographic O1->O4 drive and coverage slack."""

    name = "A2_milp"

    def __init__(
        self,
        *,
        enforce_cov_floor: bool = True,
        lexicographic_min_cost: bool = True,
        mip_gap_override: float | None = None,
    ) -> None:
        self.enforce_cov_floor = enforce_cov_floor
        self.lexicographic_min_cost = lexicographic_min_cost
        self.mip_gap_override = mip_gap_override

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float = 60.0,
        seed: int = 0,
    ) -> PlacementResult:
        t0 = time.perf_counter()
        if len(inst.candidates) == 0 or inst.budget <= 0.0:
            return evaluate(
                inst, {}, {}, {}, status="OPTIMAL", gap=0.0, runtime_s=time.perf_counter() - t0
            )

        mip_gap = float(
            self.mip_gap_override if self.mip_gap_override is not None else inst.cfg.solver.mip_gap
        )
        stage1_lim = 0.75 * time_limit_s if self.lexicographic_min_cost else time_limit_s
        o1_o, o1_n, o1_t, best_bound, status, gap, extra = _solve_highs_milp_core(
            inst,
            time_limit_s=stage1_lim,
            seed=seed,
            mip_gap=mip_gap,
            enforce_cov_floor=self.enforce_cov_floor,
        )
        res1 = evaluate(
            inst, o1_o, o1_n, o1_t, status=status, gap=gap, runtime_s=time.perf_counter() - t0
        )
        res1.extra.update(extra)
        if best_bound is not None:
            res1.extra["best_bound_o1"] = best_bound

        if not self.lexicographic_min_cost or status == "INFEASIBLE":
            return res1

        # Stage 2: fix O1 >= (1 - rel_tol) * O1* and minimize spend O4 (D-020)
        rel_tol = float(inst.cfg.solver.lexicographic_rel_tol)
        min_rhs = (1.0 - rel_tol) * res1.objective["O1_sigma"]
        rem_time = max(1.0, time_limit_s - (time.perf_counter() - t0))
        o2_o, o2_n, o2_t, _, st2, _, extra2 = _solve_highs_milp_core(
            inst,
            time_limit_s=rem_time,
            seed=seed,
            mip_gap=mip_gap,
            enforce_cov_floor=self.enforce_cov_floor,
            min_o1_rhs=min_rhs,
            minimize_cost=True,
        )
        if o2_o or st2 == "OPTIMAL":
            res2 = evaluate(
                inst, o2_o, o2_n, o2_t, status=status, gap=gap, runtime_s=time.perf_counter() - t0
            )
            if (
                not res2.extra.get("violations")
                and res2.objective["O1_sigma"] >= min_rhs - 1e-4
                and res2.spend <= res1.spend + 1e-2
            ):
                res2.extra.update(extra2)
                if best_bound is not None:
                    res2.extra["best_bound_o1"] = best_bound
                return res2
        return res1


class LPRelaxationPlacer:
    """A2b: Continuous LP relaxation upper bound, dual shadow prices, and threshold rounding."""

    name = "A2b_lp_relax"

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float = 30.0,
        seed: int = 0,
    ) -> PlacementResult:
        t0 = time.perf_counter()
        _, _, _, _, status, _, extra = _solve_highs_milp_core(
            inst,
            time_limit_s=time_limit_s,
            seed=seed,
            mip_gap=0.0,
            relax_integers=True,
            enforce_cov_floor=False,
        )
        # Round greedily using LazyGreedyPlacer as repair while reporting LP upper bound
        from evplan.placement.greedy import LazyGreedyPlacer

        rounded = LazyGreedyPlacer().solve(inst, time_limit_s=time_limit_s, seed=seed)
        rounded.status = f"LP_BOUND:{status}"
        rounded.extra["lp_upper_bound"] = extra.get("lp_obj_bound")
        rounded.extra["lp_duals"] = extra.get("lp_duals")
        rounded.runtime_s = time.perf_counter() - t0
        return rounded


def solve_ortools_crosscheck(
    inst: PlacementInstance, *, time_limit_s: float = 30.0
) -> PlacementResult:
    """Cross-check MILP A2 using OR-Tools SCIP/CBC solver (P05 §1)."""
    t0 = time.perf_counter()
    solver = pywraplp.Solver.CreateSolver("SCIP") or pywraplp.Solver.CreateSolver("CBC")
    if solver is None:
        return evaluate(
            inst, {}, {}, {}, status="ORTOOLS_UNAVAILABLE", runtime_s=time.perf_counter() - t0
        )

    solver.SetTimeLimit(int(time_limit_s * 1000))
    a_ex, a_cand = inst.decay_matrices()
    d_hg = _group_demand_matrix(inst)
    s_jg = _existing_supply_matrix(inst)
    compat = _type_group_compat(inst)

    n_cells, n_groups = d_hg.shape
    n_ex, n_cand, n_types = len(inst.existing), len(inst.candidates), len(inst.types)
    tiers = sorted(inst.cfg.costs.grid_tiers, key=lambda t: t.tier)
    n_tiers = len(tiers)
    q_k = inst.types["q_kwh_day"].to_numpy(dtype=float)
    p_k = inst.types["power_kw"].to_numpy(dtype=float)
    c_eq_k = inst.types["c_eq_inr"].to_numpy(dtype=float) * inst.params.cost_multiplier
    bays_i = inst.candidates["bays_max"].to_numpy(dtype=int)
    max_ik = np.minimum(
        bays_i[:, None], inst.types["max_units_per_site"].to_numpy(dtype=int)[None, :]
    )
    c_site, c_grid, tier_kw = _build_site_tier_costs(inst)

    o_v = [solver.IntVar(0, 1, f"o_{i}") for i in range(n_cand)]
    n_v = [
        [solver.IntVar(0, int(max_ik[i, k]), f"n_{i}_{k}") for k in range(n_types)]
        for i in range(n_cand)
    ]
    g_v = [[solver.IntVar(0, 1, f"g_{i}_{m}") for m in range(n_tiers)] for i in range(n_cand)]
    q_v = {
        (i, k, g): solver.NumVar(0.0, solver.infinity(), f"q_{i}_{k}_{g}")
        for i in range(n_cand)
        for k in range(n_types)
        for g in range(n_groups)
        if compat[k, g]
    }

    coo_ex = a_ex.tocoo()
    ex_m = coo_ex.data > 0.0
    ex_h, ex_j, ex_a = coo_ex.row[ex_m], coo_ex.col[ex_m], coo_ex.data[ex_m]
    coo_ca = a_cand.tocoo()
    ca_m = coo_ca.data > 0.0
    ca_h, ca_i, ca_a = coo_ca.row[ca_m], coo_ca.col[ca_m], coo_ca.data[ca_m]

    x_ex = [
        [solver.NumVar(0.0, solver.infinity(), f"xe_{e}_{g}") for g in range(n_groups)]
        for e in range(len(ex_a))
    ]
    x_ca = [
        [solver.NumVar(0.0, solver.infinity(), f"xc_{e}_{g}") for g in range(n_groups)]
        for e in range(len(ca_a))
    ]

    obj = solver.Objective()
    for e, a in enumerate(ex_a):
        for g in range(n_groups):
            obj.SetCoefficient(x_ex[e][g], float(a))
    for e, a in enumerate(ca_a):
        for g in range(n_groups):
            obj.SetCoefficient(x_ca[e][g], float(a))
    obj.SetMaximization()

    # C1
    for h_id in range(n_cells):
        for g_id in range(n_groups):
            ct = solver.Constraint(-solver.infinity(), float(d_hg[h_id, g_id]))
            for e, h_e in enumerate(ex_h):
                if h_e == h_id:
                    ct.SetCoefficient(x_ex[e][g_id], 1.0)
            for e, h_e in enumerate(ca_h):
                if h_e == h_id:
                    ct.SetCoefficient(x_ca[e][g_id], 1.0)

    # C2
    for j_id in range(n_ex):
        for g_id in range(n_groups):
            ct = solver.Constraint(-solver.infinity(), float(s_jg[j_id, g_id]))
            for e, j_e in enumerate(ex_j):
                if j_e == j_id:
                    ct.SetCoefficient(x_ex[e][g_id], 1.0)

    # C3, C4, C9
    for i_id in range(n_cand):
        for g_id in range(n_groups):
            ct = solver.Constraint(-solver.infinity(), 0.0)
            for e, i_e in enumerate(ca_i):
                if i_e == i_id:
                    ct.SetCoefficient(x_ca[e][g_id], 1.0)
            for k_id in range(n_types):
                if (i_id, k_id, g_id) in q_v:
                    ct.SetCoefficient(q_v[(i_id, k_id, g_id)], -1.0)

        for k_id in range(n_types):
            ct_q = solver.Constraint(-solver.infinity(), 0.0)
            ct_q.SetCoefficient(n_v[i_id][k_id], -float(q_k[k_id]))
            for g_id in range(n_groups):
                if (i_id, k_id, g_id) in q_v:
                    ct_q.SetCoefficient(q_v[(i_id, k_id, g_id)], 1.0)
            ct_n = solver.Constraint(-solver.infinity(), 0.0)
            ct_n.SetCoefficient(n_v[i_id][k_id], 1.0)
            ct_n.SetCoefficient(o_v[i_id], -float(max_ik[i_id, k_id]))

        ct_bays = solver.Constraint(-solver.infinity(), 0.0)
        ct_bays.SetCoefficient(o_v[i_id], -float(bays_i[i_id]))
        ct_kw = solver.Constraint(-solver.infinity(), 0.0)
        ct_tier = solver.Constraint(0.0, 0.0)
        ct_tier.SetCoefficient(o_v[i_id], -1.0)
        for k_id in range(n_types):
            ct_bays.SetCoefficient(n_v[i_id][k_id], 1.0)
            ct_kw.SetCoefficient(n_v[i_id][k_id], float(p_k[k_id]))
        for m_id in range(n_tiers):
            ct_kw.SetCoefficient(g_v[i_id][m_id], -float(tier_kw[m_id]))
            ct_tier.SetCoefficient(g_v[i_id][m_id], 1.0)

    # C5 Budget
    ct_bud = solver.Constraint(-solver.infinity(), float(inst.budget))
    for i_id in range(n_cand):
        ct_bud.SetCoefficient(o_v[i_id], float(c_site[i_id]))
        for m_id in range(n_tiers):
            ct_bud.SetCoefficient(g_v[i_id][m_id], float(c_grid[i_id, m_id]))
        for k_id in range(n_types):
            ct_bud.SetCoefficient(n_v[i_id][k_id], float(c_eq_k[k_id]))

    st_code = solver.Solve()
    status_str = "OPTIMAL" if st_code == pywraplp.Solver.OPTIMAL else "FEASIBLE"
    o_out: dict[int, int] = {}
    n_out: dict[tuple[int, int], int] = {}
    t_out: dict[int, int] = {}
    for i_id in range(n_cand):
        if o_v[i_id].solution_value() > 0.5:
            o_out[i_id] = 1
            best_m = max(range(n_tiers), key=lambda m: g_v[i_id][m].solution_value())
            t_out[i_id] = int(tiers[best_m].tier)
            for k_id in range(n_types):
                cnt = int(round(n_v[i_id][k_id].solution_value()))
                if cnt > 0:
                    n_out[(i_id, k_id)] = cnt

    return evaluate(
        inst, o_out, n_out, t_out, status=status_str, runtime_s=time.perf_counter() - t0
    )


def brute_force_xs_oracle(inst: PlacementInstance) -> PlacementResult:
    """Exact exhaustive integer enumeration oracle for tiny XS instances (O-01 verification).

    Enumerates all feasible `(n_{ik})` assignments within budget and site limits,
    evaluating each via shared `evaluate()`. Designed for instances with `<= 4` candidates
    and `<= 2` types (`(max_u+1)^(|I|*|K|) <= ~2500`).
    """
    t0 = time.perf_counter()
    n_cand = len(inst.candidates)
    n_types = len(inst.types)
    tiers = sorted(inst.cfg.costs.grid_tiers, key=lambda t: t.tier)
    p_k = inst.types["power_kw"].to_numpy(dtype=float)
    bays_i = inst.candidates["bays_max"].to_numpy(dtype=int)
    max_ik = np.minimum(
        bays_i[:, None], inst.types["max_units_per_site"].to_numpy(dtype=int)[None, :]
    )
    c_site, c_grid, tier_kw = _build_site_tier_costs(inst)
    c_eq_k = inst.types["c_eq_inr"].to_numpy(dtype=float) * inst.params.cost_multiplier

    # Build per-site feasible (unit_tuple, best_tier, site_cost) options
    site_options: list[list[tuple[tuple[int, ...], int, float]]] = []
    for i_id in range(n_cand):
        opts: list[tuple[tuple[int, ...], int, float]] = [(tuple([0] * n_types), 0, 0.0)]
        ranges = [range(int(max_ik[i_id, k]) + 1) for k in range(n_types)]
        for comb in itertools.product(*ranges):
            tot_u = sum(comb)
            if tot_u == 0 or tot_u > int(bays_i[i_id]):
                continue
            tot_kw = sum(comb[k] * float(p_k[k]) for k in range(n_types))
            best_t: int | None = None
            best_cost = float("inf")
            for m_id, tspec in enumerate(tiers):
                if tot_kw <= float(tier_kw[m_id]) + 1e-6:
                    cost = (
                        c_site[i_id]
                        + c_grid[i_id, m_id]
                        + sum(comb[k] * float(c_eq_k[k]) for k in range(n_types))
                    )
                    if cost < best_cost:
                        best_cost = cost
                        best_t = int(tspec.tier)
            if best_t is not None and best_cost <= inst.budget + 1e-6:
                opts.append((comb, best_t, best_cost))
        site_options.append(opts)

    a_ex, a_cand = inst.decay_matrices()
    best_o: dict[int, int] = {}
    best_n: dict[tuple[int, int], int] = {}
    best_tiers: dict[int, int] = {}
    best_o1, _, _, _, _ = solve_joint_flow_with_residual(
        inst, {}, a_ex=a_ex, a_cand=a_cand, compute_sigma_0=False
    )
    best_spend = 0.0

    def _search(
        idx: int, spend_so_far: float, chosen: list[tuple[tuple[int, ...], int, float]]
    ) -> None:
        nonlocal best_o, best_n, best_tiers, best_o1, best_spend
        if idx == n_cand:
            o_d: dict[int, int] = {}
            n_d: dict[tuple[int, int], int] = {}
            t_d: dict[int, int] = {}
            for i_id, (comb, tier_v, _) in enumerate(chosen):
                if sum(comb) > 0:
                    o_d[i_id] = 1
                    t_d[i_id] = tier_v
                    for k_id, cnt in enumerate(comb):
                        if cnt > 0:
                            n_d[(i_id, k_id)] = cnt
            o1, _, _, _, _ = solve_joint_flow_with_residual(
                inst, n_d, a_ex=a_ex, a_cand=a_cand, compute_sigma_0=False
            )
            if o1 > best_o1 + 1e-6 or (
                abs(o1 - best_o1) <= 1e-6 and spend_so_far < best_spend - 1e-4
            ):
                best_o1 = o1
                best_spend = spend_so_far
                best_o, best_n, best_tiers = o_d, n_d, t_d
            return
        for opt in site_options[idx]:
            if spend_so_far + opt[2] <= inst.budget + 1e-6:
                chosen.append(opt)
                _search(idx + 1, spend_so_far + opt[2], chosen)
                chosen.pop()

    _search(0, 0.0, [])
    return evaluate(
        inst,
        best_o,
        best_n,
        best_tiers,
        status="ORACLE_OPTIMAL",
        runtime_s=time.perf_counter() - t0,
    )
