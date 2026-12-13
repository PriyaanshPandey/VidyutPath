"""Metaheuristics and clustering placement solvers: A3 (SA), A4 (GA/NSGA-II via pymoo), A5 (p-median)."""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
from pymoo.algorithms.moo.nsga2 import NSGA2
from pymoo.algorithms.soo.nonconvex.ga import GA
from pymoo.core.problem import ElementwiseProblem
from pymoo.core.repair import Repair
from pymoo.operators.crossover.pntx import TwoPointCrossover
from pymoo.operators.mutation.pm import PM
from pymoo.operators.sampling.rnd import IntegerRandomSampling
from pymoo.optimize import minimize

from evplan.costs import site_cost
from evplan.placement.evaluate import evaluate, solve_joint_flow_with_residual
from evplan.placement.greedy import LazyGreedyPlacer, _extract_arrays, _feasible_tier_fast
from evplan.placement.models import PlacementInstance, PlacementResult


def _repair_state(
    inst: PlacementInstance,
    n_mat: np.ndarray,
    rng: np.random.Generator,
) -> tuple[dict[int, int], dict[tuple[int, int], int], dict[int, int], float]:
    """Repair integer unit matrix `(n_cand, n_types)` to satisfy C4/C9/C5 budget."""
    arrs = _extract_arrays(inst)
    n_cand, n_types = n_mat.shape
    mat = np.maximum(0, np.round(n_mat)).astype(int)

    # Enforce C4 bays, C9 per-type max, and max grid tier kW cap
    max_tier_kw = max(kw for _, kw in arrs.tier_specs)
    tiers: dict[int, int] = {}
    site_costs = np.zeros(n_cand, dtype=float)

    def _compute_site(i_idx: int) -> tuple[int | None, float]:
        # Clamp per-type max & bays
        for k_idx in range(n_types):
            mat[i_idx, k_idx] = min(mat[i_idx, k_idx], int(arrs.type_max_units[k_idx]))
        while int(mat[i_idx].sum()) > int(arrs.cand_bays[i_idx]):
            pos_k = np.where(mat[i_idx] > 0)[0]
            k_drop = int(rng.choice(pos_k))
            mat[i_idx, k_drop] -= 1
        while float(np.dot(mat[i_idx], arrs.type_kw)) > max_tier_kw + 1e-6:
            pos_k = np.where(mat[i_idx] > 0)[0]
            if len(pos_k) == 0:
                break
            k_drop = int(pos_k[np.argmax(arrs.type_kw[pos_k])])
            mat[i_idx, k_drop] -= 1
        tot_kw = float(np.dot(mat[i_idx], arrs.type_kw))
        if int(mat[i_idx].sum()) == 0:
            return None, 0.0
        t_val = _feasible_tier_fast(arrs.tier_specs, tot_kw)
        if t_val is None:
            return None, 0.0
        counts = {
            arrs.type_names[k]: int(mat[i_idx, k]) for k in range(n_types) if mat[i_idx, k] > 0
        }
        bd = site_cost(
            parcel_type=arrs.cand_parcel[i_idx],
            grid_dist_m=float(arrs.cand_grid_dist[i_idx]),
            tier=t_val,
            charger_counts=counts,
            cfg=inst.cfg,
            region_multiplier=float(arrs.cand_reg_mult[i_idx]),
            cost_multiplier=inst.params.cost_multiplier,
        )
        return t_val, bd.total_inr

    for i_idx in range(n_cand):
        t_val, sc = _compute_site(i_idx)
        if t_val is not None:
            tiers[i_idx] = t_val
            site_costs[i_idx] = sc

    # Enforce C5 budget by dropping sites/units with lowest demand reach per INR
    _, a_cand = inst.decay_matrices()
    dem_cols = [f"d_{g}" for g in inst.groups if f"d_{g}" in inst.cells.columns]
    cell_d = (
        inst.cells[dem_cols].sum(axis=1).to_numpy(dtype=float)
        if dem_cols
        else np.ones(len(inst.cells), dtype=float)
    )
    site_reach = np.asarray(a_cand.T.dot(cell_d)).ravel()

    total_spend = float(site_costs.sum())
    while total_spend > inst.budget + 1e-2:
        active = [i for i in range(n_cand) if int(mat[i].sum()) > 0]
        if not active:
            break
        # Drop unit or site with worst reach / cost ratio
        worst_i = min(active, key=lambda i: site_reach[i] / max(1.0, site_costs[i]))
        pos_k = np.where(mat[worst_i] > 0)[0]
        if len(pos_k) == 1 and mat[worst_i, pos_k[0]] == 1:
            mat[worst_i, pos_k[0]] = 0
        else:
            k_drop = int(pos_k[np.argmin(arrs.type_q[pos_k])])
            mat[worst_i, k_drop] -= 1
        t_val, sc = _compute_site(worst_i)
        if t_val is None:
            tiers.pop(worst_i, None)
            site_costs[worst_i] = 0.0
        else:
            tiers[worst_i] = t_val
            site_costs[worst_i] = sc
        total_spend = float(site_costs.sum())

    o_d: dict[int, int] = {}
    n_d: dict[tuple[int, int], int] = {}
    for i_idx in range(n_cand):
        if int(mat[i_idx].sum()) > 0 and i_idx in tiers:
            o_d[i_idx] = 1
            for k_idx in range(n_types):
                if mat[i_idx, k_idx] > 0:
                    n_d[(i_idx, k_idx)] = int(mat[i_idx, k_idx])
    return o_d, n_d, tiers, float(site_costs.sum())


