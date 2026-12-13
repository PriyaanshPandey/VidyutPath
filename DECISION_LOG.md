# DECISION_LOG.md

Status: `ADOPTED` (design decision, evidence still to be produced by the notebook named) · `CONFIRMED` (notebook evidence recorded) · `OPEN`. Notebooks append rows via `record_decision()`. No experiment has been run yet at the time of writing; every "evidence" cell is therefore the notebook that will provide it.

## A. Audit of `plandraft.md` (keep / modify / replace)

| ID | Draft element | Verdict | Replacement / change | Alternatives considered | Evidence | Limitations | Reconsider if |
|---|---|---|---|---|---|---|---|
| D-000 | Literature basis from `researchpaper.md` | OPEN | File not provided; literature register marked unverified (`METHODOLOGY §13`) | open web search (rejected by master prompt unless critical) | — | no EV-specific precedent claims | file arrives |
| D-001 | Budget expressed as number of chargers $k$ | **Replace** | ₹ budget with heterogeneous costs (site + grid tier + equipment) | fixed $k$ | NB16 | costs are placeholders until sourced | real cost schedules available |
| D-002 | Weighted 7-factor site score drives selection (coverage gain, demand, traffic, public places, readiness, grid, economic) | **Replace** | Direct budgeted capacitated MILP (O1 with coverage/equity constraints). Reasons: coverage-gain, demand and traffic overlap (double counting); grid proximity is a *cost*, not a benefit; weights arbitrary (draft admits one judgment). Score kept for screening/explanation/baseline | weighted sum; goal programming | NB10,11,13,17 | needs candidate flows to be tractable | MILP intractable at target scale and greedy gap >3 % |
| D-003 | Physics-based demand (fleet × km × Wh/km × public share) | **Keep, fix** | Same structure; fix draft claim "one bus ≈ 25 scooters": by its own numbers a bus uses 162 kWh/day vs scooter 1.05 ⇒ ≈ 150× | learned demand | NB02 | parameters unsourced | usage data from CPOs |
| D-004 | Road travel-time coverage with linear decay | **Keep, extend** | Add capacity-aware E2SFCA and flow-based effective service | straight-line; Hansen gravity | NB09 | thresholds placeholder | literature/guidelines contradict thresholds |
| D-005 | Healthy utilisation via queueing (~¼ day) | **Keep, formalise** | Erlang-C with $\rho^\star(n)$, $\varphi_{pk}$; reproduces ≈170 kWh/day for 30 kW | fixed ratio (rejected: unsupported) | NB16, U-04 | $\varphi_{pk}$ assumed | observed sessions available |
| D-006 | Public share as range; MC simulations for ranges | **Keep** | Distributions + LHS/Sobol propagation | point values | NB20 | priors unsourced | — |
| D-007 | Weights: ROC research weights → payoff table → CRITIC adjustment → hybrid λ chosen on hardest test | **Keep (revised 12 Dec per team)** | Implemented in full as **H4** (METHODOLOGY §10.1) with the draft's acceptance suite A1–A6/B1–B7/C1–C4 and pass marks (EXPERIMENTS §8). Still compared with Equal/Entropy/CRITIC/PCA/AHP/ROC under the same suite. Safeguard: λ frozen from tuning split, checked on held-out states (B3) and varied simulator assumptions. Scope: weights drive screening, score baseline and display index, not the optimiser (D-002) | H4 only; single method | NB06,07 | no ground truth for "importance"; unsourced rank prior | researchpaper shows better-established EV weighting |
| D-008 | State/city allocation: add one charger at a time to state with most unserved demand | **Replace** | Benefit-curve hierarchy: city curves from greedy traces → slope-merge (L2) → α-fair L1 with floors; reconciliation loop. Reason: unit-cost heterogeneity, consistency with site level, fairness | flat national MILP (small-n benchmark); independent score-based splits | NB14,15 | decomposition gap to be measured | gap >3 % median |
| D-009 | H3 ~500 m tiles | **Keep** | H3 res 8; MAUP test vs 7/9 | admin units, square grid | NB05 | modelled sub-city EVs | — |
| D-010 | Validation groups A (planted truth), B (real areas, baselines), C (leader regions) with 300–500 areas/type | **Modify** | A and B kept (tiered, far smaller counts); C demoted to optional context (data unavailable, partly circular, subsidies); scrambled-data control kept | all three at scale | NB06,07,13,21 | smaller samples ⇒ wider CIs | leader data obtainable |
| D-011 | Trip-level driver simulation as fair judge | **Keep as P2** | optional external judge in NB21 | analytical metrics only | NB21 | behavioural assumptions | time permits |
| D-012 | Benchmarking against Indian/world leaders | **Demote** | context only; never decides allocation | — | — | — | — |
| D-013 | Algorithm choice by tournament with exact benchmark, Friedman/Nemenyi | **Keep, extend** | add pre-registered winner rule, instance classes, router by size | pick greedy a priori | NB13 | — | — |
| D-014 | Separate urban/highway/village set-ups | **Keep, defer** | urban P0; highway/village P2 (range-based coverage) | single set-up | — | — | corridors required by jury |

