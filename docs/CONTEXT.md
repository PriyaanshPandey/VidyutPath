# CONTEXT.md — Shared project context (single source of common definitions)

> Every other document refers here for common terms. Do not redefine them elsewhere.
> Mathematical notation lives in `METHODOLOGY.md §1`. Module names live in `IMPLEMENTATION_GUIDELINES.md §2`. Notebook IDs live in `EXPERIMENTS.md §2`.

## 1. Source hierarchy and status

| Priority | Source | Status | Role |
|---|---|---|---|
| 1 | `ev_infra_green_mobility_ai_challenge_problem_statement.md` | Provided | Primary truth. Challenge 1 "EV Infra Map India" is our track. |
| 2 | `plandraft.md` | Provided | Our original pitch. Audited in `DECISION_LOG.md` (D-000…D-013); nothing in it is assumed correct. |
| 3 | `initialproposal.md` | Provided | The master prompt (task specification for this blueprint). |
| 4 | `researchpaper.md` | **NOT PROVIDED** | Literature corpus. Until supplied, the literature register in `METHODOLOGY.md §13` is labelled *unverified* and no research findings are claimed. |

## 2. Problem interpretation

India's public charging data is fragmented (CPO apps, BEE EV-Yatra, open databases), VAHAN gives vehicle registrations, and officers cannot easily see where deployment lags EV adoption. The track requires: (a) integrated national charger map, (b) VAHAN-linked adoption-vs-availability assessment, (c) underserved-area identification, (d) future requirement estimation, (e) decision support for MHI/ICAT/states/ULBs.

Our extension (master prompt): a **budget-driven recommendation engine** — an officer enters ₹ budget; the system returns state allocation → city allocation → site-level placements, each with charger type/quantity, cost, coverage gain and explanation.

**Interpretation rule:** the problem statement wins conflicts. Hence the national GIS map, data integration, and gap identification are **P0 deliverables**, not side-effects of the optimiser.

## 3. Stakeholders

| Stakeholder | Needs |
|---|---|
| MHI / ICAT officers | National view, defensible budget split, explanation for each number |
| State nodal agencies / DISCOMs | State and city priorities, grid-cost visibility |
| ULBs / city planners | Concrete site list with coordinates, cost, feasibility |
| Evaluators / jury | Transparent methodology, validation, scalability, live demo |
| Dev team | Unambiguous spec; no invented methodology |

## 4. Scope

**In scope:** national→state→city→site pipeline; heterogeneous costs; demand from EV forecasts; capacity + spatial accessibility gaps; fairness; uncertainty; experiments and tournaments; API + dashboard.
**P2 / extension:** highway corridors (range-based coverage), village-level planning, multi-period phasing, operating expenditure/NPV.
**Out of scope:** real-time charger availability, pricing/tariff design, LCA (Challenge 2), DISCOM load-flow studies.

## 5. Deliverables traceability (problem statement → project)

| Problem-statement deliverable | Our artefact | Tier |
|---|---|---|
| Functional prototype / web platform | `evplan.api` + `web/` | P0 |
| Interactive national GIS map | `web/` MapLibre layers (chargers, accessibility, gaps, recommendations) | P0 |
| Analytical methodology document | `METHODOLOGY.md` (+ notebooks as evidence) | P0 |
| Requirement estimation & recommendation module | `evplan.demand/gap/alloc_*/placement` | P0 |
| Decision-support dashboard | `web/` dashboard + explanation panel | P0 |
| Demo video for ≥1 geography | One state + 2–3 cities end-to-end | P0 |
| Scalability roadmap | `ROADMAP.md` section in README + `ARCHITECTURE.md §8` | P1 |

## 6. Calendar constraint (important)

Round-2 Grand Finale is **16–18 Dec 2026**; today is 12 Dec 2026. The full 21-notebook programme is the research target; `PLAN.md §2` defines a **finale-critical path** (P0/P1/P2). Notebooks are scaffolded in full; depth is tiered.

## 7. Data provenance labels (mandatory on every table, plot and API field)

`OBS` observed · `FCST` externally forecast · `ASSUM` configured assumption (with source or "placeholder") · `MODEL` model-generated estimate · `SYNTH` synthetic fixture.
No `SYNTH` number may be presented as a real-world finding.

## 8. Canonical terminology

| Term | Definition |
|---|---|
| **Vehicle category** v | `2W, 3W, 4W, BUS, LCV` (extensible). Charger-compatibility groups g: `LEV`={2W,3W}, `LMV`={4W,LCV}, `HD`={BUS}. |
| **Planning region** | A city/urban agglomeration or district; unit c of level 3. Defined in `admin_boundaries`. |
| **Cell** h | H3 resolution-8 hexagon (edge ≈ 0.46 km) — the demand unit inside a region. |
| **Charger type** k | Row of `charger_types` (power kW, connector class, group compatibility). |
| **Unit / plug** | One charging point of type k. A **site** hosts n_ik units. |
| **Public energy demand** D | kWh/day delivered at public chargers (design day), after public-share and charging-efficiency. |
| **Effective capacity** Q | kWh/day a unit can deliver at queue-safe utilisation (`METHODOLOGY §3.3`). |
| **Requirement** | Unconstrained capacity/coverage needed to close the gap (no budget). |
| **Recommendation** | Budget-constrained deployment. Requirement ≠ recommendation. |
| **Unmet demand** u_h | Residual cell demand after existing stations serve what they can (`§4.3`). |
| **Accessibility** Acc_h | Capacity-aware E2SFCA index (`§4.2`). |
| **Coverage** | Demand-weighted distance-decay credit using road travel time (`§4.1`). Never straight-line. |
| **Benefit curve** F | Concave spend→benefit curve passed up the hierarchy (`§6`). |
| **Budget unit** | ₹ Crore (1 Cr = 10⁷ ₹); internal arithmetic in ₹ lakh to avoid float drift. |

## 9. Design principles

1. Direct optimisation of stated objectives; weighted scores only for display, screening and baselines.
2. One budget, one ledger: every ₹ is traceable from national total to site line item.
3. No hardcoded priorities, counts, weights, winners — all from data, models or `config/`.
4. Every method choice is backed by a notebook, with pass criteria fixed *before* running.
5. Ranges, not points, wherever inputs are uncertain.
6. Notebooks explore; `evplan/` is production; the app never imports a notebook.
7. Honest labelling: established / adapted / new (`METHODOLOGY §13`).