class SimulatedAnnealingPlacer:
    """A3: Seeded Simulated Annealing over (o, n, tier) with budget repair."""

    name = "A3_sa"

    def __init__(
        self,
        *,
        iterations: int | None = None,
        t0: float | None = None,
        cooling: float | None = None,
        warm_start: bool = True,
    ) -> None:
        self.iterations = iterations
        self.t0 = t0
        self.cooling = cooling
        self.warm_start = warm_start

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float = 60.0,
        seed: int = 0,
    ) -> PlacementResult:
        t_start = time.perf_counter()
        n_cand, n_types = len(inst.candidates), len(inst.types)
        if n_cand == 0 or n_types == 0 or inst.budget <= 0.0:
            return evaluate(inst, {}, {}, {}, status="OPTIMAL_TRIVIAL", runtime_s=0.0)

        rng = np.random.default_rng(seed)
        sa_cfg = inst.cfg.solver.sa_params
        n_iters = int(
            self.iterations if self.iterations is not None else sa_cfg.get("iterations", 200)
        )
        temp = float(self.t0 if self.t0 is not None else sa_cfg.get("t0", 100.0))
        cool = float(self.cooling if self.cooling is not None else sa_cfg.get("cooling", 0.98))

        a_ex, a_cand = inst.decay_matrices()
        cur_mat = np.zeros((n_cand, n_types), dtype=int)
        if self.warm_start:
            greedy = LazyGreedyPlacer().solve(inst, time_limit_s=0.35 * time_limit_s, seed=seed)
            for (i_idx, k_idx), cnt in greedy.n.items():
                cur_mat[i_idx, k_idx] = cnt
        else:
            for _ in range(min(n_cand, 5)):
                cur_mat[int(rng.integers(0, n_cand)), int(rng.integers(0, n_types))] = 1

        cur_o, cur_n, cur_t, _ = _repair_state(inst, cur_mat, rng)
        cur_sig, _, _, _, _ = solve_joint_flow_with_residual(
            inst, cur_n, a_ex=a_ex, a_cand=a_cand, compute_sigma_0=False
        )
        best_o, best_n, best_t, best_sig = dict(cur_o), dict(cur_n), dict(cur_t), cur_sig
        cache: dict[bytes, float] = {cur_mat.tobytes(): cur_sig}

        for _ in range(n_iters):
            if (time.perf_counter() - t_start) >= time_limit_s:
                break
            cand_mat = cur_mat.copy()
            move = int(rng.integers(0, 4))
            if move == 0:  # +1 unit
                i_r = int(rng.integers(0, n_cand))
                k_r = int(rng.integers(0, n_types))
                cand_mat[i_r, k_r] += 1
            elif move == 1:  # -1 unit
                active = np.argwhere(cand_mat > 0)
                if len(active) > 0:
                    pick = active[int(rng.integers(0, len(active)))]
                    cand_mat[pick[0], pick[1]] -= 1
            elif move == 2:  # swap site
                active_sites = np.where(cand_mat.sum(axis=1) > 0)[0]
                idle_sites = np.where(cand_mat.sum(axis=1) == 0)[0]
                if len(active_sites) > 0 and len(idle_sites) > 0:
                    s_old = int(rng.choice(active_sites))
                    s_new = int(rng.choice(idle_sites))
                    cand_mat[s_new] = cand_mat[s_old]
                    cand_mat[s_old] = 0
            else:  # retype unit at active site
                active_sites = np.where(cand_mat.sum(axis=1) > 0)[0]
                if len(active_sites) > 0:
                    s_i = int(rng.choice(active_sites))
                    cand_mat[s_i] = 0
                    cand_mat[s_i, int(rng.integers(0, n_types))] = 1

            r_o, r_n, r_t, _ = _repair_state(inst, cand_mat, rng)
            rep_mat = np.zeros((n_cand, n_types), dtype=int)
            for (ii, kk), cnt in r_n.items():
                rep_mat[ii, kk] = cnt
            key = rep_mat.tobytes()
            if key in cache:
                new_sig = cache[key]
            else:
                new_sig, _, _, _, _ = solve_joint_flow_with_residual(
                    inst, r_n, a_ex=a_ex, a_cand=a_cand, compute_sigma_0=False
                )
                cache[key] = new_sig

            delta = new_sig - cur_sig
            if delta >= 0.0 or (temp > 1e-6 and rng.random() < math.exp(delta / temp)):
                cur_mat = rep_mat
                cur_o, cur_n, cur_t, cur_sig = r_o, r_n, r_t, new_sig
                if new_sig > best_sig + 1e-6:
                    best_o, best_n, best_t, best_sig = dict(r_o), dict(r_n), dict(r_t), new_sig
            temp *= cool

        return evaluate(
            inst,
            best_o,
            best_n,
            best_t,
            status="SA_COMPLETE",
            runtime_s=time.perf_counter() - t_start,
        )