## B. Additional design decisions
| ID | Decision | Status | Evidence |
|---|---|---|---|
| D-020 | Default objective policy = lexicographic/ε-constraint, weighted-sum as baseline | ADOPTED | NB17 |
| D-021 | α-fair national allocation, α exposed as policy knob | ADOPTED | NB19 |
| D-022 | Single design-year demand blend $\lambda_f$ (no phasing in P0) | ADOPTED | NB18 |
| D-023 | Existing stations inside same flow model as new sites | ADOPTED | NB10,11 (XS brute force) |
| D-024 | HiGHS primary solver (open-source), OR-Tools cross-check | ADOPTED | NB11 |
| D-025 | Synthetic fixtures are default tier; no real-world claims from SYNTH | ADOPTED | — |
| D-026 | NB01 real-data ingestion & dedup validated across 36 states/UTs (dedup F1=1.0, coord loss=0.295%) | CONFIRMED | experiments/results/NB01/nb01_quality_table.parquet |
| D-027 | NB05 H3 res-8 + log_linear downscaling selected (RMSE 0.6 vs pop_prop 0.5; MAUP max delta=0.07 pp) | OPEN | experiments/results/NB05/nb05_downscale_comparison.parquet |
| D-028 | NB09 linear decay confirmed default (Kendall tau_b=0.880 vs exp/gauss; L-class tau build=0.152s) | CONFIRMED | experiments/results/NB09/nb09_decay_sensitivity.parquet |
| D-029 | NB02 present-day 36-state energy demand model validated (tau=0.781, Bus/2W ratio=150.9x) | CONFIRMED | experiments/results/NB02/nb02_state_demand_present.parquet |
| D-030 | NB04 present-day 36-state gap vector & HiGHS flow LP validated (planted flag detection=100%, real district g_eff=0.468) | CONFIRMED | experiments/results/NB04/nb04_state_gaps_present.parquet |
| D-031 | NB08 candidate generation + dominance pruning validated on REAL-OSM district (min retention=99.84%) | CONFIRMED | experiments/results/NB08/nb08_pool_comparison.parquet |
| D-032 | NB10 lazy greedy A1 & concave benefit_curve validated (median +350.2% O1 vs A0c; M-class=3.75s) | CONFIRMED | experiments/results/NB10/nb10_algorithm_comparison.parquet |
| D-033 | NB11 exact HiGHS MILP validated vs XS oracle & OR-Tools (pruning retention=100.00%, M runtime=20.80s) | CONFIRMED | experiments/results/NB11/nb11_milp_scalability.parquet |
| D-034 | NB12 tuned SA/GA evaluated on disjoint split (SA vs greedy=+0.00% O1) | CONFIRMED | experiments/results/NB12/nb12_metaheuristic_test_results.parquet |
| D-039 | NB06 H4 weighting evaluated across 36 states (best lambda=0.25, A1 rho=0.981, A3 tau=0.958) | CONFIRMED | experiments/results/NB06/nb06_lambda_ablation.parquet |
| D-040 | NB07 cross-setting discriminant profiles (urban/highway/village) verified via 2-axis suite | CONFIRMED | experiments/results/NB07/nb07_suite_metrics.parquet |
| D-036 | NB14 slope-merge matches LP oracle (max_rel_err=8.51e-08) & I1-I4 hold on 36-state plan | CONFIRMED | experiments/results/NB14/nb14_slope_merge_vs_lp.parquet |
| D-037 | NB15 36-state alpha-fair allocator validated (alpha=0->1 underserved share: 0.500->0.500) | CONFIRMED | experiments/results/NB15/nb15_36state_allocations.parquet |
| D-041 | NB16 36-state alpha sweep confirmed (Gini alpha=0->2: 0.553->0.553) | CONFIRMED | experiments/results/NB16/nb16_alpha_fairness_sweep.parquet |
| D-038 | NB17 AUGMECON Pareto (5 pts), G6 accessibility improvement & LP dual explainability validated | CONFIRMED | experiments/results/NB17/nb17_pareto_frontier.parquet |
| D-042 | NB18 LHS P10/P50/P90 uncertainty bands & Spearman sensitivity attribution verified | CONFIRMED | experiments/results/NB18/nb18_uncertainty_bands.parquet |
| D-043 | NB19 Rockafellar-Uryasev SAA+CVaR winner=MILP_Nominal, minimax_regret=MILP_Nominal | CONFIRMED | experiments/results/NB19/nb19_saa_scenario_matrix.parquet |
| D-044 | NB20 missing-data masking evaluated (40% masked O1 retention=100.0%) | CONFIRMED | experiments/results/NB20/nb20_missing_masking.parquet |
| D-045 | NB21 36-state cost & budget scenario sensitivity validated across low/base/high | CONFIRMED | experiments/results/NB21/nb21_cost_budget_sensitivity.parquet |
| D-035 | NB13 tournament winners saved for router: {'XS': 'A2_milp', 'S': 'A2_milp', 'M': 'A2_milp', 'L': 'A1_greedy', 'XL': 'A1_greedy'} (Friedman p=6.57e-10) | CONFIRMED | experiments/results/NB13/winners.json |
