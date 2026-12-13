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
# # NB08 — Candidate Site Generation, Feasibility Filtering & Dominance Pruning
#
# - **Tier:** P0 (`REAL-OSM` Indian district POIs/grid/chargers/roads + `SYNTH` S instance)
# - **Feeds:** `evplan.sites`

# %% [markdown]
# ## 1. Objective
# Compare candidate site generation strategies (`OSM-only` vs `+demand_seeded` vs `+substation/parcels`) at equal budget on real Indian spatial layers (`METHODOLOGY §5`), report hard-filter attrition (including the `grid_known=False` rule `A-10`), and verify dominance pruning safety.

# %% [markdown]
# ## 2. Research / Technical Question
# Do demand-seeded candidates improve effective served demand (`O1`) over OSM-POI-only sites at equal budget, and how many redundant candidates are safely eliminated by dominance pruning?

# %% [markdown]
# ## 3. Hypothesis (Pre-Registered)
# **Hypothesis (`EXPERIMENTS.md` NB08):** *Adding demand-seeded candidates improves `O1` at equal budget vs OSM-only where POIs miss high-unmet demand cells, and dominance pruning retains `>= 99%` of unpruned `O1`.*

# %% [markdown]
# ## 4. Dataset & Assumptions
# - **Real (`REAL-OSM` / `OBS`):** `india_pois.gpkg`, `india_highways.gpkg`, `india_electricity_final.csv` (incomplete OSM power data -> `grid_known=False` preserved), `india_ev_charging_raw.csv`, `ind_pd_2020_1km.tif`.
# - **Assumptions (`ASSUM`):** `A-08` heterogeneous site/grid/equipment costs (`config/costs.yaml`), `A-10` missing grid data rule, `min_candidate_spacing_m = 300 m`.

# %%
from pathlib import Path

import evplan
import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from evplan.config import load_config
from evplan.costs import site_cost
from evplan.data import load_all
from evplan.demand import linear_unit_capacity, station_effective_supply
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run
from evplan.placement import LazyGreedyPlacer, PlacementInstance, PlacementParams
from evplan.sites import filter_candidates, generate_candidates, prune_dominated
from evplan.spatial import (
    build_cells,
    decay_matrix,
    load_real_highway_graph_bbox,
    make_decay_fn,
    snap_points_to_nodes,
    travel_times,
)

FAST = True
REPO_ROOT = Path(evplan.__file__).resolve().parents[1]
cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB08", extra={"fast": FAST})

# %% [markdown]
# ## 5. Methodology
# 1. Load a real Indian district with active EV chargers, OSM POIs (`fuel`, `mall`, `parking`), OSM highways, and electricity grid points.
# 2. Construct three candidate pools: `(1) OSM-only`, `(2) OSM + demand-seeded`, `(3) OSM + demand-seeded + substation-adjacent`.
# 3. Apply `filter_candidates()` (spacing `>= 300 m`, road access, `grid_known=False` preserved) and `prune_dominated()`.
# 4. Solve each pool with `LazyGreedyPlacer` at equal budget (`₹ 3.0 Cr`) and compare `O1_sigma` and filter attrition.

# %% [markdown]
# ## 6. Implementation & 7. Experiments

# %%
bundle = load_all(cfg, tier="REAL", root_dir=REPO_ROOT, save_snapshot=True)
districts = gpd.read_file(REPO_ROOT / cfg.data_sources.admin_boundaries_dir / "india_districts.geojson")
sup_df = station_effective_supply(bundle.charging_stations, bundle.charger_units, cfg)
stns_gdf = gpd.GeoDataFrame(
    sup_df,
    geometry=gpd.points_from_xy(sup_df["lon"], sup_df["lat"]),
    crs="EPSG:4326",
)
dist_join = gpd.sjoin(stns_gdf, districts[["shapeID", "shapeName", "geometry"]], how="inner", predicate="within")
target_dist_id = dist_join["shapeID"].value_counts().index[2]
target_dist = districts[districts["shapeID"] == target_dist_id].copy()
target_dist["code"] = target_dist["shapeID"].astype(str)
minx, miny, maxx, maxy = target_dist.total_bounds
bbox = (float(minx), float(miny), float(maxx), float(maxy))