class _BudgetRepair(Repair):
    def __init__(self, inst: PlacementInstance, seed: int) -> None:
        super().__init__()
        self.inst = inst
        self.rng = np.random.default_rng(seed)

    def _do(self, problem: Any, X: np.ndarray, **kwargs: Any) -> np.ndarray:
        n_cand, n_types = len(self.inst.candidates), len(self.inst.types)
        out = np.zeros_like(X, dtype=int)
        for row_idx in range(len(X)):
            mat = X[row_idx].reshape(n_cand, n_types)
            _, n_d, _, _ = _repair_state(self.inst, mat, self.rng)
            rep = np.zeros((n_cand, n_types), dtype=int)
            for (ii, kk), cnt in n_d.items():
                rep[ii, kk] = cnt
            out[row_idx] = rep.ravel()
        return out


class _PlacementGAProblem(ElementwiseProblem):
    def __init__(self, inst: PlacementInstance, multi_obj: bool = False) -> None:
        self.inst = inst
        self.multi_obj = multi_obj
        self.a_ex, self.a_cand = inst.decay_matrices()
        self.n_cand = len(inst.candidates)
        self.n_types = len(inst.types)
        n_vars = self.n_cand * self.n_types
        ub = np.zeros((self.n_cand, self.n_types), dtype=int)
        bays = inst.candidates["bays_max"].to_numpy(dtype=int)
        max_k = inst.types["max_units_per_site"].to_numpy(dtype=int)
        for i in range(self.n_cand):
            ub[i, :] = np.minimum(bays[i], max_k)
        super().__init__(
            n_var=n_vars,
            n_obj=3 if multi_obj else 1,
            xl=0,
            xu=ub.ravel(),
            vtype=int,
        )

    def _evaluate(self, x: np.ndarray, out: dict[str, Any], *args: Any, **kwargs: Any) -> None:
        mat = np.round(x).astype(int).reshape(self.n_cand, self.n_types)
        n_d = {
            (i, k): int(mat[i, k])
            for i in range(self.n_cand)
            for k in range(self.n_types)
            if mat[i, k] > 0
        }
        sig, _, _, _, _ = solve_joint_flow_with_residual(
            self.inst, n_d, a_ex=self.a_ex, a_cand=self.a_cand, compute_sigma_0=False
        )
        if not self.multi_obj:
            out["F"] = [-sig]
        else:
            # Approximate secondary objectives for NSGA-II fast search; final score via evaluate()
            open_idx = [i for i in range(self.n_cand) if int(mat[i].sum()) > 0]
            cov_proxy = float(self.a_cand[:, open_idx].sum()) if open_idx else 0.0
            spend_proxy = float(np.sum(mat))
            out["F"] = [-sig, -cov_proxy, spend_proxy]


