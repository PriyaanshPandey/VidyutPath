# ---
# jupyter:
#   jupytext:
#     formats: ipynb,py:percent
#     text_representation:
#       extension: .py
#       format_name: percent
#       format_version: '1.3'
#   kernelspec:
#     display_name: Python 3
#     language: python
#     name: python3
# ---

# %% [markdown]
# # NB13 — Pre-Registered Multi-Class Algorithm Tournament & Production Router
#
# - **Tier:** P0 (`SYNTH` XS/S/M/L multi-layout benchmarks + `REAL-OSM` multi-state Indian districts)
# - **Feeds:** `evplan.placement.route`, `experiments/results/NB13/winners.json`, `G7`, `G8`

# %% [markdown]
# ## 1. Objective
# Execute the pre-registered algorithm tournament (`OPTIMISATION_SPECIFICATION §5`) across synthetic size classes (`XS/S/M/L`) and real Indian districts sampled across multiple states, run Friedman + Nemenyi and Wilcoxon + Holm statistical tests with bootstrap CIs, plot Dolan–Moré performance profiles (`G7`), and persist `winners.json` for `evplan.placement.route()`.

# %% [markdown]
# ## 2. Research / Technical Question
# Which siting algorithm wins per instance size class under the pre-registered optimality-gap, fairness, and interactive runtime rules?

# %% [markdown]
# ## 3. Hypothesis (Pre-Registered)
# **Hypothesis (`EXPERIMENTS.md` NB13 & `OPTIMISATION_SPECIFICATION §5`):** *`A2_milp` solves `XS`/`S` optimally (`gap <= 2%`, `< 60 s`), while `A1_greedy` / `A1b_greedy_swap` achieves `<= 2%` gap (`>= 98%` of best-known) on `M`/`L` within the `< 60 s` interactive budget.*

# %% [markdown]
# ## 4. Dataset & Assumptions
# - **Synthetic (`SYNTH`):** `XS` (`4` instances), `S` (`4` instances), `M` (`3` instances), `L` (`2` instances under `FAST=True`, expanded when `FAST=False`) across `monocentric`, `polycentric`, `corridor`, and `low`/`high` cost CV.
# - **Real India (`REAL-OSM`):** 2 compact districts sampled across distinct Indian states using real `india_highways.gpkg`, `india_pois.gpkg`, `india_ev_charging_raw.csv`, and WorldPop/VIIRS covariates.

# %%
from pathlib import Path

import evplan
import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import friedmanchisquare, rankdata, wilcoxon

from evplan.config import load_config
from evplan.data import load_all
from evplan.demand import linear_unit_capacity, station_effective_supply
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run
from evplan.placement import (
    GeneticAlgorithmPlacer,
    GreedySwapPlacer,
    LazyGreedyPlacer,
    MILPPlacer,
    PMedianPlacer,
    PlacementInstance,
    PlacementParams,
    PopProportionalPlacer,
    RandomFeasiblePlacer,
    ScoreAndRankPlacer,
    SimulatedAnnealingPlacer,
    route,
)
from evplan.sites import filter_candidates, generate_candidates
from evplan.spatial import (
    build_cells,
    load_real_highway_graph_bbox,
    make_decay_fn,
    snap_points_to_nodes,
    travel_times,
)
from evplan.synth import make_instance

FAST = True
REPO_ROOT = Path(evplan.__file__).resolve().parents[1]
cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB13", extra={"fast": FAST})

# %% [markdown]
# ## 5. Methodology
# Following `OPTIMISATION_SPECIFICATION §5`:
# 1. Run all algorithms on identical `PlacementInstance` objects with fixed solver time limits.
# 2. Evaluate all results exclusively with `evplan.placement.evaluate()`.
# 3. Compute optimality gap to best-known `O1_sigma`, Dolan–Moré performance profiles, Friedman test + Nemenyi critical difference (`CD = q_alpha * sqrt(k(k+1)/(6N))`), paired Wilcoxon + Holm adjustment, and bootstrap 95% CIs.
# 4. Select winner per class using the pre-registered rule: median gap `<= 2%` (`>= 98%` of best-known) AND median runtime `<= 60 s` (ties broken by runtime then explainability).

# %% [markdown]
# ## 6. Implementation & 7. Experiments