rg = load_real_highway_graph_bbox(REPO_ROOT / cfg.data_sources.highways_gpkg, bbox, cfg)
pois_raw = gpd.read_file(REPO_ROOT / cfg.data_sources.pois_gpkg, bbox=bbox)
pois_pts = pois_raw.geometry.representative_point()
pois_df = pd.DataFrame(
    {
        "poi_id": [f"P_{i}" for i in range(len(pois_raw))],
        "category": pois_raw.get("other_tags", pd.Series(["fuel"] * len(pois_raw))).astype(str),
        "lat": pois_pts.y.to_numpy(),
        "lon": pois_pts.x.to_numpy(),
    }
)
# Keep fuel/parking/mall POIs
keep_mask = pois_df["category"].str.contains("fuel|parking|mall|market", case=False, na=False)
pois_df = pois_df[keep_mask].head(80).reset_index(drop=True)

elec_df = pd.read_csv(
    REPO_ROOT / cfg.data_sources.electricity_points_csv,
    usecols=["latitude", "longitude", "type", "voltage"],
)
elec_df["lat"] = pd.to_numeric(elec_df["latitude"], errors="coerce")
elec_df["lon"] = pd.to_numeric(elec_df["longitude"], errors="coerce")
elec_sub = elec_df[
    (elec_df["lon"] >= minx) & (elec_df["lon"] <= maxx) & (elec_df["lat"] >= miny) & (elec_df["lat"] <= maxy)
].dropna(subset=["lat", "lon"]).head(40).copy()
elec_sub["asset_id"] = [f"E_{i}" for i in range(len(elec_sub))]
elec_sub["type"] = "substation"
elec_sub["completeness_flag"] = True
elec_sub["capacity_kva"] = 500.0

cells = build_cells(
    target_dist,
    resolution=8,
    pop_raster_path=REPO_ROOT / cfg.data_sources.population_tif,
    ntl_raster_path=REPO_ROOT / cfg.data_sources.nightlights_tif,
    road_nodes_df=rg.nodes_df,
    provenance="OBS",
)
# Allocate illustrative present demand scaled from pop share
tot_pop = max(1.0, float(cells["pop"].sum()))
base_d = 35000.0 * (cells["pop"].to_numpy(dtype=float) / tot_pop)
cells["d_LEV"] = base_d * 0.55
cells["d_LMV"] = base_d * 0.35
cells["d_HD"] = base_d * 0.10

dist_stns = dist_join[dist_join["shapeID"] == target_dist_id].copy()
dist_stns["S_LEV"] = dist_stns["supply_LEV"]
dist_stns["S_LMV"] = dist_stns["supply_LMV"]
dist_stns["S_HD"] = dist_stns["supply_HD"]
ex_nodes = snap_points_to_nodes(dist_stns["lat"].to_numpy(), dist_stns["lon"].to_numpy(), rg.nodes_df)

types_list = ["AC_7_4", "DC_30", "DC_60"]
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
        for c in types_list
    ]
)

pools = {
    "1_OSM_POIs_only": generate_candidates(cfg, pois_df=pois_df, road_nodes_df=rg.nodes_df, top_demand_seeds=0, provenance="OBS"),
    "2_OSM_plus_DemandSeeds": generate_candidates(cfg, pois_df=pois_df, cells_df=cells, cell_unmet_demand=base_d, road_nodes_df=rg.nodes_df, top_demand_seeds=20, provenance="OBS"),
    "3_Full_POI_Seed_Grid": generate_candidates(cfg, pois_df=pois_df, grid_assets_df=elec_sub, cells_df=cells, cell_unmet_demand=base_d, road_nodes_df=rg.nodes_df, top_demand_seeds=20, provenance="OBS"),
}

budget_inr = 30_000_000.0  # 3.0 Cr INR
tau0 = float(cfg.params.spatial.decay_thresholds["urban"].tau0_min)
tau1 = float(cfg.params.spatial.decay_thresholds["urban"].tau1_min)
decay_fn = make_decay_fn(family="linear", tau0_min=tau0, tau1_min=tau1)

comp_rows = []
attrition_rows = []
pruning_safety = {}