class GeneticAlgorithmPlacer:
    """A4: Genetic Algorithm / NSGA-II via pymoo with integer repair operator."""

    name = "A4_ga"

    def __init__(
        self,
        *,
        pop_size: int | None = None,
        n_gen: int | None = None,
        multi_objective: bool = False,
    ) -> None:
        self.pop_size = pop_size
        self.n_gen = n_gen
        self.multi_objective = multi_objective

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float = 60.0,
        seed: int = 0,
    ) -> PlacementResult:
        t0 = time.perf_counter()
        n_cand, n_types = len(inst.candidates), len(inst.types)
        if n_cand == 0 or n_types == 0 or inst.budget <= 0.0:
            return evaluate(inst, {}, {}, {}, status="OPTIMAL_TRIVIAL", runtime_s=0.0)

        ga_cfg = inst.cfg.solver.ga_params
        pop = int(self.pop_size if self.pop_size is not None else ga_cfg.get("pop_size", 24))
        gens = int(self.n_gen if self.n_gen is not None else ga_cfg.get("n_gen", 20))

        problem = _PlacementGAProblem(inst, multi_obj=self.multi_objective)
        repair = _BudgetRepair(inst, seed=seed)
        if self.multi_objective:
            algo: Any = NSGA2(
                pop_size=pop,
                sampling=IntegerRandomSampling(),
                crossover=TwoPointCrossover(),
                mutation=PM(prob=0.15),
                repair=repair,
                eliminate_duplicates=True,
            )
        else:
            algo = GA(
                pop_size=pop,
                sampling=IntegerRandomSampling(),
                crossover=TwoPointCrossover(),
                mutation=PM(prob=0.15),
                repair=repair,
                eliminate_duplicates=True,
            )

        res = minimize(
            problem,
            algo,
            ("n_gen", gens),
            seed=seed,
            verbose=False,
        )
        best_x = res.X
        if best_x is None:
            return evaluate(inst, {}, {}, {}, status="GA_EMPTY", runtime_s=time.perf_counter() - t0)
        if best_x.ndim > 1:
            # Pick Pareto solution with best O1 (lowest F[:, 0])
            best_idx = int(np.argmin(res.F[:, 0]))
            best_x = best_x[best_idx]

        mat = np.round(best_x).astype(int).reshape(n_cand, n_types)
        rng = np.random.default_rng(seed)
        o_d, n_d, t_d, _ = _repair_state(inst, mat, rng)
        return evaluate(
            inst,
            o_d,
            n_d,
            t_d,
            status="GA_COMPLETE",
            runtime_s=time.perf_counter() - t0,
        )


