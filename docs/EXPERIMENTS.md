# EXPERIMENTS.md — Hypotheses, notebooks, tournaments, graphs

Standards: `NOTEBOOK_GUIDELINES.md`. Math: `METHODOLOGY.md`. Algorithms: `OPTIMISATION_SPECIFICATION.md`. Provenance labels: `CONTEXT.md §7`.
**Rule:** pass criteria below are fixed now; changing them after seeing results requires a `DECISION_LOG.md` entry with justification.
**Data tiers:** `SYNTH` (planted truth, default), `REAL-OSM` (one real city road network + OSM POIs, demand still modelled), `REAL-VAHAN` (if obtainable). Every figure title states its tier.
**Seeds:** global `seed=20261212`; stochastic methods seeds 0–9.

## 1. Experimental design principles
1. Planted-truth synthetic instances validate that machinery works (Easy: known optimum by construction; Hard: demand from trip-level simulation).
2. Real-geography instances validate that results are sensible and stable; no answer key is claimed.
3. Weight-free metrics (coverage, effective served demand, Acc, fairness) are the judges; a method cannot win by fitting its own score.
4. Every notebook ends with a **Decision** cell writing to `DECISION_LOG.md` via `evplan.experiments.record_decision()` and results to `experiments/results/<nb>/` (Parquet + JSON manifest).

## 2. Notebook map (IDs are canonical)

Tier: **P0** needed for finale · **P1** strengthens defence · **P2** research depth. All 21 are scaffolded with executable code on synthetic fixtures; P0 get full depth first.

| NB | Title | Tier | Question | Hypothesis | Key metrics | Pass / decision criterion | Feeds |
|---|---|---|---|---|---|---|---|
| 01 | Data exploration & quality | P0 | Is each dataset fit for use? | Charger dedup and boundary joins lose <2 % records | missing %, dup rate, CRS validity, join coverage | all validation rules in `DATA_DICTIONARY` pass or are flagged | `evplan.data` |
| 02 | EV demand estimation | P0 | Does energy-based demand differ materially from EV counts? | Rank of regions by $D$ differs from rank by $N$ (Kendall τ<0.9) in heterogeneous fleets | τ, ΔD by fleet mix | method documented; unit tests pass | `evplan.demand` |
| 03 | Forecast→charging demand | P0 | How should state forecasts reach cities? | Shrinkage λ>0 beats pure registration share on backtest | WAPE, bias | choose λ with lowest rolling-origin WAPE; else λ=0 | `evplan.demand.forecast` |
| 04 | Infrastructure gap | P0 | Do capacity and coverage gaps disagree? | ≥ some regions are capacity-sufficient yet spatially deficient | $g^{cap},g^{cov},g^{acc},g^{eff}$, flag count | flag logic validated on planted cases (100 % detection) | `evplan.gap` |
| 05 | Spatial demand representation | P0 | H3 res and downscaling model? | Log-linear downscale beats pop-proportional on planted truth; res 8 stable vs 7/9 | RMSE vs truth, MAUP Δ in Cov | choose model/res; MAUP Δ<5 pp or documented | `evplan.spatial` |
| 06 | Weight determination comparison (incl. **H4 four-stage pipeline**, payoff table, A6 blend selection) | P1 | Which weighting is defensible? | Methods disagree most where criteria are redundant | weight vectors, VIF, rank corr | §4 decision rule | `evplan.criteria` |
| 07 | Sensitivity, ranking stability, **B3 weight shift on unseen states, B4 85 % site retention** | P1 | How fragile are rankings? | Top-5 states stable (≥80 % acceptability) under Dirichlet noise | RAI, τ_b, top-k Jaccard, critical weights | thresholds in §4 | `evplan.criteria` |
| 08 | Candidate site generation | P0 | Which generators/filters add value? | Demand-seeded candidates improve O1 at equal budget vs OSM-only | O1, #candidates, filter attrition | dominance pruning keeps ≥99 % of optimum on S | `evplan.sites` |
| 09 | Coverage & accessibility | P0 | Which decay and τ thresholds? | Conclusions robust to decay family | Cov, Acc maps, rank corr across decay | report sensitivity; pick default | `evplan.spatial.access` |
| 10 | Greedy optimisation | P0 | Is lazy cost-benefit greedy adequate? | Greedy within 3 % of MILP on S/M | gap, runtime | gap/runtime feed NB13 | A1 |
| 11 | Exact / MILP | P0 | How far can exact go? | HiGHS exact to ≥200 cand. in <5 min | runtime vs size, gap | max exact size recorded; XS=brute force | A2 |
| 12 | Metaheuristics | P1 | Do SA/GA add value over greedy? | SA/GA improve greedy by <1 % at ≫ runtime | gap, runtime, variance | tuned on tuning split only | A3/A4 |
| 13 | **Algorithm tournament** | P0 | Which algorithm per instance class? | Greedy(+swap) wins M/L on runtime at ≤2 % gap | §3 protocol | winner rule in `OPTIMISATION_SPECIFICATION §5` | router |
| 14 | State budget allocation | P0 | Does benefit-curve hierarchy match flat optimum? | Decomposition gap ≤3 % on small national synthetic | decomp. gap, surrogate error, α effects | gap ≤3 % else redesign (D-008) | `evplan.alloc_state` |
| 15 | City budget allocation | P0 | Do city caps stay consistent with placement? | Reconciliation converges in ≤3 rounds; unspent <1 % B | rounds, leftover, hierarchy gap | invariants I1–I4 hold | `evplan.alloc_city` |
| 16 | Charger type & cost optimisation | P1 | Do heterogeneous costs and type mix matter? | Type-aware MILP beats single-type by ≥X % O1 at equal budget (X reported, not preset) | O1, mix, cost CV sweep, pooling error of linear Q | decide $n_{ref}$ and type catalogue | `evplan.costs` |
| 17 | Final spatial placement | P0 | Do lexicographic/ε-constraint beat weighted sum? | ε-constraint reaches Pareto points weighted-sum misses | hypervolume, coverage floor attainment | choose default objective policy | `evplan.placement` |
| 18 | Budget & demand scenarios | P1 | Sensible behaviour when inputs change? | Monotone, saturating budget curves; sensible mix shifts | budget→units, budget→coverage, cost-effectiveness | no sign-flip anomalies (tests) | scenarios |
| 19 | Fairness & underserved regions | P1 | Efficiency–equity frontier? | Moderate α improves bottom-decile Acc at <5 % efficiency loss | Gini, Atkinson, bottom-decile, urban–rural gap | pick default α range, expose in UI | `evplan.alloc_*` |
| 20 | Robustness & uncertainty | P2 | Which uncertainty matters; is robust placement worth it? | CVaR/SAA improves worst-case at small mean loss | Sobol indices, out-of-sample CVaR, regret | recommend nominal vs robust | `evplan.robust` |
| 21 | Final methodology comparison | P1 | Full pipeline vs alternatives? | Proposed hierarchy ≥ flat score-and-rank, pop-proportional, equal-budget on weight-free metrics | all metrics | table + significance tests | report |

