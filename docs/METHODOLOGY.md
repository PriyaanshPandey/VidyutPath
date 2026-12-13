# METHODOLOGY.md — Mathematical specification

Terminology and provenance labels: `CONTEXT.md`. Solver-ready models, pseudocode, instance classes: `OPTIMISATION_SPECIFICATION.md`. All numeric defaults below are **ASSUM placeholders** until sourced; they live in `config/params.yaml`, never in code.

## 1. Notation

| Symbol | Meaning | Unit |
|---|---|---|
| $s\in S$, $c\in C_s$ | states; planning regions in state $s$ | — |
| $h\in H_c$ | H3-8 demand cells of region $c$ | — |
| $j\in J_c$ | existing stations (deduplicated) | — |
| $i\in I_c$ | candidate sites (post-filter) | — |
| $f\in F_c=J_c\cup I_c$ | any facility | — |
| $k\in K$ | charger type; power $P_k$ (kW), efficiency $\eta_k$ | kW, – |
| $v\in V$, $g\in G$ | vehicle category; compatibility group; $K_g\subseteq K$ compatible types | — |
| $t\in T$; $t_0$, $t_d$ | years; base year; design year (default 2030) | yr |
| $\omega\in\Omega$ | scenario (forecast, cost, availability) | — |
| $N^\omega_{v,c,t}$ | active EVs | vehicles |
| $d_v,\ e_v$ | daily km, battery-side energy per km | km/day, kWh/km |
| $\pi_{v,c}$ | public-charging share of energy | – |
| $D^\omega_{c,t}$, $d^\omega_{hg,t}$ | public energy demand (region, cell×group) | kWh/day |
| $Q_k$ | queue-safe deliverable energy per unit | kWh/day |
| $S_j$ | effective existing capacity at $j$ | kWh/day |
| $\tau_{hf}$ | road travel time cell→facility | min |
| $a(\tau)$ | distance-decay credit ∈[0,1] | – |
| $\text{pop}_h$ | resident population of cell | persons |
| $C_{ik}$ etc. | cost components (§11) | ₹ |
| $B,\ B_s,\ B_c$ | national / state / city budget | ₹ |
| $o_i,\ n_{ik},\ g_{im}$ | site-open, units of type $k$, grid-tier binary | — |
| $x_{hfg}$ | energy of cell $h$, group $g$ served by facility $f$ | kWh/day |

## 2. Problem structure

One consistent objective family at every level: **maximise effective served public-charging demand at the design year, subject to budget, with coverage and equity requirements**. Different *formulations* per level, coupled by benefit curves (§6):

| Level | Decision | Formulation | Solver |
|---|---|---|---|
| L1 national | $B_s$ | Concave resource allocation with α-fairness + semi-continuous floors | cvxpy/HiGHS |
| L2 state | $B_c$ | Same, on city curves | merge-by-slope (+HiGHS for floors) |
| L3 city/site | $o_i,n_{ik}$ | Budgeted capacitated multi-type location–allocation MILP | greedy / HiGHS / tournament |

Coupling: L3 builds curves $F_c$ (bottom-up); L1/L2 set caps (top-down); the cap enters L3 as constraint (C5); residual budget is returned and reallocated (§6.4).

## 3. Demand estimation

### 3.1 EV population → public energy
Active fleet: $N_{v,c,t}=R_{v,c,t}\cdot\bar s_v(\text{age})$ (registrations × survival; survival = 1 until age data exists).

$$D^\omega_{c,t}=\kappa_{day}\sum_{v}\frac{N^\omega_{v,c,t}\,d_v\,e_v}{\eta_{chg,v}}\;\pi_{v,c},\qquad \pi_{v,c}=1-H_{v,c}\,\phi_v$$

$H_{v,c}$ = share of owners with home/depot charging (Beta prior; mean linked to urbanisation/housing covariates when available), $\phi_v$ = share of their energy charged there, $\kappa_{day}$ = design-day factor (≥1). Parameters $d_v,e_v,\pi,\kappa$ are random variables $\theta$ (distribution family + source in `config/params.yaml`).
Reference illustration from `plandraft.md` (2W 30 km/35 Wh/km, 3W 80/80, 4W 40/130, bus 180/900) reproduces its arithmetic; these are unsourced illustrations.

