"""Single source of objective truth `evaluate()` for all placement algorithms (METHODOLOGY §7, §14)."""

from __future__ import annotations

import numpy as np
from scipy import sparse
from scipy.optimize import linprog

from evplan.costs import Ledger, get_grid_tier, site_cost
from evplan.exceptions import SolverError
from evplan.gap.access import compute_e2sfca
from evplan.placement.models import Increment, PlacementInstance, PlacementResult


def _group_demand_matrix(inst: PlacementInstance) -> np.ndarray:
    cols = []
    for g in inst.groups:
        col = f"d_{g}"
        if col in inst.cells.columns:
            cols.append(inst.cells[col].to_numpy(dtype=float))
        else:
            cols.append(np.zeros(len(inst.cells), dtype=float))
    return np.column_stack(cols) if cols else np.zeros((len(inst.cells), 0), dtype=float)


def _existing_supply_matrix(inst: PlacementInstance) -> np.ndarray:
    if inst.existing.empty:
        return np.zeros((0, len(inst.groups)), dtype=float)
    cols = []
    for g in inst.groups:
        col = f"S_{g}"
        if col in inst.existing.columns:
            cols.append(inst.existing[col].to_numpy(dtype=float))
        else:
            cols.append(np.zeros(len(inst.existing), dtype=float))
    return np.column_stack(cols)


def _type_group_compat(inst: PlacementInstance) -> np.ndarray:
    """Boolean `(n_types, n_groups)` compatibility matrix."""
    n_types = len(inst.types)
    n_groups = len(inst.groups)
    mat = np.zeros((n_types, n_groups), dtype=bool)
    grp_to_idx = {g: idx for idx, g in enumerate(inst.groups)}
    for k_idx, row in inst.types.reset_index(drop=True).iterrows():
        raw_grps = row["groups"]
        grps = raw_grps if isinstance(raw_grps, (list, tuple, set)) else str(raw_grps).split(",")
        for g in grps:
            gs = str(g).strip()
            if gs in grp_to_idx:
                mat[k_idx, grp_to_idx[gs]] = True
    return mat


def compute_site_costs_and_ledger(
    inst: PlacementInstance,
    o: dict[int, int],
    n: dict[tuple[int, int], int],
    grid_tier: dict[int, int],
) -> tuple[float, Ledger, list[str]]:
    """Compute exact cost ledger and verify C4/C5 feasibility flags."""
    ledger = Ledger()
    violations: list[str] = []
    type_names = inst.types["charger_type"].tolist()
    type_kw = inst.types["power_kw"].to_numpy(dtype=float)

    for i_idx, is_open in sorted(o.items()):
        if not is_open:
            continue
        cand = inst.candidates.iloc[i_idx]
        site_id = str(cand["site_id"])
        parcel_type = str(cand.get("parcel_type", "default"))
        grid_dist_m = float(cand.get("grid_dist_m", 0.0))
        reg_mult = float(cand.get("region_multiplier", 1.0))
        bays_max = int(cand.get("bays_max", 8))
        tier = int(grid_tier.get(i_idx, 0))

        counts_by_name: dict[str, int] = {}
        total_units = 0
        total_kw = 0.0
        for k_idx, cname in enumerate(type_names):
            cnt = int(n.get((i_idx, k_idx), 0))
            if cnt > 0:
                counts_by_name[cname] = cnt
                total_units += cnt
                total_kw += cnt * float(type_kw[k_idx])
                max_k = int(inst.types.iloc[k_idx].get("max_units_per_site", bays_max))
                if cnt > max_k:
                    violations.append(f"C9_site_{i_idx}_type_{cname}")

        if total_units > bays_max:
            violations.append(f"C4_bays_site_{i_idx}")

        g_spec = get_grid_tier(inst.cfg.costs, tier)
        if total_kw > g_spec.kw_cap + 1e-6:
            violations.append(f"C4_grid_kw_site_{i_idx}_tier_{tier}")

        bd = site_cost(
            parcel_type=parcel_type,
            grid_dist_m=grid_dist_m,
            tier=tier,
            charger_counts=counts_by_name,
            cfg=inst.cfg,
            region_multiplier=reg_mult,
            cost_multiplier=inst.params.cost_multiplier,
        )
        ledger.add_item(
            level="site",
            entity_id=site_id,
            parent_id=inst.params.region_id,
            line_item="site_civil_land",
            amount_inr=bd.site_inr,
            provenance="ASSUM",
        )
        ledger.add_item(
            level="site",
            entity_id=site_id,
            parent_id=inst.params.region_id,
            line_item="grid_connection",
            amount_inr=bd.grid_inr,
            provenance="ASSUM",
        )
        ledger.add_item(
            level="site",
            entity_id=site_id,
            parent_id=inst.params.region_id,
            line_item="equipment",
            amount_inr=bd.equipment_inr,
            provenance="ASSUM",
        )

    total_spend = ledger.total_float()
    if total_spend > inst.budget + 1e-2:
        violations.append("C5_budget_exceeded")
    return total_spend, ledger, violations