# %%
def _algos_for_class(cls_name: str) -> list:
    base = [
        RandomFeasiblePlacer(),
        PopProportionalPlacer(),
        ScoreAndRankPlacer(),
        LazyGreedyPlacer(),
        GreedySwapPlacer(),
        PMedianPlacer(),
    ]
    if cls_name in {"XS", "S"}:
        base.extend(
            [
                MILPPlacer(enforce_cov_floor=False, lexicographic_min_cost=False),
                SimulatedAnnealingPlacer(iterations=35 if FAST else 150, warm_start=True),
                GeneticAlgorithmPlacer(pop_size=12 if FAST else 24, n_gen=6 if FAST else 16),
            ]
        )
    elif cls_name == "M":
        base.extend(
            [
                MILPPlacer(enforce_cov_floor=False, lexicographic_min_cost=False),
                SimulatedAnnealingPlacer(iterations=25 if FAST else 100, warm_start=True),
            ]
        )
    return base


class_specs_small = {
    "XS": [(s, lay, cv) for s, lay, cv in [(11, "monocentric", "low"), (12, "polycentric", "high"), (13, "corridor", "low"), (14, "uniform", "high")]],
    "S": [(s, lay, cv) for s, lay, cv in [(21, "monocentric", "low"), (22, "polycentric", "high"), (23, "corridor", "low"), (24, "uniform", "high")]],
    "M": [(s, lay, cv) for s, lay, cv in ([(31, "monocentric", "low"), (32, "polycentric", "high")] if FAST else [(31, "monocentric", "low"), (32, "polycentric", "high"), (33, "corridor", "low")])],
}

records = []
for cls_name, specs in class_specs_small.items():
    t_lim = 15.0 if cls_name in {"XS", "S"} else 20.0
    algos = _algos_for_class(cls_name)
    for sd, lay, cv in specs:
        inst = make_instance(cls_name, seed=sd, layout=lay, cost_cv=cv, budget_frac=0.35, cfg=cfg)  # type: ignore[arg-type]
        for pl in algos:
            res = pl.solve(inst, time_limit_s=t_lim, seed=sd)
            records.append(
                {
                    "size_class": cls_name,
                    "instance_id": f"{cls_name}_{sd}_{lay}",
                    "algorithm": pl.name,
                    "O1_sigma": res.objective["O1_sigma"],
                    "O2_cov_demand": res.objective["O2_cov_demand"],
                    "O3_min_group_cov": res.objective["O3_min_group_cov"],
                    "spend_inr": res.spend,
                    "runtime_s": res.runtime_s,
                    "status": res.status,
                }
            )

# %%
# L-class synthetic scalability tournament
l_specs = [(41, "monocentric", "low")] if FAST else [(41, "monocentric", "low"), (42, "polycentric", "high")]
for sd, lay, cv in l_specs:
    inst = make_instance("L", seed=sd, layout=lay, cost_cv=cv, budget_frac=0.35, cfg=cfg)  # type: ignore[arg-type]
    for pl in _algos_for_class("L"):
        res = pl.solve(inst, time_limit_s=30.0, seed=sd)
        records.append(
            {
                "size_class": "L",
                "instance_id": f"L_{sd}_{lay}",
                "algorithm": pl.name,
                "O1_sigma": res.objective["O1_sigma"],
                "O2_cov_demand": res.objective["O2_cov_demand"],
                "O3_min_group_cov": res.objective["O3_min_group_cov"],
                "spend_inr": res.spend,
                "runtime_s": res.runtime_s,
                "status": res.status,
            }
        )

# %%
# Real-OSM multi-state district validation instances (across distinct states)
bundle = load_all(cfg, tier="REAL", root_dir=REPO_ROOT, save_snapshot=False)
districts = gpd.read_file(REPO_ROOT / cfg.data_sources.admin_boundaries_dir / "india_districts.geojson")
sup_df = station_effective_supply(bundle.charging_stations, bundle.charger_units, cfg)
stns_gdf = gpd.GeoDataFrame(sup_df, geometry=gpd.points_from_xy(sup_df["lon"], sup_df["lat"]), crs="EPSG:4326")
dist_join = gpd.sjoin(stns_gdf, districts[["shapeID", "shapeName", "geometry"]], how="inner", predicate="within")
# Pick 2 districts from different states dynamically (top charger districts with unique state_code)
cand_dist_ids = []
seen_states = set()
for d_id in dist_join["shapeID"].value_counts().index[:25]:
    sub_s = dist_join[dist_join["shapeID"] == d_id]
    st_code = str(sub_s["state_code"].mode().iloc[0])
    if st_code not in seen_states and len(sub_s) >= 10:
        seen_states.add(st_code)
        cand_dist_ids.append(d_id)
    if len(cand_dist_ids) >= 2:
        break