### 3.2 Charger effective capacity (queue-safe)
Session length $S_k=\bar E_g/(P_k\eta_k)$ h. Peak-hour arrivals $\lambda$, offered load $A=\lambda S_k$. Erlang-C wait probability for $n$ servers
$$C(n,A)=\frac{\frac{A^n}{n!}\frac{n}{n-A}}{\sum_{m=0}^{n-1}\frac{A^m}{m!}+\frac{A^n}{n!}\frac{n}{n-A}}.$$
Define $\rho^\star(n)=\max\{A/n:\ C(n,A)\le\epsilon_w\}$ (default $\epsilon_w$ ASSUM). With $\varphi_{pk}$ = share of daily energy delivered in the busiest hour:
$$Q_k(n)=\frac{n\,P_k\,\eta_k\,\rho^\star(n)}{\varphi_{pk}}\ \text{kWh/day}.$$
Check: $P=30,\eta=.95,\rho^\star=.6,\varphi_{pk}=.10\Rightarrow Q\approx171$, matching the draft's ≈170. For MILP linearity use $Q_k:=Q_k(n_{ref})/n_{ref}$ (conservative, $n_{ref}=2$); NB16 quantifies the pooling error.
Existing capacity: $S_j=a^{up}_j\sum_k n_{jk}Q_k$ ($a^{up}_j$ = uptime, observed if available else ASSUM).

### 3.3 Forecast → city demand
$R_{v,c,t}=R_{v,s,t}\,\sigma_{v,c,t}$ with $\sigma_{v,c,t}=(1-\lambda_t)\sigma^{reg}_{v,c,t_0}+\lambda_t\sigma^{cov}_{v,c}$ where $\sigma^{cov}$ is the covariate share (population × activity), $\lambda_t\in[0,1]$ non-decreasing, fitted by rolling-origin backtest on VAHAN history minimising WAPE; fallback $\lambda_t=0$. Identity: $\sum_{c\in s}R_{v,c,t}=R_{v,s,t}$ (tested).
Forecast uncertainty: scenarios {low, base, high} from supplied forecasts plus $\ln N^\omega=\ln\hat N+\varepsilon_t$, $\varepsilon_t\sim\mathcal N(0,\sigma_f^2(t-t_0))$ ($\sigma_f$ ASSUM unless back-tested).

### 3.4 Cell-level demand
$d_{hg,t}=D_{c,t,g}\,w_{hg}$, $\sum_h w_{hg}=1$, with $w_{hg}\propto\prod_m z_{hm}^{\gamma_{gm}}$ ($z$: population, night-light residual after population, road density, POI density, income proxy). Three models compared in NB05: (a) population-proportional, (b) log-linear with fitted $\gamma$, (c) gradient-boosted on pincode-level registrations when available. Uncertainty: $w_g\sim\text{Dirichlet}(\xi\hat w_g)$.

## 4. Gap, coverage, accessibility

### 4.1 Coverage (road-network)
$a(\tau)=\text{clip}\!\left(\frac{\tau_1-\tau}{\tau_1-\tau_0},0,1\right)$ with $(\tau_0,\tau_1)$ by region type (urban 3/10 min, village 10/25 min — draft placeholders; alternatives: exponential, Gaussian; NB09). Existing coverage of a cell $\text{cov}_h=\max_j a(\tau_{hj})$; region coverage $\text{Cov}_c=\sum_h d_h\,\text{cov}_h/\sum_h d_h$. $\tau$ from directed road graph (cell→facility), never straight-line; no road path ⇒ $a=0$.

### 4.2 Capacity-aware accessibility (E2SFCA)
$$R_j=\frac{S_j}{\sum_h d_h\,a(\tau_{hj})},\qquad \text{Acc}_h=\sum_j a(\tau_{hj})\,R_j.$$
$\text{Acc}_h\ge1$: nearby capacity covers decayed demand. Deficit $g^{acc}_c=\sum_h d_h\big(1-\min(1,\text{Acc}_h/\theta_{acc})\big)/\sum_h d_h$.

