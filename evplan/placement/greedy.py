"""Lazy cost-benefit greedy (A1) with best-singleton fallback and 1-swap search (A1b) (OPTIMISATION_SPECIFICATION §3.1)."""

from __future__ import annotations

import heapq
import time
from dataclasses import dataclass

import numpy as np

from evplan.costs import get_grid_tier, site_cost
from evplan.placement.evaluate import (
    _type_group_compat,
    evaluate,
    solve_joint_flow_with_residual,
)
from evplan.placement.models import Increment, PlacementInstance, PlacementResult


@dataclass(frozen=True)
class _CandidateAction:
    site_idx: int
    k_idx: int
    add_units: int
    new_units_k: int
    new_tier: int
    delta_cost_inr: float


@dataclass
class _FastInstanceArrays:
    type_names: list[str]
    type_kw: np.ndarray
    type_q: np.ndarray
    type_max_units: np.ndarray
    type_compat: np.ndarray
    cand_ids: list[str]
    cand_bays: np.ndarray
    cand_parcel: list[str]
    cand_grid_dist: np.ndarray
    cand_reg_mult: np.ndarray
    tier_specs: list[tuple[int, float]]


def _extract_arrays(inst: PlacementInstance) -> _FastInstanceArrays:
    return _FastInstanceArrays(
        type_names=inst.types["charger_type"].tolist(),
        type_kw=inst.types["power_kw"].to_numpy(dtype=float),
        type_q=inst.types["q_kwh_day"].to_numpy(dtype=float),
        type_max_units=inst.types["max_units_per_site"].to_numpy(dtype=int)
        if "max_units_per_site" in inst.types.columns
        else np.full(len(inst.types), 12, dtype=int),
        type_compat=_type_group_compat(inst),
        cand_ids=inst.candidates["site_id"].astype(str).tolist(),
        cand_bays=inst.candidates["bays_max"].to_numpy(dtype=int)
        if "bays_max" in inst.candidates.columns
        else np.full(len(inst.candidates), 8, dtype=int),
        cand_parcel=inst.candidates["parcel_type"].astype(str).tolist()
        if "parcel_type" in inst.candidates.columns
        else ["default"] * len(inst.candidates),
        cand_grid_dist=inst.candidates["grid_dist_m"].to_numpy(dtype=float)
        if "grid_dist_m" in inst.candidates.columns
        else np.zeros(len(inst.candidates), dtype=float),
        cand_reg_mult=inst.candidates["region_multiplier"].to_numpy(dtype=float)
        if "region_multiplier" in inst.candidates.columns
        else np.ones(len(inst.candidates), dtype=float),
        tier_specs=sorted(
            [(int(t.tier), float(t.kw_cap)) for t in inst.cfg.costs.grid_tiers],
            key=lambda x: x[0],
        ),
    )


def _feasible_tier_fast(tier_specs: list[tuple[int, float]], total_kw: float) -> int | None:
    for tier_id, kw_cap in tier_specs:
        if total_kw <= kw_cap + 1e-6:
            return tier_id
    return None


def _site_cost_fast(
    inst: PlacementInstance,
    arrs: _FastInstanceArrays,
    i_idx: int,
    n: dict[tuple[int, int], int],
    tier: int,
) -> float:
    counts: dict[str, int] = {}
    for k_idx, cname in enumerate(arrs.type_names):
        cnt = int(n.get((i_idx, k_idx), 0))
        if cnt > 0:
            counts[cname] = cnt
    if not counts:
        return 0.0
    bd = site_cost(
        parcel_type=arrs.cand_parcel[i_idx],
        grid_dist_m=float(arrs.cand_grid_dist[i_idx]),
        tier=tier,
        charger_counts=counts,
        cfg=inst.cfg,
        region_multiplier=float(arrs.cand_reg_mult[i_idx]),
        cost_multiplier=inst.params.cost_multiplier,
    )
    return bd.total_inr