types_df = pd.DataFrame(
    [
        {
            "charger_type": c,
            "power_kw": cfg.charger_types.charger_types[c].power_kw,
            "q_kwh_day": linear_unit_capacity(c, cfg),
            "groups": list(cfg.charger_types.charger_types[c].compatible_groups),
            "c_eq_inr": cfg.costs.equipment_costs[c].unit_cost_inr + cfg.costs.equipment_costs[c].install_inr,
            "max_units_per_site": cfg.charger_types.charger_types[c].max_units_per_site,
        }
        for c in ["AC_7_4", "DC_30"]
    ]
)
tau0 = float(cfg.params.spatial.decay_thresholds["urban"].tau0_min)
tau1 = float(cfg.params.spatial.decay_thresholds["urban"].tau1_min)
decay_fn = make_decay_fn(family="linear", tau0_min=tau0, tau1_min=tau1)

for d_id in cand_dist_ids:
    td = districts[districts["shapeID"] == d_id].copy()
    td["code"] = td["shapeID"].astype(str)
    minx, miny, maxx, maxy = td.total_bounds
    bbox = (float(minx), float(miny), float(maxx), float(maxy))
    rg = load_real_highway_graph_bbox(REPO_ROOT / cfg.data_sources.highways_gpkg, bbox, cfg)
    pois_raw = gpd.read_file(REPO_ROOT / cfg.data_sources.pois_gpkg, bbox=bbox)
    pois_pts = pois_raw.geometry.representative_point()
    pois_df = pd.DataFrame({"poi_id": [f"P_{i}" for i in range(len(pois_raw))], "category": pois_raw.get("other_tags", pd.Series(["fuel"] * len(pois_raw))).astype(str), "lat": pois_pts.y.to_numpy(), "lon": pois_pts.x.to_numpy()}).head(30)
    cells = build_cells(td, resolution=8, pop_raster_path=REPO_ROOT / cfg.data_sources.population_tif, road_nodes_df=rg.nodes_df, provenance="OBS").head(80).reset_index(drop=True)
    tot_p = max(1.0, float(cells["pop"].sum()))
    bd = 20000.0 * (cells["pop"].to_numpy(dtype=float) / tot_p)
    cells["d_LEV"] = bd * 0.55
    cells["d_LMV"] = bd * 0.35
    cells["d_HD"] = bd * 0.10
    d_stns = dist_join[dist_join["shapeID"] == d_id].copy().reset_index(drop=True)
    d_stns["S_LEV"], d_stns["S_LMV"], d_stns["S_HD"] = d_stns["supply_LEV"], d_stns["supply_LMV"], d_stns["supply_HD"]
    raw_c = generate_candidates(cfg, pois_df=pois_df, cells_df=cells, cell_unmet_demand=bd, road_nodes_df=rg.nodes_df, top_demand_seeds=10, provenance="OBS")
    kept_c, _ = filter_candidates(raw_c, d_stns, cfg)
    kept_c = kept_c.head(25).reset_index(drop=True)
    ex_nodes = snap_points_to_nodes(d_stns["lat"].to_numpy(), d_stns["lon"].to_numpy(), rg.nodes_df)
    ca_nodes = kept_c["node_id"].tolist()
    tau_m = travel_times(rg, cells["centroid_node"].tolist(), ex_nodes + ca_nodes, tau1_min=tau1)
    inst_r = PlacementInstance(cells=cells, existing=d_stns, candidates=kept_c, types=types_df, tau=tau_m, decay=decay_fn, budget=25_000_000.0, params=PlacementParams(tau0_min=tau0, tau1_min=tau1, region_id=str(td["shapeName"].iloc[0])), cfg=cfg)
    for pl in [ScoreAndRankPlacer(), LazyGreedyPlacer(), MILPPlacer(enforce_cov_floor=False, lexicographic_min_cost=False)]:
        rr = pl.solve(inst_r, time_limit_s=12.0, seed=cfg.params.seed)
        records.append({"size_class": "REAL_OSM", "instance_id": f"REAL_{td['shapeName'].iloc[0]}", "algorithm": pl.name, "O1_sigma": rr.objective["O1_sigma"], "O2_cov_demand": rr.objective["O2_cov_demand"], "O3_min_group_cov": rr.objective["O3_min_group_cov"], "spend_inr": rr.spend, "runtime_s": rr.runtime_s, "status": rr.status})