## 3. Baselines for system-level comparison (NB14, 15, 19, 21)
B1 equal budget per state · B2 budget ∝ EV count · B3 budget ∝ population · B4 budget ∝ draft-style one-charger-at-a-time greedy (identical cost) · B5 weighted-score ranking + proportional split · B6 flat MILP (small instances only).

## 4. Pre-registered decision rules
**Weighting (NB06/07).** All methods, including H4 (METHODOLOGY §10.1), are run through the *same* acceptance suite of §8. Candidate set: Equal, Entropy, CRITIC, PCA, AHP-proxy, ROC, Hybrid(λ∈{0.25,0.5,0.75}). Acceptable if: (a) mean Kendall τ_b between ranking under the method and under Dirichlet-perturbed weights ≥ 0.85; (b) top-5 state set retained in ≥ 80 % of perturbations; (c) planted-truth criterion-ordering recovery Spearman ≥ 0.8 on Easy instances; (d) scrambled-data control yields near-equal weights (max/min weight ratio < 2) and rank correlation with true ranking ≈ 0. Among acceptable: highest (c); tie → simplest (Equal). If none acceptable: Equal + published sensitivity bands. Weights may differ by level; report per level.
**Hierarchy (NB14/15).** Accept benefit-curve hierarchy if decomposition gap ≤ 3 % on ≥ 20 small national synthetic instances (median) and 90th percentile ≤ 6 %.
**Algorithms.** See `OPTIMISATION_SPECIFICATION §5`.