def _next_action_fast(
    inst: PlacementInstance,
    arrs: _FastInstanceArrays,
    i_idx: int,
    k_idx: int,
    o: dict[int, int],
    n: dict[tuple[int, int], int],
    tiers: dict[int, int],
) -> _CandidateAction | None:
    bays_max = int(arrs.cand_bays[i_idx])
    max_k = int(arrs.type_max_units[k_idx])
    n_types = len(arrs.type_names)

    cur_total_units = sum(int(n.get((i_idx, kk), 0)) for kk in range(n_types))
    cur_k_units = int(n.get((i_idx, k_idx), 0))
    if cur_total_units + 1 > bays_max or cur_k_units + 1 > max_k:
        return None

    new_kw = sum(
        int(n.get((i_idx, kk), 0)) * float(arrs.type_kw[kk]) for kk in range(n_types)
    ) + float(arrs.type_kw[k_idx])
    new_tier = _feasible_tier_fast(arrs.tier_specs, new_kw)
    if new_tier is None:
        return None

    old_cost = 0.0 if o.get(i_idx, 0) == 0 else _site_cost_fast(inst, arrs, i_idx, n, tiers[i_idx])
    n_trial = dict(n)
    n_trial[(i_idx, k_idx)] = cur_k_units + 1
    new_cost = _site_cost_fast(inst, arrs, i_idx, n_trial, new_tier)
    delta_cost = max(1.0, new_cost - old_cost)

    return _CandidateAction(
        site_idx=i_idx,
        k_idx=k_idx,
        add_units=1,
        new_units_k=cur_k_units + 1,
        new_tier=new_tier,
        delta_cost_inr=delta_cost,
    )


def _fast_marginal_sigma(
    cells_sorted: np.ndarray,
    a_sorted: np.ndarray,
    residual_hg: np.ndarray,
    compat_mask: np.ndarray,
    q_k: float,
) -> float:
    """Fast O(nu) residual absorption gain for adding capacity q_k at site i."""
    if len(cells_sorted) == 0 or q_k <= 0.0:
        return 0.0
    rem_cap = q_k
    gain = 0.0
    cell_resid = residual_hg[cells_sorted][:, compat_mask].sum(axis=1)
    for r_dem, a_val in zip(cell_resid, a_sorted, strict=False):
        if r_dem <= 1e-9:
            continue
        take = min(float(r_dem), rem_cap)
        gain += take * float(a_val)
        rem_cap -= take
        if rem_cap <= 1e-9:
            break
    return gain


def _consume_residual_in_place(
    cells_sorted: np.ndarray,
    a_sorted: np.ndarray,
    residual_hg: np.ndarray,
    compat_mask: np.ndarray,
    q_k: float,
) -> float:
    """Consume greedy demand along descending-decay cell order and return absorbed gain."""
    if len(cells_sorted) == 0 or q_k <= 0.0:
        return 0.0
    rem_cap = q_k
    gain = 0.0
    compat_indices = np.where(compat_mask)[0]
    for h_idx, a_val in zip(cells_sorted, a_sorted, strict=False):
        row = residual_hg[h_idx, compat_indices]
        r_tot = float(row.sum())
        if r_tot <= 1e-9:
            continue
        take = min(r_tot, rem_cap)
        scale = max(0.0, 1.0 - take / r_tot)
        residual_hg[h_idx, compat_indices] = row * scale
        gain += take * float(a_val)
        rem_cap -= take
        if rem_cap <= 1e-9:
            break
    return gain