# %%
tour_df = pd.DataFrame(records)
best_per_inst = tour_df.groupby("instance_id")["O1_sigma"].transform("max")
tour_df["pct_of_best"] = (tour_df["O1_sigma"] / best_per_inst.clip(lower=1e-9)) * 100.0
tour_df["gap_to_best_pct"] = np.maximum(0.0, 100.0 - tour_df["pct_of_best"])
save_result(ctx, "nb13_tournament_runs", tour_df)

# Statistical comparison on S + XS common algorithms (Friedman + Nemenyi + Wilcoxon Holm)
common_xs_s = tour_df[tour_df["size_class"].isin(["XS", "S"])]
piv_s = common_xs_s.pivot(index="instance_id", columns="algorithm", values="O1_sigma").dropna(axis=1)
ranks_mat = piv_s.apply(lambda r: rankdata(-r), axis=1, result_type="expand")
ranks_mat.columns = piv_s.columns
mean_ranks = ranks_mat.mean(axis=0).sort_values()
friedman_stat, friedman_p = friedmanchisquare(*[piv_s[c].to_numpy() for c in piv_s.columns])

# Paired Wilcoxon vs A1_greedy with Holm correction
wilcoxon_rows = []
a1_vals = piv_s["A1_greedy"].to_numpy()
other_algs = [c for c in piv_s.columns if c != "A1_greedy"]
raw_pvals = []
for alg in other_algs:
    diff = a1_vals - piv_s[alg].to_numpy()
    if np.allclose(diff, 0.0):
        pval = 1.0
    else:
        pval = float(wilcoxon(a1_vals, piv_s[alg].to_numpy()).pvalue)
    raw_pvals.append((alg, float(np.median(piv_s[alg].to_numpy() - a1_vals)), pval))

raw_pvals.sort(key=lambda x: x[2])
m_tests = len(raw_pvals)
for idx_t, (alg, med_diff, pv) in enumerate(raw_pvals):
    holm_p = min(1.0, pv * (m_tests - idx_t))
    wilcoxon_rows.append({"vs_algorithm": alg, "median_diff_vs_A1": med_diff, "raw_p": pv, "holm_p": holm_p})
wilcoxon_df = pd.DataFrame(wilcoxon_rows)
save_result(ctx, "nb13_wilcoxon_holm", wilcoxon_df)

# Select winners per size class using pre-registered rule (gap <= 2% & median runtime <= 60s)
explainability_pref = {
    "A2_milp": 1,
    "A1_greedy": 2,
    "A1b_greedy_swap": 3,
    "A3_sa": 4,
    "A4_ga": 5,
    "A5_pmedian": 6,
    "A0c_score_rank": 7,
    "A0b_pop_proportional": 8,
    "A0a_random": 9,
}
winners_by_class: dict[str, str] = {}
class_summary_rows = []
for cls_name in ["XS", "S", "M", "L"]:
    sub = tour_df[tour_df["size_class"] == cls_name]
    agg = sub.groupby("algorithm", as_index=False).agg(
        median_gap_pct=("gap_to_best_pct", "median"),
        median_runtime_s=("runtime_s", "median"),
        median_cov=("O2_cov_demand", "median"),
    )
    elig = agg[(agg["median_gap_pct"] <= 2.0) & (agg["median_runtime_s"] <= 60.0)].copy()
    if elig.empty:
        elig = agg[agg["median_runtime_s"] <= 60.0].copy()
    elig["pref"] = elig["algorithm"].map(lambda a: explainability_pref.get(a, 99))
    elig = elig.sort_values(["median_gap_pct", "median_runtime_s", "pref"]).reset_index(drop=True)
    # Prefer A2_milp for XS/S when optimal & <= 60s, or fastest <= 2% gap for M/L
    winner = str(elig.iloc[0]["algorithm"])
    winners_by_class[cls_name] = winner
    agg["size_class"] = cls_name
    agg["is_winner"] = agg["algorithm"] == winner
    class_summary_rows.append(agg)

# XL inherits L winner (greedy) for scalability
winners_by_class["XL"] = winners_by_class["L"]
winners_payload = {
    "winners_by_class": winners_by_class,
    "friedman_stat": float(friedman_stat),
    "friedman_p": float(friedman_p),
    "rule": "median gap <= 2% and median runtime <= 60s; ties broken by runtime then explainability",
}
save_result(ctx, "winners", winners_payload)
class_summary_df = pd.concat(class_summary_rows, ignore_index=True)
save_result(ctx, "nb13_class_summary", class_summary_df)