def solve_joint_flow_with_residual(
    inst: PlacementInstance,
    n: dict[tuple[int, int], int],
    *,
    a_ex: sparse.csr_matrix | None = None,
    a_cand: sparse.csr_matrix | None = None,
    compute_sigma_0: bool = True,
) -> tuple[float, float, dict[str, float], np.ndarray, np.ndarray]:
    """Solve the joint existing+new C1-C3 flow LP via HiGHS and return residual unmet demand `(n_cells, n_groups)`."""
    if a_ex is None or a_cand is None:
        a_ex, a_cand = inst.decay_matrices()

    d_hg = _group_demand_matrix(inst)
    s_jg = _existing_supply_matrix(inst)
    n_cells, n_groups = d_hg.shape
    n_ex = len(inst.existing)
    n_cand = len(inst.candidates)
    n_types = len(inst.types)
    q_k = inst.types["q_kwh_day"].to_numpy(dtype=float)
    compat = _type_group_compat(inst)

    # Identify active candidates with > 0 chargers
    active_cands = sorted({i for (i, k), cnt in n.items() if cnt > 0})
    n_act = len(active_cands)

    a_cand_act = (
        a_cand[:, active_cands].tocsr()
        if n_act > 0
        else sparse.csr_matrix((n_cells, 0), dtype=float)
    )

    # Build joint edges: existing edges then active candidate edges
    coo_ex = a_ex.tocoo()
    ex_mask = coo_ex.data > 0.0
    ex_h, ex_j, ex_a = coo_ex.row[ex_mask], coo_ex.col[ex_mask], coo_ex.data[ex_mask]
    nnz_ex = len(ex_a)

    coo_ca = a_cand_act.tocoo()
    ca_mask = coo_ca.data > 0.0
    ca_h, ca_l, ca_a = coo_ca.row[ca_mask], coo_ca.col[ca_mask], coo_ca.data[ca_mask]
    nnz_ca = len(ca_a)

    total_d = float(np.sum(d_hg))
    if total_d <= 0.0 or (nnz_ex == 0 and nnz_ca == 0):
        return (
            0.0,
            0.0,
            dict.fromkeys(inst.groups, 0.0),
            np.zeros(n_cand, dtype=float),
            d_hg.copy(),
        )

    # Compute baseline Sigma_0 (existing only) using same LP logic if needed
    # Variables:
    #   x_ex[e, g] : nnz_ex * n_groups
    #   x_ca[e, g] : nnz_ca * n_groups
    #   q[l, k, g] : only for compatible (k, g) pairs at active site l where n[i, k] > 0
    n_x_ex = nnz_ex * n_groups
    n_x_ca = nnz_ca * n_groups

    q_vars_meta: list[tuple[int, int, int]] = []  # (local_cand_idx, k_idx, g_idx)
    q_var_lookup: dict[tuple[int, int, int], int] = {}
    for l_idx, i_idx in enumerate(active_cands):
        for k_idx in range(n_types):
            if int(n.get((i_idx, k_idx), 0)) <= 0:
                continue
            for g_idx in range(n_groups):
                if compat[k_idx, g_idx]:
                    vid = n_x_ex + n_x_ca + len(q_vars_meta)
                    q_var_lookup[(l_idx, k_idx, g_idx)] = vid
                    q_vars_meta.append((l_idx, k_idx, g_idx))

    n_vars = n_x_ex + n_x_ca + len(q_vars_meta)
    if n_vars == 0:
        return (
            0.0,
            0.0,
            dict.fromkeys(inst.groups, 0.0),
            np.zeros(n_cand, dtype=float),
            d_hg.copy(),
        )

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

    # C1: sum_f x_{h,f,g} <= d_{h,g}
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

    # C2: sum_h x_{h,j,g} <= S_{j,g}
    if n_ex > 0 and nnz_ex > 0:
        e_ex = np.arange(nnz_ex, dtype=int)
        for g in range(n_groups):
            rows.append(row_offset + ex_j * n_groups + g)
            cols.append(e_ex * n_groups + g)
            vals.append(np.ones(nnz_ex, dtype=float))
        rhs.append(s_jg.ravel())
        row_offset += n_ex * n_groups

    # C3a: sum_h x_{h,i,g} - sum_{k in K_g} q_{i,k,g} <= 0
    if n_act > 0:
        if nnz_ca > 0:
            e_ca = np.arange(nnz_ca, dtype=int)
            for g in range(n_groups):
                rows.append(row_offset + ca_l * n_groups + g)
                cols.append(n_x_ex + e_ca * n_groups + g)
                vals.append(np.ones(nnz_ca, dtype=float))
        if q_vars_meta:
            q_r = np.array(
                [row_offset + l_i * n_groups + g_i for (l_i, _, g_i) in q_vars_meta], dtype=int
            )
            q_c = np.arange(n_x_ex + n_x_ca, n_vars, dtype=int)
            rows.append(q_r)
            cols.append(q_c)
            vals.append(-np.ones(len(q_vars_meta), dtype=float))
        rhs.append(np.zeros(n_act * n_groups, dtype=float))
        row_offset += n_act * n_groups

        # C3b: sum_{g in G_k} q_{i,k,g} <= Q_k * n_{i,k}
        c3b_rows: list[int] = []
        c3b_cols: list[int] = []
        c3b_vals: list[float] = []
        c3b_rhs: list[float] = []
        r_local = 0
        for l_idx, i_idx in enumerate(active_cands):
            for k_idx in range(n_types):
                cnt = int(n.get((i_idx, k_idx), 0))
                if cnt <= 0:
                    continue
                linked = [
                    q_var_lookup[(l_idx, k_idx, g)]
                    for g in range(n_groups)
                    if (l_idx, k_idx, g) in q_var_lookup
                ]
                if linked:
                    for vid in linked:
                        c3b_rows.append(row_offset + r_local)
                        c3b_cols.append(vid)
                        c3b_vals.append(1.0)
                    c3b_rhs.append(float(cnt) * float(q_k[k_idx]))
                    r_local += 1
        if r_local > 0:
            rows.append(np.array(c3b_rows, dtype=int))
            cols.append(np.array(c3b_cols, dtype=int))
            vals.append(np.array(c3b_vals, dtype=float))
            rhs.append(np.array(c3b_rhs, dtype=float))
            row_offset += r_local

    a_ub = sparse.csc_matrix(
        (np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
        shape=(row_offset, n_vars),
        dtype=float,
    )
    b_ub = np.concatenate(rhs)
    res = linprog(c, A_ub=a_ub, b_ub=b_ub, bounds=(0.0, None), method="highs")
    if not res.success:
        raise SolverError(
            f"Joint flow LP failed: {res.message}", details={"status": int(res.status)}
        )

    x_sol = np.maximum(np.asarray(res.x, dtype=float), 0.0)
    sigma_total = max(0.0, min(total_d, float(-res.fun)))

    per_group: dict[str, float] = {}
    served_raw_hg = np.zeros((n_cells, n_groups), dtype=float)
    x_ex_mat = x_sol[:n_x_ex].reshape(nnz_ex, n_groups) if nnz_ex > 0 else None
    x_ca_mat = x_sol[n_x_ex : n_x_ex + n_x_ca].reshape(nnz_ca, n_groups) if nnz_ca > 0 else None
    for g_idx, g_name in enumerate(inst.groups):
        val = 0.0
        if x_ex_mat is not None:
            col_ex = x_ex_mat[:, g_idx]
            val += float(np.dot(ex_a, col_ex))
            np.add.at(served_raw_hg[:, g_idx], ex_h, col_ex)
        if x_ca_mat is not None:
            col_ca = x_ca_mat[:, g_idx]
            val += float(np.dot(ca_a, col_ca))
            np.add.at(served_raw_hg[:, g_idx], ca_h, col_ca)
        per_group[g_name] = val

    residual_hg = np.maximum(0.0, d_hg - served_raw_hg)

    # Per-candidate effective supply total
    site_supply = np.zeros(n_cand, dtype=float)
    for (i_idx, k_idx), cnt in n.items():
        if cnt > 0:
            site_supply[i_idx] += float(cnt) * float(q_k[k_idx])

    # Also compute existing-only sigma_0 when active candidates exist
    if not compute_sigma_0:
        sigma_0 = 0.0
    elif n_act == 0:
        sigma_0 = sigma_total
    else:
        sigma_0, _, _, _, _ = solve_joint_flow_with_residual(
            inst, {}, a_ex=a_ex, a_cand=a_cand, compute_sigma_0=False
        )

    return sigma_total, sigma_0, per_group, site_supply, residual_hg


def solve_joint_flow_lp(
    inst: PlacementInstance,
    n: dict[tuple[int, int], int],
    *,
    a_ex: sparse.csr_matrix | None = None,
    a_cand: sparse.csr_matrix | None = None,
    compute_sigma_0: bool = True,
) -> tuple[float, float, dict[str, float], np.ndarray]:
    """Solve the joint existing+new C1-C3 flow LP via HiGHS (METHODOLOGY §7).

    Returns `(sigma_total, sigma_0_existing, per_group_sigma, site_total_supply_vec)`.
    """
    sig, sig0, pg, sup, _ = solve_joint_flow_with_residual(
        inst, n, a_ex=a_ex, a_cand=a_cand, compute_sigma_0=compute_sigma_0
    )
    return sig, sig0, pg, sup


def evaluate(
    inst: PlacementInstance,
    o: dict[int, int],
    n: dict[tuple[int, int], int],
    grid_tier: dict[int, int],
    *,
    trace: list[Increment] | None = None,
    status: str = "FEASIBLE",
    gap: float | None = None,
    runtime_s: float = 0.0,
) -> PlacementResult:
    """Single source of truth evaluator for all placement algorithms (OPTIMISATION_SPECIFICATION §1)."""
    a_ex, a_cand = inst.decay_matrices()
    spend, ledger, violations = compute_site_costs_and_ledger(inst, o, n, grid_tier)
    sigma, sigma_0, per_group, cand_supply = solve_joint_flow_lp(inst, n, a_ex=a_ex, a_cand=a_cand)

    # Coverage (O2) & subgroup equity (O3)
    d_hg = _group_demand_matrix(inst)
    cell_d = d_hg.sum(axis=1)
    pop_h = (
        inst.cells["pop"].to_numpy(dtype=float)
        if "pop" in inst.cells.columns
        else np.ones(len(inst.cells), dtype=float)
    )
    tau_csr = inst.tau.tocsr()
    n_ex = len(inst.existing)
    open_idx = sorted([i for i, v in o.items() if v > 0])
    active_cols = list(range(n_ex)) + [n_ex + i for i in open_idx]

    if active_cols and tau_csr.nnz > 0:
        a_active = sparse.hstack([a_ex, a_cand[:, open_idx]], format="csr") if open_idx else a_ex
        cov_h = np.asarray(a_active.max(axis=1).toarray()).ravel()
        tau_active = tau_csr[:, active_cols]
        # Binary tau <= tau0 coverage for C7
        cov_binary = np.zeros(len(inst.cells), dtype=float)
        coo_ta = tau_active.tocoo()
        within_t0 = coo_ta.data <= inst.params.tau0_min + 1e-9
        if np.any(within_t0):
            cov_binary[coo_ta.row[within_t0]] = 1.0
    else:
        cov_h = np.zeros(len(inst.cells), dtype=float)
        cov_binary = np.zeros(len(inst.cells), dtype=float)

    total_pop = float(np.sum(pop_h))
    total_d = float(np.sum(cell_d))
    cov_pop_tau0 = float(np.dot(pop_h, cov_binary) / total_pop) if total_pop > 0 else 0.0
    cov_demand = float(np.dot(cell_d, cov_h) / total_d) if total_d > 0 else 0.0
    cov_slack = max(0.0, inst.params.eps_cov - cov_pop_tau0)

    # O3: min subgroup coverage across region_group
    if "region_group" in inst.cells.columns and inst.cells["region_group"].nunique() > 0:
        grp_covs = []
        for _, grp_df in inst.cells.groupby("region_group"):
            idx = grp_df.index.to_numpy(dtype=int)
            w = cell_d[idx]
            gc = (
                float(np.dot(w, cov_h[idx]) / np.sum(w))
                if float(np.sum(w)) > 0
                else float(np.mean(cov_h[idx]))
            )
            grp_covs.append(gc)
        min_group_cov = min(grp_covs) if grp_covs else 0.0
    else:
        min_group_cov = cov_demand

    # E2SFCA Accessibility before vs after
    s_ex_tot = _existing_supply_matrix(inst).sum(axis=1)
    _, acc_before, g_acc_before = compute_e2sfca(
        a_ex, cell_d, s_ex_tot, theta_acc=inst.cfg.params.spatial.theta_acc
    )
    if open_idx:
        a_joint = sparse.hstack([a_ex, a_cand[:, open_idx]], format="csr")
        s_joint = np.concatenate([s_ex_tot, cand_supply[open_idx]])
    else:
        a_joint = a_ex
        s_joint = s_ex_tot
    _, acc_after, g_acc_after = compute_e2sfca(
        a_joint, cell_d, s_joint, theta_acc=inst.cfg.params.spatial.theta_acc
    )

    objective: dict[str, float] = {
        "O1_sigma": float(sigma),
        "O1_delta_sigma": float(max(0.0, sigma - sigma_0)),
        "O1_sigma_0": float(sigma_0),
        "O2_cov_pop_tau0": float(cov_pop_tau0),
        "O2_cov_demand": float(cov_demand),
        "O3_min_group_cov": float(min_group_cov),
        "O4_spend_inr": float(spend),
        "cov_slack": float(cov_slack),
        "g_acc_before": float(g_acc_before),
        "g_acc_after": float(g_acc_after),
        "mean_acc_after": float(np.mean(acc_after)) if len(acc_after) else 0.0,
    }
    for g_name, g_val in per_group.items():
        objective[f"served_{g_name}"] = float(g_val)

    return PlacementResult(
        o=dict(o),
        n=dict(n),
        grid_tier=dict(grid_tier),
        flows=sparse.csr_matrix((len(inst.cells), n_ex + len(inst.candidates))),
        objective=objective,
        spend=float(spend),
        ledger=ledger.to_dataframe(),
        trace=list(trace or []),
        status=status if not violations else f"INFEASIBLE:{','.join(violations)}",
        gap=gap,
        runtime_s=float(runtime_s),
        extra={"violations": violations, "acc_before": acc_before, "acc_after": acc_after},
    )
