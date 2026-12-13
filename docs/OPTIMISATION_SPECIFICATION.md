# OPTIMISATION_SPECIFICATION.md — Algorithms, pseudocode, instances, tournament protocol

Model definitions: `METHODOLOGY.md §6–7`. Notation is inherited. Module: `evplan.placement` (+ `evplan.alloc_state`, `evplan.alloc_city`).

## 1. Common interface

```python
@dataclass(frozen=True)
class PlacementInstance:          # immutable, hashable by content
    cells: DataFrame              # h, pop_h, d_hg (design year), region_group r
    existing: DataFrame           # j, S_jg
    candidates: DataFrame         # i, N_max_i, N_max_ik, grid_tiers, cost components
    types: DataFrame              # k, P_k, Q_k, groups K_g, C_eq_k
    tau: sparse.csr_matrix        # cells x facilities, minutes
    decay: DecayFn                # a(tau)
    budget: float                 # B_c (rupees)
    params: PlacementParams       # eps_cov, eps_eq, spacing, seed ...

class Placer(Protocol):
    name: str
    def solve(self, inst: PlacementInstance, *, time_limit_s: float, seed: int) -> PlacementResult: ...

@dataclass
class PlacementResult:
    o: dict[int,int]; n: dict[tuple[int,int],int]; grid_tier: dict[int,int]
    flows: sparse; objective: dict[str,float]   # O1..O4, per-group
    spend: float; ledger: DataFrame; trace: list[Increment]
    status: str; gap: float|None; runtime_s: float; extra: dict
```
All solvers return the same evaluation produced by one shared `evaluate(inst, result)` function (single source of truth for objectives; solvers never self-report objective).

## 2. Candidate algorithms

| ID | Algorithm | Formulation | Complexity / scalability | Strengths | Limits |
|---|---|---|---|---|---|
| A0a | Random feasible | uniform sampling until budget exhausted | O(\|I\|) | sanity floor | — |
| A0b | Population-proportional | spend ∝ cell demand, nearest candidate | O(\|H\|+\|I\|) | policy-naive baseline | ignores capacity/cost |
| A0c | Score-and-rank (weighted MCDA) | top candidates by §10 score until budget | O(\|I\|log\|I\|) | draft baseline | clustering, no marginal reasoning |
| A1 | **Cost-benefit greedy (lazy)** + best-singleton fallback | increment = (site, type-bundle); pick max Δ$\Sigma$/Δcost; flow re-solved incrementally | O(M·\|I\|·ν) naive; lazy evaluation makes re-evals rare (M = increments, ν = cells touched) | fast, produces benefit curve, explainable; known approximation behaviour for budgeted coverage (≈(1−1/√e) with singleton fallback; (1−1/e) with 3-element enumeration — *for the pure coverage case; capacity/grid tiers break guarantees*) | not guaranteed under capacity + tiers |
| A1b | Greedy + 1-swap local search | A1 then improve by swap/add/drop | O(iter·\|I\|²) | closes gap cheaply | local optimum |
| A2 | **MILP** (HiGHS via `highspy`/PuLP; OR-Tools CP-SAT/SCIP as cross-check) | §7 full model | NP-hard; exact up to size measured in NB11 | benchmark, provides bounds and duals | scale |
| A2b | LP relaxation + randomized/threshold rounding + repair | relax $o,n,g$ | LP polynomial | fast bound; shadow prices | rounding loss |
| A3 | Simulated annealing | state = (o,n,tier); moves: add/remove/swap/retype/±unit; cooling geometric; infeasible → repair to budget | O(iter·eval) | anytime | tuning, no bound |
| A4 | Genetic algorithm / NSGA-II (`pymoo`) | chromosome = integer vector n_ik; repair operator; objectives O1,O2,O3 | O(pop·gen·eval) | Pareto sets | tuning cost |
| A5 | p-median / k-medoids location + cost-fit | cluster demand (weighted by $d$), place at medoid-nearest candidate, bundle by cell demand, trim to budget | O(k·\|H\|·iter) | classical baseline | no capacity/cost reasoning |
| A6 | Highway spacing rule (P2) | range-feasibility spacing | O(L) | corridor-specific | corridors only |

## 3. Pseudocode

### 3.1 Lazy cost-benefit greedy (A1)
```
Input: inst, B
state S = {} (opened sites with unit counts); spend = 0; flow = solve_flow(existing only)
heap H = [(upper_bound_ratio(inc), inc) for inc in increments(inst)]   # increments: (i, k-bundle, grid tier delta)
while H not empty:
    pop top (ub, inc); if cost(inc|S) + spend > B: discard; continue
    if inc.stamp != version(S):           # lazy: recompute marginal gain
        gain = delta_Sigma(inc | S)       # incremental flow update restricted to cells within tau1 of inc.site
        push (gain/cost(inc|S), inc with stamp=version(S)); continue
    accept inc: S += inc; spend += cost; log Increment(cost, gain, mix, site)
    version(S)++
best_single = argmax delta_Sigma(single increment) s.t. cost<=B
return better of {S, best_single}; trace = list of accepted increments (feeds benefit curve)
```
Increments are generated per site as bundles: first increment opens the site with its cheapest feasible grid tier and $u$ units; subsequent increments add units (or upgrade tier). This lets greedy choose type mix. Increment gain for coverage-floor handling: ordering phases — Phase 1 add increments by Δcoverage/cost until $\epsilon_{cov}$ met (if feasible), Phase 2 by Δ$\Sigma$/cost.