def _opening_pack_counts(
    arrs: _FastInstanceArrays,
    i_idx: int,
    k_idx: int,
) -> list[int]:
    """Candidate starter unit counts when opening closed site i with type k (amortizes fixed cost)."""
    bays_max = int(arrs.cand_bays[i_idx])
    max_k = min(bays_max, int(arrs.type_max_units[k_idx]))
    if max_k <= 1:
        return [1] if max_k == 1 else []
    p_kw = max(1e-6, float(arrs.type_kw[k_idx]))
    tier0_cap = float(arrs.tier_specs[0][1]) if arrs.tier_specs else p_kw
    pack = min(max_k, max(1, int(tier0_cap // p_kw)))
    half = min(max_k, max(1, pack // 2))
    out = [1]
    if half not in out:
        out.append(half)
    if pack not in out:
        out.append(pack)
    return out


def _action_for_units(
    inst: PlacementInstance,
    arrs: _FastInstanceArrays,
    i_idx: int,
    k_idx: int,
    add_units: int,
    o: dict[int, int],
    n: dict[tuple[int, int], int],
    tiers: dict[int, int],
) -> _CandidateAction | None:
    if add_units <= 0:
        return None
    bays_max = int(arrs.cand_bays[i_idx])
    max_k = int(arrs.type_max_units[k_idx])
    n_types = len(arrs.type_names)

    cur_total_units = sum(int(n.get((i_idx, kk), 0)) for kk in range(n_types))
    cur_k_units = int(n.get((i_idx, k_idx), 0))
    if cur_total_units + add_units > bays_max or cur_k_units + add_units > max_k:
        return None

    new_kw = sum(
        int(n.get((i_idx, kk), 0)) * float(arrs.type_kw[kk]) for kk in range(n_types)
    ) + add_units * float(arrs.type_kw[k_idx])
    new_tier = _feasible_tier_fast(arrs.tier_specs, new_kw)
    if new_tier is None:
        return None

    old_cost = 0.0 if o.get(i_idx, 0) == 0 else _site_cost_fast(inst, arrs, i_idx, n, tiers[i_idx])
    n_trial = dict(n)
    n_trial[(i_idx, k_idx)] = cur_k_units + add_units
    new_cost = _site_cost_fast(inst, arrs, i_idx, n_trial, new_tier)
    delta_cost = max(1.0, new_cost - old_cost)

    return _CandidateAction(
        site_idx=i_idx,
        k_idx=k_idx,
        add_units=add_units,
        new_units_k=cur_k_units + add_units,
        new_tier=new_tier,
        delta_cost_inr=delta_cost,
    )


def _cov_gain_pop(
    a_cand_tau0: np.ndarray,
    pop_h: np.ndarray,
    covered_pop_mask: np.ndarray,
    i_idx: int,
    is_open: bool,
) -> float:
    if is_open:
        return 0.0
    newly = (~covered_pop_mask) & a_cand_tau0[:, i_idx]
    return float(np.sum(pop_h[newly]))


class LazyGreedyPlacer:
    """A1: Fast amortized lazy cost-benefit greedy with best-singleton fallback (OPTIMISATION_SPECIFICATION §3.1)."""

    name = "A1_greedy"

    def __init__(self, *, enforce_cov_floor: bool = False) -> None:
        self.enforce_cov_floor = enforce_cov_floor

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float = 60.0,
        seed: int = 0,
    ) -> PlacementResult:
        t0 = time.perf_counter()
        n_cand = len(inst.candidates)
        n_types = len(inst.types)
        if n_cand == 0 or n_types == 0 or inst.budget <= 0.0:
            return evaluate(
                inst, {}, {}, {}, status="OPTIMAL_TRIVIAL", runtime_s=time.perf_counter() - t0
            )

        arrs = _extract_arrays(inst)
        safe_budget = max(0.0, float(inst.budget) - 0.5)
        a_ex, a_cand = inst.decay_matrices()
        a_cand_csc = a_cand.tocsc()
        tau_csr = inst.tau.tocsr()
        n_ex = len(inst.existing)
        tau_cand = tau_csr[:, n_ex : n_ex + n_cand].tocsr()

        # Precompute per-site reachable cells sorted descending by decay a_{hi}
        cand_cells_sorted: list[np.ndarray] = []
        cand_a_sorted: list[np.ndarray] = []
        for i_idx in range(n_cand):
            start, end = a_cand_csc.indptr[i_idx], a_cand_csc.indptr[i_idx + 1]
            c_idx = a_cand_csc.indices[start:end]
            a_vals = a_cand_csc.data[start:end]
            order = np.argsort(-a_vals)
            cand_cells_sorted.append(c_idx[order])
            cand_a_sorted.append(a_vals[order])

        overlap_mat = (a_cand.T @ a_cand).tocsr()
        site_neighbors: list[list[int]] = [overlap_mat[i].indices.tolist() for i in range(n_cand)]

        pop_h = (
            inst.cells["pop"].to_numpy(dtype=float)
            if "pop" in inst.cells.columns
            else np.ones(len(inst.cells), dtype=float)
        )
        total_pop = float(np.sum(pop_h))
        cov_mask = np.zeros(len(inst.cells), dtype=bool)
        if n_ex > 0:
            tau_ex_coo = tau_csr[:, :n_ex].tocoo()
            ex_hit = tau_ex_coo.data <= inst.params.tau0_min + 1e-9
            if np.any(ex_hit):
                cov_mask[tau_ex_coo.row[ex_hit]] = True

        cand_tau0 = np.zeros((len(inst.cells), n_cand), dtype=bool)
        if tau_cand.nnz > 0:
            coo_tc = tau_cand.tocoo()
            c_hit = coo_tc.data <= inst.params.tau0_min + 1e-9
            cand_tau0[coo_tc.row[c_hit], coo_tc.col[c_hit]] = True

        sigma_0_base, _, _, _, residual_hg = solve_joint_flow_with_residual(
            inst, {}, a_ex=a_ex, a_cand=a_cand, compute_sigma_0=False
        )
        o: dict[int, int] = {}
        n: dict[tuple[int, int], int] = {}
        tiers: dict[int, int] = {}
        spend = 0.0
        trace: list[Increment] = []
        site_dirty_ver = np.zeros(n_cand, dtype=int)
        cov_phase_ver = 0
        inc_counter = 0

        def _score_action(act: _CandidateAction, need_cov: bool) -> float:
            est_sig = _fast_marginal_sigma(
                cand_cells_sorted[act.site_idx],
                cand_a_sorted[act.site_idx],
                residual_hg,
                arrs.type_compat[act.k_idx],
                float(arrs.type_q[act.k_idx]) * act.add_units,
            )
            d_cov = (
                _cov_gain_pop(
                    cand_tau0,
                    pop_h,
                    cov_mask,
                    act.site_idx,
                    o.get(act.site_idx, 0) > 0,
                )
                if need_cov
                else 0.0
            )
            tot = est_sig + (d_cov * 0.25 if need_cov else 0.0)
            return tot / act.delta_cost_inr if tot > 1e-9 else 0.0

        cur_cov_0 = float(np.sum(pop_h[cov_mask]) / total_pop) if total_pop > 0 else 1.0
        init_need_cov = self.enforce_cov_floor and (cur_cov_0 < inst.params.eps_cov)

        heap: list[tuple[float, int, int, _CandidateAction]] = []
        tie_id = 0
        for i_idx in range(n_cand):
            for k_idx in range(n_types):
                for m_units in _opening_pack_counts(arrs, i_idx, k_idx):
                    act = _action_for_units(inst, arrs, i_idx, k_idx, m_units, o, n, tiers)
                    if act is None or act.delta_cost_inr > safe_budget:
                        continue
                    sc = _score_action(act, init_need_cov)
                    if sc <= 0.0:
                        continue
                    heapq.heappush(heap, (-sc, 0, tie_id, act))
                    tie_id += 1

        while heap and (time.perf_counter() - t0) < 0.85 * time_limit_s:
            _, stamp, _, act = heapq.heappop(heap)
            cur_cov = float(np.sum(pop_h[cov_mask]) / total_pop) if total_pop > 0 else 1.0
            need_cov_phase = self.enforce_cov_floor and (cur_cov < inst.params.eps_cov)

            # Skip stale multi-unit opening action if site was already opened
            if act.add_units > 1 and o.get(act.site_idx, 0) > 0:
                continue
            if spend + act.delta_cost_inr > safe_budget:
                continue

            required_stamp = max(
                int(site_dirty_ver[act.site_idx]), cov_phase_ver if need_cov_phase else 0
            )
            if stamp < required_stamp:
                fresh_act = _action_for_units(
                    inst, arrs, act.site_idx, act.k_idx, act.add_units, o, n, tiers
                )
                if fresh_act is None or spend + fresh_act.delta_cost_inr > safe_budget:
                    continue
                sc = _score_action(fresh_act, need_cov_phase)
                if sc <= 0.0:
                    continue
                heapq.heappush(heap, (-sc, required_stamp, tie_id, fresh_act))
                tie_id += 1
                continue

            was_open = o.get(act.site_idx, 0) > 0
            delta_sig = _consume_residual_in_place(
                cand_cells_sorted[act.site_idx],
                cand_a_sorted[act.site_idx],
                residual_hg,
                arrs.type_compat[act.k_idx],
                float(arrs.type_q[act.k_idx]) * act.add_units,
            )
            d_cov_pop = _cov_gain_pop(cand_tau0, pop_h, cov_mask, act.site_idx, was_open)
            if delta_sig <= 1e-9 and (not need_cov_phase or d_cov_pop <= 1e-9):
                continue

            d_cov_frac = (d_cov_pop / total_pop) if total_pop > 0 else 0.0
            o[act.site_idx] = 1
            n[(act.site_idx, act.k_idx)] = act.new_units_k
            tiers[act.site_idx] = act.new_tier
            spend += act.delta_cost_inr

            if not was_open:
                cov_mask |= cand_tau0[:, act.site_idx]
                if self.enforce_cov_floor:
                    cov_phase_ver += 1

            for nb_i in site_neighbors[act.site_idx]:
                site_dirty_ver[nb_i] += 1
            site_dirty_ver[act.site_idx] += 1

            trace.append(
                Increment(
                    inc_id=inc_counter,
                    site_idx=act.site_idx,
                    site_id=arrs.cand_ids[act.site_idx],
                    charger_type=arrs.type_names[act.k_idx],
                    add_units=act.add_units,
                    grid_tier=act.new_tier,
                    delta_cost_inr=float(act.delta_cost_inr),
                    delta_sigma=float(delta_sig),
                    delta_cov_pop=float(d_cov_frac),
                )
            )
            inc_counter += 1

            # Push single-unit follow-up actions across all types for this open site
            for kk in range(n_types):
                next_act = _action_for_units(inst, arrs, act.site_idx, kk, 1, o, n, tiers)
                if next_act is not None and spend + next_act.delta_cost_inr <= safe_budget:
                    sc_next = _score_action(next_act, False)
                    if sc_next > 0.0:
                        heapq.heappush(
                            heap,
                            (
                                -sc_next,
                                int(site_dirty_ver[act.site_idx]),
                                tie_id,
                                next_act,
                            ),
                        )
                        tie_id += 1

        greedy_res = evaluate(
            inst,
            o,
            n,
            tiers,
            trace=trace,
            status="GREEDY_COMPLETE",
            runtime_s=time.perf_counter() - t0,
        )

        # Best-singleton fallback (check top-10 fast-scored feasible singletons via exact LP)
        best_single_res: PlacementResult | None = None
        if len(o) > 1 or greedy_res.objective["O1_delta_sigma"] <= 1e-9:
            _, _, _, _, resid_0 = solve_joint_flow_with_residual(
                inst, {}, a_ex=a_ex, a_cand=a_cand, compute_sigma_0=False
            )
            single_cands: list[tuple[float, _CandidateAction]] = []
            for i_idx in range(n_cand):
                for k_idx in range(n_types):
                    act0 = _next_action_fast(inst, arrs, i_idx, k_idx, {}, {}, {})
                    if act0 is None or act0.delta_cost_inr > safe_budget:
                        continue
                    est = _fast_marginal_sigma(
                        cand_cells_sorted[i_idx],
                        cand_a_sorted[i_idx],
                        resid_0,
                        arrs.type_compat[k_idx],
                        float(arrs.type_q[k_idx]),
                    )
                    single_cands.append((est, act0))
            single_cands.sort(key=lambda x: -x[0])
            best_s_val = greedy_res.objective["O1_sigma"]
            for _, act0 in single_cands[:10]:
                s_n = {(act0.site_idx, act0.k_idx): 1}
                sig_s, _, _, _, _ = solve_joint_flow_with_residual(
                    inst, s_n, a_ex=a_ex, a_cand=a_cand, compute_sigma_0=False
                )
                if sig_s > best_s_val + 1e-6:
                    best_s_val = sig_s
                    single_inc = Increment(
                        inc_id=0,
                        site_idx=act0.site_idx,
                        site_id=arrs.cand_ids[act0.site_idx],
                        charger_type=arrs.type_names[act0.k_idx],
                        add_units=1,
                        grid_tier=act0.new_tier,
                        delta_cost_inr=float(act0.delta_cost_inr),
                        delta_sigma=float(max(0.0, sig_s - sigma_0_base)),
                        delta_cov_pop=0.0,
                    )
                    best_single_res = evaluate(
                        inst,
                        {act0.site_idx: 1},
                        s_n,
                        {act0.site_idx: act0.new_tier},
                        trace=[single_inc],
                        status="SINGLETON_FALLBACK",
                        runtime_s=time.perf_counter() - t0,
                    )

        _ = get_grid_tier(inst.cfg.costs, 0)
        return best_single_res if best_single_res is not None else greedy_res


class GreedySwapPlacer:
    """A1b: Lazy greedy followed by budgeted 1-swap local search."""

    name = "A1b_greedy_swap"

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float = 60.0,
        seed: int = 0,
    ) -> PlacementResult:
        t0 = time.perf_counter()
        base = LazyGreedyPlacer().solve(inst, time_limit_s=0.45 * time_limit_s, seed=seed)
        arrs = _extract_arrays(inst)
        o = dict(base.o)
        n = dict(base.n)
        tiers = dict(base.grid_tier)
        best_res = base
        best_o1 = base.objective["O1_sigma"]

        open_sites = sorted([i for i, v in o.items() if v > 0])
        closed_sites = [i for i in range(len(inst.candidates)) if o.get(i, 0) == 0]
        if not open_sites or not closed_sites:
            return base

        # Rank swap candidates quickly by net residual reachable demand
        _, a_cand = inst.decay_matrices()
        _, _, _, _, resid = solve_joint_flow_with_residual(inst, n, compute_sigma_0=False)
        pot_cand = np.asarray(a_cand.T.dot(resid.sum(axis=1))).ravel()
        closed_ranked = sorted(closed_sites, key=lambda idx: -float(pot_cand[idx]))[
            : min(len(closed_sites), 8)
        ]
        open_ranked = sorted(open_sites, key=lambda idx: float(pot_cand[idx]))[
            : min(len(open_sites), 8)
        ]

        swap_deadline = t0 + min(0.9 * time_limit_s, 8.0)
        improved = True
        while improved and time.perf_counter() < swap_deadline:
            improved = False
            for rem_i in open_ranked:
                rem_counts = {(i, k): cnt for (i, k), cnt in n.items() if i == rem_i and cnt > 0}
                if not rem_counts:
                    continue
                for add_j in closed_ranked:
                    if time.perf_counter() >= swap_deadline:
                        break
                    bays_j = int(arrs.cand_bays[add_j])
                    tot_u = sum(rem_counts.values())
                    if tot_u > bays_j:
                        continue
                    tot_kw = sum(cnt * float(arrs.type_kw[k]) for (_, k), cnt in rem_counts.items())
                    tier_j = _feasible_tier_fast(arrs.tier_specs, tot_kw)
                    if tier_j is None:
                        continue

                    o_try = {k_i: v for k_i, v in o.items() if k_i != rem_i}
                    o_try[add_j] = 1
                    n_try = {(i, k): cnt for (i, k), cnt in n.items() if i != rem_i}
                    for (_, k), cnt in rem_counts.items():
                        n_try[(add_j, k)] = cnt
                    t_try = {k_i: v for k_i, v in tiers.items() if k_i != rem_i}
                    t_try[add_j] = tier_j

                    cand_res = evaluate(
                        inst,
                        o_try,
                        n_try,
                        t_try,
                        trace=best_res.trace,
                        status="GREEDY_SWAP",
                        runtime_s=time.perf_counter() - t0,
                    )
                    if (
                        cand_res.spend <= inst.budget + 1e-2
                        and not cand_res.extra.get("violations")
                        and cand_res.objective["O1_sigma"] > best_o1 + 1e-6
                    ):
                        best_res = cand_res
                        best_o1 = cand_res.objective["O1_sigma"]
                        o, n, tiers = o_try, n_try, t_try
                        open_sites = sorted([i for i, v in o.items() if v > 0])
                        closed_sites = [i for i in range(len(inst.candidates)) if o.get(i, 0) == 0]
                        improved = True
                        break
                if improved:
                    break

        return best_res
