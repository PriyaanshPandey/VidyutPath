# ASSUMPTIONS.md — register (every item has status; all numeric values live in `config/`)

Status: `PLACEHOLDER` (unsourced; replace), `SOURCED` (cite), `TESTED` (sensitivity run), `SYNTH-ONLY`.

| ID | Assumption | Where used | Status | Test |
|---|---|---|---|---|
| A-01 | Vehicle daily km, kWh/km (2W 30/0.035, 3W 80/0.08, 4W 40/0.13, bus 180/0.9 from plandraft illustration) | §3.1 | PLACEHOLDER | NB02, NB20 Sobol |
| A-02 | Public-charging share via home-access $H$ and $\phi_v$ (plandraft ranges 10–20 % 2W etc.) | §3.1 | PLACEHOLDER | NB20 |
| A-03 | Peak-hour energy share $\varphi_{pk}$≈0.10, wait-probability target $\epsilon_w$, $n_{ref}=2$ | §3.2 | PLACEHOLDER | NB16 |
| A-04 | Decay thresholds urban 3/10 min, village 10/25 min | §4.1 | PLACEHOLDER (draft: "check vs guidelines") | NB09 |
| A-05 | Road speeds by class and congestion multiplier | §5 | PLACEHOLDER | NB09 |
| A-06 | Forecast error growth $\sigma_f$ | §3.3 | PLACEHOLDER unless backtested | NB03, NB20 |
| A-07 | Design-year blend $\lambda_f$ | §7.1 | PLACEHOLDER (policy) | NB18 |
| A-08 | Charger/site/grid cost catalogue | §11 | PLACEHOLDER/SYNTH | NB16, NB20 |
| A-09 | Existing charger uptime prior | §3.2 | PLACEHOLDER unless observed | NB20 |
| A-10 | Missing grid data ⇒ unknown, not far | §5 | DESIGN RULE | E-02 |
| A-11 | Cell demand shares from covariates are estimates (no sub-city EV truth) | §3.4 | MODEL | NB05 |
| A-12 | Linear $Q_k$ (conservative pooling) in MILP | §3.2 | TESTED NB16 | NB16 |
| A-13 | No operational utilisation data; effective capacity is a design capacity | §3 | LIMITATION | future data |
| A-14 | Single design-year planning (no phasing) | §7.1 | SCOPE (P2) | — |
| A-15 | Opex excluded | §11 | SCOPE (P2) | — |
| A-16 | Charging behaviour: compatible-type routing only; no price/choice elasticity | §7 | LIMITATION | — |
| A-17 | Registrations by RTO/district map to planning regions without leakage across region boundaries (commuter spillover ignored) | §3.3 | LIMITATION | NB05 sensitivity |
| A-18 | Research criterion ranking and range half-width δ_j for H4 (draft example weights 28/20/12/12/10/10/8 % are illustrative only) | §10.1 | PLACEHOLDER | NB06, NB07 |