## 5. Required graphs (each has: question, reading, decision influenced)
| # | Graph | NB |
|---|---|---|
| G1 | Current vs forecast EV energy demand by state (P10–P90 ribbons) | 02,03,20 |
| G2 | Existing effective capacity vs required, by state/city (bar + gap) | 04 |
| G3 | Gap decomposition ($g^{cap},g^{cov},g^{acc}$) heat-table; flagged "sufficient-but-deficient" | 04 |
| G4 | Weighting methods: weight bars, correlation matrix, VIF | 06 |
| G5 | Rank-change slope chart across methods; rank acceptability heatmap | 06,07 |
| G6 | Sensitivity curves (rank vs weight perturbation) | 07 |
| G7 | Algorithm objective comparison (box/violin per class); performance profiles | 13 |
| G8 | Runtime vs problem size (log–log) | 11,13 |
| G9 | Budget vs units / budget vs coverage gain / cost-effectiveness curve | 15,18 |
| G10 | Map: accessibility before/after; existing vs recommended sites; coverage improvement | 09,17 |
| G11 | Lorenz curves and fairness indicators across policies | 19 |
| G12 | Efficiency–equity frontier over α | 19 |
| G13 | Pareto front (O1,O2,O3) with weighted-sum points overlaid | 17 |
| G14 | Scenario comparison (budget × forecast × cost) small-multiples | 18 |
| G15 | Tornado / Sobol indices of requirement | 20 |
| G16 | Decomposition gap and reconciliation convergence | 14,15 |
Every figure is followed by a markdown **Interpretation** cell: what it shows → which decision it changes.

## 6. Scenario grid (NB18)
Budgets: 5 levels from 5 % to 100 % of saturation budget. EV forecast: low/base/high. Charger cost multiplier: 0.8/1.0/1.3 (+ heterogeneity CV low/high). Demand layout: monocentric/polycentric/dispersed. Charger menu: AC-only / DC-only / mixed. Infrastructure: grid-rich/grid-poor. Candidate sets: OSM-only / +demand-seeded / +parcels. Full factorial on S instance, fractional factorial (Latin hypercube, n=60) on M. Sanity assertions: O1 non-decreasing in budget; mix shifts toward DC as dwell-limited demand dominates; no negative gains.

## 7. Output artefacts
`experiments/results/NBxx/{metrics.parquet, figs/, manifest.json}`; manifest = git hash, config hash, data snapshot id, seeds, package versions, runtime.

## 8. Weight-acceptance suite (adopted from `plandraft.md` §9; pass marks are the draft's unless marked)
Test areas: synthetic cities with planted truth (Group A) and real/OSM-geometry areas (Group B). Counts: start with ≥50 per type (FAST: 10), grow until each weight is stable within 2–3 pp or time runs out; report achieved counts and CIs (draft's 300–500 is the target, not a finale requirement). Areas spread across states; poor-OSM areas dropped and listed; neighbouring areas down-weighted (cluster bootstrap).
| ID | Question | Pass mark |
|---|---|---|
| A1 | Recover hidden weights (Easy level: truth = weighted score) | factor-ranking correlation > 0.8 |
| A2 | Find hidden best sites | picks < 10 % worse than planted best |
| A3 | Messy data | gradual degradation with noise, no collapse |
| A4 | Overlapping factors | repeated factors get less weight (CRITIC effect visible) |
| A5 | Scrambled-data smoke alarm | weights ≈ equal; result no better than random |
| A6 | Research-vs-data mix λ | λ with best Hard-level (simulated-driver or planted nonlinear) result **on the tuning split**; then frozen |
| B1 | Data adequacy | broken-data areas removed and listed |
| B2 | Factor agreement/conflict | same pattern across states |
| B3 | Learn on some states, test on others | weights shift < 5 pp on held-out states |
| B4 | Wiggle weights inside allowed ranges | best sites stay selected in ≥ 85 % of combinations |
| B5 | Weight-free scoring (coverage %, mean travel time, unserved demand, fairness) | beats random, population-proportional, existing layout |
| B6 | Trip simulation (P2, optional) | fewer failed trips and shorter queues than baselines |
| B7 | Hide real chargers (low importance) | better than random; a miss is not a failure |
| C1–C4 | Leader vs lagging regions (optional, needs data; leaders chosen by factors independent of ours; 20 % hidden) | C1 clearly > 50 % with stable margin; C2–C4 supporting evidence only |
Decision: weights are accepted only if A, B (B1–B5) pass; C is supporting when data exists. If a group fails, revise and rerun; **marks are not relaxed**. Metric mapping: the objective-based layouts in A2/B5 are scored with the shared `evaluate()`.
Additional pre-registered rules of this project (apply on top): stability thresholds τ_b ≥ 0.85 and top-5 retention ≥ 80 % for *rankings* in NB07; scrambled-control weight ratio max/min < 2.