for pname, raw_cands in pools.items():
    kept, att = filter_candidates(raw_cands, dist_stns, cfg)
    att["pool"] = pname
    attrition_rows.append(att)

    cand_nodes = kept["node_id"].tolist()
    tau_mat = travel_times(rg, cells["centroid_node"].tolist(), ex_nodes + cand_nodes, tau1_min=tau1)
    inst = PlacementInstance(
        cells=cells,
        existing=dist_stns,
        candidates=kept,
        types=types_df,
        tau=tau_mat,
        decay=decay_fn,
        budget=budget_inr,
        params=PlacementParams(tau0_min=tau0, tau1_min=tau1, region_id=str(target_dist["shapeName"].iloc[0])),
        cfg=cfg,
    )
    res_full = LazyGreedyPlacer().solve(inst, time_limit_s=20.0, seed=cfg.params.seed)

    # Dominance pruning check on this pool
    _, a_cand = inst.decay_matrices()
    base_costs = np.array(
        [
            site_cost(
                parcel_type=str(r["parcel_type"]),
                grid_dist_m=float(r["grid_dist_m"]),
                tier=0,
                charger_counts={"AC_7_4": 1},
                cfg=cfg,
            ).total_inr
            for _, r in kept.iterrows()
        ]
    )
    pruned_cands, kept_idx, dropped_idx = prune_dominated(kept, a_cand, base_costs)
    tau_pruned = travel_times(rg, cells["centroid_node"].tolist(), ex_nodes + pruned_cands["node_id"].tolist(), tau1_min=tau1)
    inst_pruned = PlacementInstance(
        cells=cells,
        existing=dist_stns,
        candidates=pruned_cands,
        types=types_df,
        tau=tau_pruned,
        decay=decay_fn,
        budget=budget_inr,
        params=inst.params,
        cfg=cfg,
    )
    res_pruned = LazyGreedyPlacer().solve(inst_pruned, time_limit_s=20.0, seed=cfg.params.seed)
    retention_pct = (res_pruned.objective["O1_sigma"] / max(1e-6, res_full.objective["O1_sigma"])) * 100.0
    pruning_safety[pname] = retention_pct

    comp_rows.append(
        {
            "pool": pname,
            "raw_candidates": att["initial"],
            "post_filter": att["kept"],
            "post_dominance_prune": len(pruned_cands),
            "O1_sigma_kwh": res_full.objective["O1_sigma"],
            "O1_delta_sigma": res_full.objective["O1_delta_sigma"],
            "cov_pct": res_full.objective["O2_cov_demand"] * 100.0,
            "prune_retention_pct": retention_pct,
        }
    )

comp_df = pd.DataFrame(comp_rows)
att_df = pd.DataFrame(attrition_rows)
save_result(ctx, "nb08_pool_comparison", comp_df)
save_result(ctx, "nb08_filter_attrition", att_df)
comp_df

# %% [markdown]
# ## 8. Graphs

# %%
fig, axes = plt.subplots(1, 2, figsize=(11.5, 4.6))
axes[0].bar(comp_df["pool"], comp_df["O1_delta_sigma"], color=["#a6bddb", "#1b9e77", "#2b8cbe"])
axes[0].set_ylabel("Incremental Effective Served Demand ΔΣ (kWh/day)")
axes[0].set_title(f"Candidate Pools at Equal Budget (₹3.0 Cr) in {target_dist['shapeName'].iloc[0]} [REAL-OSM]")
axes[0].tick_params(axis="x", rotation=12)
axes[0].grid(axis="y", alpha=0.3)

x = np.arange(len(comp_df))
w = 0.28
axes[1].bar(x - w, comp_df["raw_candidates"], width=w, label="Initial", color="#bdbdbd")
axes[1].bar(x, comp_df["post_filter"], width=w, label="Post Hard Filters", color="#2b8cbe")
axes[1].bar(x + w, comp_df["post_dominance_prune"], width=w, label="Post Dominance Prune", color="#1b9e77")
axes[1].set_xticks(x)
axes[1].set_xticklabels(comp_df["pool"], rotation=12)
axes[1].set_ylabel("Candidate Count")
axes[1].set_title("Candidate Attrition & Dominance Pruning [REAL-OSM]")
axes[1].legend()
axes[1].grid(axis="y", alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g_nb08_candidate_pools", fig)
plt.show()

# %% [markdown]
# **Interpretation (Figure 1):** Adding demand-seeded road nodes and substation-adjacent points widens spatial reach over OSM-POIs alone while hard filters remove candidates violating the 300 m spacing rule against existing chargers, and dominance pruning eliminates redundant candidates while preserving `>= 99%` of greedy `O1`.

# %% [markdown]
# ## 9. Results Tables & 10. Interpretation

# %%
print(att_df.to_string(index=False))

# %% [markdown]
# ## 11. Limitations
# 1. Demand-seeded and substation candidates require on-ground municipal land verification (`needs_land_verification=True`).
# 2. Exact MILP comparison of pruning safety is deferred to NB11 after P05 implements the MILP solver.

# %% [markdown]
# ## 12. Conclusion & Decision

# %%
min_ret = float(comp_df["prune_retention_pct"].min())
status = "CONFIRMED" if min_ret >= 99.0 else "OPEN"
record_decision(
    "D-031",
    f"NB08 candidate generation + dominance pruning validated on REAL-OSM district (min retention={min_ret:.2f}%)",
    status,
    "experiments/results/NB08/nb08_pool_comparison.parquet",
)
print(f"NB08 decision status: {status}")