class PMedianPlacer:
    """A5: Demand-weighted p-median / k-medoids clustering snapped to candidate sites."""

    name = "A5_pmedian"

    def solve(
        self,
        inst: PlacementInstance,
        *,
        time_limit_s: float = 60.0,
        seed: int = 0,
    ) -> PlacementResult:
        t0 = time.perf_counter()
        n_cand, n_types = len(inst.candidates), len(inst.types)
        if n_cand == 0 or n_types == 0 or inst.budget <= 0.0:
            return evaluate(inst, {}, {}, {}, status="OPTIMAL_TRIVIAL", runtime_s=0.0)

        arrs = _extract_arrays(inst)
        # Estimate target site count p from budget / median single-unit opening cost
        sample_costs = []
        for i_idx in range(n_cand):
            t_v = _feasible_tier_fast(arrs.tier_specs, float(arrs.type_kw[0]))
            if t_v is not None:
                bd = site_cost(
                    parcel_type=arrs.cand_parcel[i_idx],
                    grid_dist_m=float(arrs.cand_grid_dist[i_idx]),
                    tier=t_v,
                    charger_counts={arrs.type_names[0]: 1},
                    cfg=inst.cfg,
                    region_multiplier=float(arrs.cand_reg_mult[i_idx]),
                    cost_multiplier=inst.params.cost_multiplier,
                )
                sample_costs.append(bd.total_inr)
        med_open = float(np.median(sample_costs)) if sample_costs else inst.budget
        p = max(1, min(n_cand, int(inst.budget // max(1.0, med_open))))

        cell_xy = inst.cells[["lat", "lon"]].to_numpy(dtype=float)
        cand_xy = inst.candidates[["lat", "lon"]].to_numpy(dtype=float)
        dem_cols = [f"d_{g}" for g in inst.groups if f"d_{g}" in inst.cells.columns]
        weights = (
            inst.cells[dem_cols].sum(axis=1).to_numpy(dtype=float)
            if dem_cols
            else np.ones(len(inst.cells), dtype=float)
        )

        # Weighted k-means / medoid assignment over cells
        rng = np.random.default_rng(seed)
        probs = weights / max(1e-9, float(weights.sum()))
        centers = cell_xy[
            rng.choice(len(cell_xy), size=min(p, len(cell_xy)), replace=False, p=probs)
        ]

        for _ in range(12):
            dists = np.hypot(
                cell_xy[:, 0:1] - centers[:, 0:1].T, cell_xy[:, 1:2] - centers[:, 1:2].T
            )
            assign = np.argmin(dists, axis=1)
            new_centers = centers.copy()
            for cl in range(len(centers)):
                mask = assign == cl
                if np.any(mask):
                    w_sub = weights[mask]
                    new_centers[cl] = np.average(
                        cell_xy[mask], axis=0, weights=w_sub if w_sub.sum() > 0 else None
                    )
            if np.allclose(new_centers, centers):
                break
            centers = new_centers

        # Snap cluster centers to distinct nearest candidates
        chosen: list[int] = []
        used: set[int] = set()
        for cl in range(len(centers)):
            d_c = np.hypot(cand_xy[:, 0] - centers[cl, 0], cand_xy[:, 1] - centers[cl, 1])
            for idx in np.argsort(d_c):
                ii = int(idx)
                if ii not in used:
                    used.add(ii)
                    chosen.append(ii)
                    break

        mat = np.zeros((n_cand, n_types), dtype=int)
        for ii in chosen:
            mat[ii, 0] = 1
        o_d, n_d, t_d, _ = _repair_state(inst, mat, rng)
        return evaluate(
            inst,
            o_d,
            n_d,
            t_d,
            status="PMEDIAN_COMPLETE",
            runtime_s=time.perf_counter() - t0,
        )