### 4.3 Effective service (core gap measure)
Existing network flow LP (existing stations only):
$$\Sigma_0=\max_{x\ge0}\sum_{h,j,g}a_{hj}x_{hjg}\ \ \text{s.t.}\ \sum_{j}x_{hjg}\le d_{hg},\ \ \sum_{h,g}x_{hjg}\le S_j .$$
Unmet effective demand $U_c=D_c-\Sigma_0$ (kWh/day, ≥0); $g^{eff}_c=U_c/D_c$.

### 4.4 Gap vector (per region, per year, per scenario)
| Measure | Definition | Answers |
|---|---|---|
| EV population | $\sum_v N$ | — |
| Energy demand | $D$ | how much energy |
| Required capacity (energy) | $R^{E}=D$ (kWh/day), in units $=D/Q_k$ | capacity needed |
| Existing / effective capacity | $\sum_j\sum_kn_{jk}Q_k$ / $\sum_jS_j$ | what exists / what works |
| Capacity gap | $g^{cap}=\max(0,D-\sum_jS_j)/D$ | aggregate shortfall |
| Coverage gap | $g^{cov}=1-\text{Cov}$ | spatial reach |
| Accessibility gap | $g^{acc}$ | capacity-aware reach |
| **Effective gap** | $g^{eff}=U/D$ | combined, used for allocation |
| Future gap | same at $t_d$ | forecast pressure |
| Coverage requirement | min-cost placement reaching $\text{Cov}\ge\kappa_{cov}$ (§7, objective O4 with C7) | spatial need |
Flag **"capacity-sufficient but spatially deficient"**: $g^{cap}<\epsilon\wedge g^{cov}>\theta$. **Requirement** (no budget) = max over energy and coverage requirements; **recommendation** = budget-constrained (§7).
No fixed EV-per-charger ratios are used for decisions; they are reported only as descriptive indicators.

## 5. Spatial representation
| Unit | Verdict | Use |
|---|---|---|
| Admin boundary | keep | allocation units (state, region) |
| **H3 res 8** | **chosen** | demand cells (uniform area, neighbours, hierarchical roll-up; NB05 tests res 7/8/9 for MAUP sensitivity) |
| Road-network nodes | keep | travel-time computation (cell centroid snapped to nearest node) |
| Raw grid cells | reject | H3 better for neighbour/distance structure |
| Demand points | reject as primary | non-reproducible; allowed for synthetic |
| Traffic zones | optional | only if supplied |

