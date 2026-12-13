# TESTING.md — Test strategy and matrix

Framework: `pytest`, `hypothesis` (property tests), `pytest-cov`, `pytest-benchmark`, `nbmake` (notebooks execute), `schemathesis` or `httpx` (API). CI gates: lint (`ruff`), types (`mypy` on `evplan/`), tests, notebook smoke run on XS/S fixtures. Fixtures: `evplan.synth` (seeded; tiers in `CONTEXT §7`).

| ID | Layer | Test | Oracle |
|---|---|---|---|
| U-01 | Unit/data | Schema validation rejects missing columns, bad dtypes, out-of-range lat/lon, wrong CRS | pydantic/pandera |
| U-02 | Unit/data | Charger dedup merges same-site duplicates, keeps distinct sites | labelled fixture |
| U-03 | Unit/demand | $D$ matches hand-computed plandraft table (40,940 kWh/day inputs) | arithmetic |
| U-04 | Unit/demand | $Q_k$ for 30 kW, ρ*=.6, φ=.1 ≈ 171; Erlang-C vs known tables | closed form |
| U-05 | Unit/demand | Erlang-C monotone: ρ*(n) non-decreasing in n; C∈[0,1] | property |
| U-06 | Unit/gap | $g^{cap}$∈[0,1]; zero when supply ≥ demand | property |
| U-07 | Unit/spatial | $a(\tau)$ piecewise values (2 min→1, 6 min→0.571, 9 min→0.143, no path→0) | plandraft example |
| U-08 | Unit/spatial | Travel time uses directed network; river-split case gives no credit despite 1 km straight-line | planted graph |
| U-09 | Unit/spatial | H3 assignment: every cell demand sums to region demand (I5) | property |
| U-10 | Unit/criteria | Weights sum to 1, ≥0; Entropy/CRITIC/AHP match textbook examples; AHP CR computed | known values |
| U-11 | Unit/cost | Cost ledger components sum to total; grid tier cost step function monotone | property |
| W-01 | Weights | ROC formula matches closed form for n=7; ranges contain ROC weights | closed form |
| W-02 | Weights | Payoff table diagonal = 1, entries in [0,1]; reproducible per seed | property |
| W-03 | Weights | Projection onto simplex∩box returns feasible weights (sum 1, within [l,u]) | property |
| W-04 | Weights | H4 acceptance suite A1–A5, B3, B4 run on XS synthetic with planted hidden weights; scrambled control → near-equal weights | planted |
| W-05 | Weights | λ chosen only from tuning split (no access to held-out states) | leakage check |
| M-01 | Math | E2SFCA on 2-facility toy equals hand calculation | closed form |
| M-02 | Math | Flow LP ($\Sigma_0$) on toy equals analytic max | closed form |
| M-03 | Math | Greedy envelope is concave; slopes decreasing | property |
| M-04 | Math | Slope-merge equals LP optimum for concave curves (random instances) | LP oracle |
| O-01 | Optim | XS: MILP objective equals brute-force enumeration | enumeration |
| O-02 | Optim | MILP objective monotone non-decreasing in budget (I7) | property |
| O-03 | Optim | Flows satisfy C1–C3 within 1e-6; capacity never exceeded | checker |
| O-04 | Optim | Greedy ≤ MILP objective; gap reported; never exceeds budget | oracle |
| O-05 | Optim | Seed determinism (I10) for SA/GA | identical hash |
| O-06 | Optim | Infeasible coverage floor → slack reported, not crash | edge |
| O-07 | Optim | Planted-solution recovery on Easy synthetic (hit rate ≥ threshold) | planted |
| B-01 | Budget | I1–I4 on random national instances (hypothesis, 200 examples) | invariants |
| B-02 | Budget | Reconciliation: total spend ≤ B; rounds ≤ 3; leftover < min increment | property |
| B-03 | Budget | Forecast shares sum to state total (I6) | property |
| B-04 | Budget | Ledger roll-up equality site→city→state→national | exact (Decimal) |
| S-01 | Spatial | All geometries valid, inside parent boundary; candidates not on water/outside city | geopandas checks |
| S-02 | Spatial | Candidate spacing to existing ≥ configured | checker |
| S-03 | Spatial | Recommended sites snap to road network within tolerance | checker |
| E-01 | Edge | Zero budget; budget < cheapest increment; single-state/city; empty candidates | edge |
| E-02 | Edge | Missing grid data → flagged unknown, not "far" | edge |
| E-03 | Edge | Region with zero EVs; region with demand but no road graph | edge |
| E-04 | Edge | Extreme cost heterogeneity (CV ≫1) | edge |
| F-01 | Fairness | Gini/Atkinson of equal vector = 0; of concentrated vector ≈ known | closed form |
| F-02 | Fairness | Higher α never lowers min-state service level (weakly) | property |
| P-01 | Perf | City M instance greedy < 60 s; L < 5 min; national allocation < 10 s (benchmarks recorded, regression threshold +25 %) | benchmark |
| R-01 | Regression | Golden outputs on `fixtures/golden_small/` (sites, costs, allocations) stable under seed | snapshot |
| R-02 | Regression | Notebooks execute end-to-end (nbmake) on S fixtures | smoke |
| A-01 | API | OpenAPI contract valid; schemas round-trip; error codes (422/404/409) | contract |
| A-02 | API | `/plan` run reproducible: same request → same `run_id` content hash | determinism |
| X-01 | E2E | ₹ budget → states → cities → sites on synthetic India (5 states, 12 cities); all invariants; explanation payload complete; no hardcoded values (grep gate for forbidden literals list) | e2e |
| X-02 | E2E | Scenario change (budget ×2, forecast high, cost ×1.3) produces monotone/sensible changes | e2e |

**Acceptance for P0 release:** U-*, M-*, O-01..04, B-*, S-*, E-*, X-01 green; coverage ≥ 85 % on `evplan/`; no `TODO` in invariants.
**Anti-hardcoding gate:** a test scans `evplan/` for numeric literals matching disallowed patterns (state names, weight-like vectors, ₹ constants) outside `config/` and `tests/`.