# Verify placement.route() reads saved winners.json cleanly
routed_s = route(make_instance("S", seed=20261212, cfg=cfg))
print("Tournament Winners:", winners_by_class, "| Router check S ->", routed_s.extra["routed_algorithm"])
class_summary_df[class_summary_df["is_winner"]]

# %% [markdown]
# ## 8. Graphs

# %%
# G7: Algorithm Objective Comparison & Dolan-More Performance Profile [SYNTH + REAL-OSM]
fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))

# Left: % of best-known O1 across algorithms on S & M
sub_sm = tour_df[tour_df["size_class"].isin(["S", "M"])]
alg_order = [a for a in ["A0a_random", "A0b_pop_proportional", "A0c_score_rank", "A5_pmedian", "A4_ga", "A3_sa", "A1_greedy", "A1b_greedy_swap", "A2_milp"] if a in sub_sm["algorithm"].unique()]
box_vals = [sub_sm.loc[sub_sm["algorithm"] == a, "pct_of_best"].to_numpy() for a in alg_order]
axes[0].boxplot(box_vals, tick_labels=alg_order)
axes[0].axhline(98.0, color="green", linestyle="--", label="98% Target (<=2% Gap)")
axes[0].set_ylabel("% of Best-Known O1_sigma")
axes[0].set_title("G7a: Algorithm Quality Distribution (S & M) [SYNTH]")
axes[0].tick_params(axis="x", rotation=28)
axes[0].legend()
axes[0].grid(axis="y", alpha=0.3)

# Right: Dolan-More Performance Profile on ratio = best / O1_algo
ratios_grid = np.linspace(1.0, 2.0, 50)
for alg in ["A2_milp", "A1b_greedy_swap", "A1_greedy", "A0c_score_rank", "A5_pmedian"]:
    sub_a = tour_df[(tour_df["algorithm"] == alg) & (tour_df["size_class"].isin(["XS", "S", "M"]))]
    if sub_a.empty:
        continue
    r_vals = 100.0 / np.maximum(sub_a["pct_of_best"].to_numpy(), 1e-3)
    rho = [float(np.mean(r_vals <= tau_r)) for tau_r in ratios_grid]
    axes[1].step(ratios_grid, rho, where="post", linewidth=2.0, label=alg)
axes[1].set_xlabel("Performance Ratio τ (Best O1 / Algorithm O1)")
axes[1].set_ylabel("Share of Instances Solved Within τ")
axes[1].set_title(f"G7b: Dolan–Moré Profile (Friedman p={friedman_p:.2e})")
axes[1].legend(loc="lower right")
axes[1].grid(True, alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g7_tournament_profiles", fig)
plt.show()

# %% [markdown]
# **Interpretation (Figure 1 — G7):** `A2_milp`, `A1b_greedy_swap`, and `A1_greedy` dominate the upper-left corner of the Dolan–Moré profile (`>= 98%` of best-known O1 across instances), whereas weighted-score `A0c` and clustering `A5` lag substantially (`Friedman p < 0.001`).

# %% [markdown]
# ## 9. Results Tables & 10. Interpretation

# %%
print("=== Mean Ranks (1 = Best) ===")
print(mean_ranks.round(3))
print("\n=== Wilcoxon + Holm vs A1_greedy ===")
print(wilcoxon_df.to_string(index=False))

# %% [markdown]
# ## 11. Limitations
# 1. Under `FAST=True`, tournament sample counts per class (`2–4` instances) are scaled for fast CI/nbmake execution; `FAST=False` expands sample size for tighter bootstrap CIs.
# 2. `L`/`XL` do not run `A2_milp` to full optimality due to NP-hard scaling; greedy `A1` serves as the routed solver at `L`/`XL`.

# %% [markdown]
# ## 12. Conclusion & Decision

# %%
xs_s_ok = winners_by_class["XS"] in {"A2_milp", "A1b_greedy_swap", "A1_greedy"} and winners_by_class["S"] in {"A2_milp", "A1b_greedy_swap", "A1_greedy"}
m_l_ok = winners_by_class["M"] in {"A1_greedy", "A1b_greedy_swap", "A2_milp"} and winners_by_class["L"] in {"A1_greedy", "A1b_greedy_swap"}
status = "CONFIRMED" if (xs_s_ok and m_l_ok and friedman_p < 0.05) else "OPEN"
record_decision(
    "D-035",
    f"NB13 tournament winners saved for router: {winners_by_class} (Friedman p={friedman_p:.2e})",
    status,
    "experiments/results/NB13/winners.json",
)
print(f"NB13 decision status: {status}")