Travel times: speed by OSM highway class × congestion multiplier (ASSUM), multi-source Dijkstra on the reversed graph from each facility with cutoff $\tau_1$ → sparse CSR $\tau_{hf}$.
**Candidate generation:** (1) OSM fuel stations, parking, malls, markets, offices, public buildings; (2) supplied land parcels; (3) substation-adjacent points; (4) demand-seeded points at road nodes in high-$U_h$ cells (flagged `needs_land_verification`). **Hard filters:** road access; min spacing to existing (config); land available; grid feasible with $p^{grid}_i\ge p_{min}$ (unknown ⇒ kept, flagged, cost uncertainty widened). **Dominance pruning:** drop $i$ if ∃$i'$ with $\{h:a_{hi}>0\}\subseteq\{h:a_{hi'}>0\}$, $a_{hi}\le a_{hi'}$ ∀h, cost$\ge$ and capacity$\le$.

## 6. Hierarchical allocation and budget consistency

### 6.1 Benefit curves (bottom-up)
For region $c$, $F_c(b)=\max\{\Delta\Sigma(\mathbf o,\mathbf n):\text{cost}\le b\}$, $\Delta\Sigma=\Sigma-\Sigma_0$ at design demand. Obtained from the cost-benefit greedy trace (increments $m$: cost $\beta_{cm}$, gain $f_{cm}$, type mix $\mathbf n_{cm}$) and optionally MILP points; take the upper concave envelope $\hat F_c$ (slopes sorted decreasing). Each increment retains its unit mix and site ids ⇒ state/city "previews" equal final placements.
Cities lacking spatial data use surrogate $F_c(b)=\min\{b/\bar\gamma_c,\ U_c\}$, $\bar\gamma_c$ = cheapest ₹ per effective kWh/day (NB14/15 quantify surrogate error).

### 6.2 State level (L2): city split
$\hat F_s(b)=\max\{\sum_{c}\hat F_c(b_c):\sum_c b_c=b\}$ — for concave piecewise-linear curves, merge all increments by slope; optimal. Floors/ceilings: $b_c\in\{0\}\cup[b^{min}_c,b^{max}_c]$ ($b^{max}_c$ = saturation) → small MILP.

### 6.3 National level (L1): state split
$$\max_{B_s}\ \sum_s D_s\,\Phi_\alpha(x_s),\quad x_s=\frac{\Sigma_{0,s}+\hat F_s(B_s)}{D_s}\in[0,1],\quad \sum_sB_s\le B,\ \ B_s\in\{0\}\cup[B^{min},B^{max}_s]$$
$\Phi_\alpha(x)=\frac{x^{1-\alpha}}{1-\alpha}$ ($\alpha\ne1$), $\ln x$ ($\alpha=1$). $\alpha=0$: pure efficiency (total effective served demand); $\alpha\uparrow$: favours worse-served states; $\alpha\to\infty$: max-min. Optional per-state ceiling on share of $B$. **Equal budgets are not "fair"**; fairness is defined on outcomes (§8). $\alpha$ is a policy parameter selected via the efficiency–equity frontier (NB19), exposed in the UI.

### 6.4 Consistency and reconciliation
1. $\sum_sB_s\le B$ (L1). 2. $\sum_{c\in s}B_c\le B_s$ (L2). 3. $\text{spend}_c=\sum_i[C^{site}_io_i+\sum_mC^{grid}_{im}g_{im}+\sum_kC^{eq}_{k}n_{ik}]\le B_c$ (C5).
Indivisibility leaves $L=\sum_c(B_c-\text{spend}_c)\ge0$; rerun L1/L2 on $L$ with curves recomputed from the residual state (remaining increments), ≤3 rounds; unspent remainder < cheapest feasible increment and is reported. Realised benefit vs envelope value reported as **hierarchy gap**; vs flat national MILP on small synthetic instances as **decomposition gap** (NB14/15).

## 7. Site placement model (L3)
Sets: $H,G,J,I,K,M$ (grid tiers incl. $m=0$ existing spare connection). Parameters: $d_{hg}$ (design-year, §7.1), $a_{hf}$, $S_{jg}$ (existing capacity allocated to group $g$ by compatible-type share), $Q_k$, $P_k$, $N^{max}_i$ (bays), $\bar P_{im}$ (kW of tier), costs (§11).
Variables: $o_i\in\{0,1\}$, $n_{ik}\in\mathbb Z_{\ge0}$, $g_{im}\in\{0,1\}$, $x_{hfg}\ge0$, $q_{ikg}\ge0$ (capacity of type $k$ at $i$ allocated to group $g$), $c_h\in\{0,1\}$, $z\ge0$.
**Objective O1 (primary):** $\max\ \sum_{h,g}\Big(\sum_{j}a_{hj}x_{hjg}+\sum_ia_{hi}x_{hig}\Big)$ — effective served demand; existing stations are fixed-capacity facilities in the same flow, so marginal gain correctly accounts for rerouting.
Constraints:
- (C1) $\sum_fx_{hfg}\le d_{hg}$
- (C2) $\sum_hx_{hjg}\le S_{jg}$
- (C3) $\sum_hx_{hig}\le\sum_{k\in K_g}q_{ikg}$; $\sum_{g:k\in K_g}q_{ikg}\le Q_kn_{ik}$
- (C4) $\sum_kn_{ik}\le N^{max}_io_i$; $\sum_kP_kn_{ik}\le\sum_m\bar P_{im}g_{im}$; $\sum_mg_{im}=o_i$
- (C5) $\sum_i\big[C^{site}_io_i+\sum_mC^{grid}_{im}g_{im}+\sum_kC^{eq}_kn_{ik}\big]\le B_c$
- (C6) spacing: $o_i+o_{i'}\le1$ for $\tau_{ii'}<\tau_{sp}$ (optional)
- (C7) coverage floor: $c_h\le\bar c_h+\sum_{i:\tau_{hi}\le\tau_0}o_i$; $\sum_h\text{pop}_hc_h\ge\epsilon_{cov}\sum\text{pop}_h$ (with slack $s_{cov}$ penalised if infeasible)
- (C8) equity: for region groups $r$ (wards/peri-urban/low-activity), $z\le\text{Cov}_r$, $\text{Cov}_r\ge\epsilon_{eq}$
- (C9) $n_{ik}\le N^{max}_{ik}$ per type (e.g. HD only at suitable sites)
**Other objectives:** O2 coverage $\max\sum\text{pop}_hc_h$; O3 equity $\max z$; O4 cost $\min$ spend.
**Default solve (lexicographic + ε-constraint):** (1) max O1 s.t. C1–C9; (2) fix O1 ≥ $(1-\delta)$O1*, min O4. **Pareto exploration:** AUGMECON over (O1,O2,O3). **Weighted sum** $\sum\lambda_mO_m$ is a *baseline only* — it cannot reach non-convex Pareto points and its weights are arbitrary (NB17/21 test this).
### 7.1 Design demand
$d_{hg}=\lambda_f\,\mathbb E_\omega[d^\omega_{hg,t_d}]+(1-\lambda_f)\,d_{hg,t_0}$ ($\lambda_f$ ASSUM; NB18 sweeps it). Multi-period phasing is P2.
### 7.2 Complexity
NP-hard (generalises MCLP/capacitated facility location). Size: binaries $|I|(1+|M|)$, integers $|I||K|$, flows $\le\sum_h|\{f:a_{hf}>0\}||G|$ (sparse via cutoff). Exact solve practical to ~10³ candidates × 10⁴ cells with pruning (to be measured, NB11); beyond that greedy/metaheuristic with MILP-validated gaps.

## 8. Fairness and underserved areas
Indicators (population-weighted, on $\text{Acc}_h$ and $\text{cov}_h$): Gini; Atkinson $A_\varepsilon$; bottom-decile mean $\text{Acc}$; urban–rural coverage gap; share of population in underserved cells ($\text{Acc}_h<\theta_u$); min state/region coverage after deployment; Lorenz curves.
Roles: (i) outcome constraint C8; (ii) α-fair allocation (§6.3); (iii) evaluation metric in every tournament. Fairness ≠ identical budgets.

## 9. Uncertainty and robustness
Sources: forecast, $d_v,e_v,\pi,\kappa$, cell downscaling (Dirichlet), costs (log-normal), grid feasibility ($p^{grid}_i$ Bernoulli), site availability ($q_i$ Bernoulli), missing data.
1. **Propagation:** LHS/Sobol over $\theta$, $R$ draws (config) → P10/P50/P90 for $D$, requirement, gaps; Sobol indices identify dominant uncertainty (NB20).
2. **Robust placement (SAA):** scenarios $\Omega$ share $(o,n,g)$; per-scenario flows. $\max\ (1-\lambda_r)\frac1{|\Omega|}\sum_\omega\Sigma^\omega+\lambda_r\Big(\eta-\frac{1}{(1-\beta)|\Omega|}\sum_\omega u_\omega\Big)$, $u_\omega\ge\eta-\Sigma^\omega,\ u_\omega\ge0$ (Rockafellar–Uryasev CVaR of low tail). Also minimax regret. Compare nominal vs SAA vs CVaR vs regret on out-of-sample scenarios (NB20).
3. **Site stability:** inclusion frequency across scenarios/weights/seeds reported per site.
4. **Missing data:** randomly mask $p\%$ of inputs; measure rank and placement overlap decay.
Observed/forecast/assumed/model-estimated are distinct columns in all outputs (CONTEXT §7).

## 10. Criteria and weighting (display, screening, baselines)
Role: **Priority Index** for states/regions (explanatory ranking), **feasibility score** to pre-screen candidates, and baseline "score-and-rank" placement. Allocation (§6–7) uses direct objectives, so no weight can alter budget totals — only displayed rankings and the baseline. Criteria differ by level:
- National/state/region: $g^{eff}_{t_0},g^{eff}_{t_d},g^{cov},g^{acc}$, demand growth, cost-effectiveness ($\hat F$ slope at 0), grid readiness.
- Site screening: grid cost, land readiness, dwell-POI, traffic exposure, spacing slack.
Preprocess: direction alignment, winsorise 5/95, min–max. Redundancy: pairwise $r$, VIF.
| Method | Formula | Assumptions / limits |
|---|---|---|
| Equal | $w_j=1/n$ | baseline; ignores redundancy |
| Entropy | $p_{ij}=x_{ij}/\sum_ix_{ij}$, $e_j=-\frac1{\ln m}\sum_ip_{ij}\ln p_{ij}$, $w_j\propto1-e_j$ | dispersion ≠ importance; sample-dependent |
| CRITIC | $C_j=\sigma_j\sum_l(1-r_{jl})$, $w\propto C$ | penalises redundancy; rewards noisy criteria |
| PCA | $w_j\propto\sum_q\lambda_q|\ell_{jq}|$ | variance explained ≠ policy importance |
| AHP | principal eigenvector of pairwise $A$; $CR=\frac{\lambda_{max}-n}{(n-1)RI}\le0.1$ | needs expert judgement; proxy $A$ from stated priority ranking if no experts |
| ROC (draft stage 1) | $w_r=\frac1n\sum_{q=r}^n\frac1q$ | pure rank-order assumption |
| Hybrid (draft) | $w=\lambda w^{ROC}+(1-\lambda)w^{CRITIC}$ | $\lambda$ must not be tuned on one simulator |
| **H4 four-stage pipeline (plandraft §8)** | ROC prior → payoff table → CRITIC adjustment → hybrid blend with ranges → acceptance suite (§10.1) | the draft's method, implemented in full; competes with the others under the same suite |
| Optimisation-implied | shadow prices / Pareto trade-offs from §7 | diagnostic: what weights the optimum *implies* |
Stability: Dirichlet perturbation of $w$ → rank acceptability, Kendall $\tau_b$, top-$k$ Jaccard, critical-weight (smallest change flipping a rank), effect on state/city allocation under a score-driven baseline. Weights may differ per level. **Pre-registered decision rule** (`EXPERIMENTS.md §4`): pick the method meeting stability thresholds with best planted-truth recovery; otherwise Equal + reported sensitivity.
### 10.1 H4 — the four-stage weighting pipeline (from `plandraft.md` §8–9), specified exactly
Criteria $j=1..n$ for the site-level score: coverage gain, demand, traffic, public places, petrol-pump/parking readiness, grid proximity (as cost-ease), economic activity (night-light residual). Scores $s_{ij}\in[0,1]$; site score $\text{Score}_i=\sum_jw_js_{ij}$. Separate weight sets per setting $\in$ {urban, highway(P2), village(P2)}.
**Stage 1 — research prior.** Ranks $r_j$ from published guidelines (placeholder ranking in `config/weights.yaml`, ASSUM until `researchpaper.md`/sources fill it). ROC weights $w^R_j=\frac1n\sum_{q=r_j}^{n}\frac1q$; allowed range $[l_j,u_j]=[w^R_j(1-\delta_j),\,w^R_j(1+\delta_j)]$ ($\delta_j$ configured).
**Stage 2 — payoff (trade-off) table.** For each criterion $j$ and each test area $a$: place $k_a$ (budget-equivalent) sites maximising criterion $j$ alone (greedy, $\epsilon_{cov}$ off); score that layout on every criterion $l$: $M^{(a)}_{jl}=\text{crit}_l(\text{layout}_j)/\text{crit}_l(\text{layout}_l)\in[0,1]$ (1 = as good as the criterion's own best). Report mean $M$ and conflict $1-M_{jl}$.
**Stage 3 — CRITIC adjustment.** Stack rows $(a,j)$ of all $M^{(a)}$ into matrix $Y$; $C_l=\sigma_l\sum_{m}(1-r_{lm})$ on $Y$ (also a variant on the site-level matrix $S$); $w^C=C/\sum C$. Blend $\tilde w=\lambda w^R+(1-\lambda)w^C$, then project onto $\{w\ge0,\sum w=1,l_j\le w_j\le u_j\}$ (Euclidean projection / small QP). Coverage is additionally protected by the **floor** C7 ($\text{Cov}\ge\epsilon_{cov}$ before other objectives).
**Stage 4 — acceptance suite.** Weights accepted only if the whole suite in `EXPERIMENTS §8` passes (draft pass marks A1–A6, B1–B7, C1–C4 as adopted there). $\lambda$ is chosen by test A6 on the *tuning split of areas* and then **frozen**; reported on held-out states (B3) and under varied simulator assumptions so it cannot overfit one simulator. Output: weights as ranges + per-site stability (share of weight combinations in the allowed box that still select the site; B4).
**Where H4 weights are used:** site Priority/feasibility score for screening and explanation, the score-and-rank baseline A0c, and the displayed state/city Priority Index. They do **not** override the optimiser's budget or site choice (D-002).
The payoff table is also kept as a **diagnostic of criterion conflict**.

## 11. Cost model (heterogeneous)
$$\text{cost}_i=C^{site}_io_i+\sum_mC^{grid}_{im}g_{im}+\sum_kC^{eq}_kn_{ik},\qquad C^{site}_i=c^{civil}(\text{parcel}_i)\,\mu_{region}+c^{land}_i+c^{comm},$$
$$C^{grid}_{im}=\gamma^{fix}_m+\gamma^{km}\,\ell_i\,\mathbb 1[m>0]+\gamma^{tr}_m\ \ (\ell_i\text{ = road/line distance to nearest feasible grid point}).$$
Equipment by type from `cost_catalog`. Uncertainty: $\ln C\sim\mathcal N(\mu,\sigma^2)$ per component; unknown grid data ⇒ widened $\sigma$. Opex excluded (P2: NPV). Ledger: every cost component stored per site and rolls up to city/state/national (invariant I4).

## 12. Explanation payload (per recommendation)
Inputs used (with provenance), $D$, $S$, $\text{Acc}$ before/after, $\Delta\Sigma$, $\Delta\text{Cov}$, $\Delta$fairness indicators, cost breakdown, marginal gain per ₹ and rank in greedy order, binding constraints and dual values (LP relaxation), next-best alternatives with Δobjective, inclusion frequency under scenarios, data-quality flags.

## 13. Literature register (UNVERIFIED — `researchpaper.md` not provided)
Citations are from memory of canonical sources; **verify before any publication claim**. No performance claims are made from literature.
| Method | Class | Source (verify) |
|---|---|---|
| Maximal covering location | Established | Church & ReVelle 1974 |
| p-median | Established | Hakimi 1964 |
| Capacitated facility location | Established | standard OR texts |
| Greedy for monotone submodular / budgeted max coverage | Established | Nemhauser–Wolsey–Fisher 1978; Khuller–Moss–Naor 1999 |
| 2SFCA / E2SFCA | Established (health access) → **adapted** to EV charging | Luo & Wang 2003; Luo & Qi 2009 |
| Erlang-C for plug sizing | Established queueing → **adapted** | Erlang |
| CRITIC; Entropy; AHP; ROC weights | Established | Diakoulaki et al. 1995; Shannon; Saaty 1980; Barron & Barrett 1996 |
| α-fair allocation | Established (networks) → **adapted** | Mo & Walrand 2000 |
| AUGMECON | Established | Mavrotas 2009 |
| CVaR / SAA | Established | Rockafellar & Uryasev 2000 |
| NSGA-II | Established | Deb et al. 2002 |
| **Benefit-curve hierarchy with reconciliation; joint existing+new flow with queue-safe capacity and E2SFCA diagnostics** | **New combination (this project)** | requires validation, NB14/15/21 |
After `researchpaper.md` arrives: fill the "EV-specific precedent" column and revisit D-004, D-007.

## 14. Invariants (tested; see `TESTING.md`)
I1 $\sum_sB_s\le B$. I2 $\sum_{c\in s}B_c\le B_s$. I3 spend$_c\le B_c$. I4 ledger roll-up equality (site→city→state→national). I5 $\sum_hd_{hg}=D_{c,g}$. I6 $\sum_{c\in s}R_{v,c,t}=R_{v,s,t}$. I7 $\Sigma$ is monotone non-decreasing in $B$ for MILP. I8 $0\le\text{cov},\ a\le1$. I9 flows respect C1–C3. I10 identical seed ⇒ identical output.