### 3.2 Benefit curve from trace
```
pts = cumulative (spend_m, gain_m); build upper concave envelope (monotone chain on slopes)
return PiecewiseLinear(pts_env)   # each segment keeps ids of increments it spans
```

### 3.3 State/national allocation by slope-merge (L2)
```
segments = union over cities of envelope segments (slope, width, city)
sort by slope desc; fill budget; apply floors via MILP if semi-continuous constraints active
```
L1 uses cvxpy: variables $B_s$; objective $\sum_sD_s\Phi_\alpha(x_s)$ where $\hat F_s$ is concave piecewise-linear (epigraph form, $\Phi_\alpha$ concave) → convex program; floors via binary $\delta_s$ (HiGHS/SCIP via cvxpy or Pyomo).

### 3.4 Reconciliation
```
for round in 1..R:
    place cities at B_c; leftover L = sum(B_c - spend_c)
    if L < min_increment_cost: break
    rebuild curves from residual (remaining increments), reallocate L, place again (warm start)
```

### 3.5 Simulated annealing (A3) skeleton
```
x = greedy_solution or random_feasible
T = T0
for it in range(N):
    x' = neighbour(x)      # add / remove / swap site / retype / +-1 unit
    x' = repair_budget(x') # drop worst gain-per-cost increments until spend<=B
    d = obj(x') - obj(x)
    if d>=0 or rand()<exp(d/T): x = x'
    T *= cooling
```
Objective call = shared `evaluate` with warm-started flow LP; cache by hash of (o,n).

## 4. Instance classes (all reproducible from seeded generators)

| Class | Candidates \|I\| | Cells \|H\| | Types \|K\| | Purpose |
|---|---|---|---|---|
| XS | 15 | 40 | 2 | enumeration oracle (brute force proves MILP correctness) |
| S | 50 | 150 | 3 | exact for all methods |
| M | 200 | 800 | 4 | exact where possible, tests gaps |
| L | 800 | 4 000 | 5 | greedy vs metaheuristics vs MILP-with-limit |
| XL | 3 000 | 20 000 | 5 | scalability, runtime vs size |
Generators vary demand layout (uniform, monocentric, polycentric, corridor-like), cost heterogeneity (low/high CV), budget tightness (10–100 % of saturation budget), candidate density, capacity tightness. ≥30 instances per cell of the design for S/M, ≥10 for L/XL.

## 5. Tournament protocol (NB13) — pre-registered
Metrics per run: O1 (effective served demand), demand served, coverage, accessibility, gap reduction, cost efficiency (ΔΣ/₹), budget utilisation, fairness indicators (Gini, Atkinson, bottom-decile Acc), runtime, optimality gap to best bound (S/M), stability (CV of O1 over 10 seeds for stochastic methods).
Procedure: identical instance objects; solver time limits fixed (S 60 s, M 300 s, L 600 s, XL 900 s — config); each stochastic method run with seeds 0–9; hyper-parameters tuned on a *tuning split* of instances (Optuna, fixed trials) and reported on a disjoint *test split*.
Analysis: performance profiles (Dolan–Moré), Friedman test with Nemenyi post-hoc on ranks, paired Wilcoxon with Holm correction, bootstrap CIs on gaps, win/tie/loss tables, runtime–size scaling fit. Winner rule (written before running): a method is **recommended for a class** if its median optimality gap ≤ 2 % (S/M) or its median O1 ≥ 98 % of best-known (L/XL), AND not significantly worse on fairness metrics, AND median runtime ≤ interactive budget (city: 60 s). Ties broken by runtime then explainability. Winner may differ by class; the production router selects by instance size.
No method is called optimal unless MILP status = OPTIMAL (gap ≤ tolerance, recorded).

## 6. Solver configuration
HiGHS default (open-source, `highspy`); OR-Tools CP-SAT for cross-checking integer-only reformulations; time limit, MIP gap (default 0.5 %), threads, seed in `config/solver.yaml`. Scale demands to integers/thousands for numerics; verify with XS brute force.

## 7. Validation of the model itself
(i) XS brute-force equals MILP optimum; (ii) single-site analytic case closed-form; (iii) monotonicity in budget; (iv) flow conservation; (v) removing a site's capacity cannot increase O1; (vi) planted-solution recovery on synthetic layouts (NB10/11).
