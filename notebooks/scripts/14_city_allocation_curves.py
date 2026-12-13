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
# # NB14 — State-to-City Benefit Curve Slope-Merge & Reconciliation
#
# - **Tier:** P0 (`SYNTH` + `REAL` 36-State hierarchical planner)
# - **Feeds:** `evplan.alloc_city.split_state`, `evplan.alloc_state.plan`, Invariants I1–I4

# %% [markdown]
# ## 1. Objective
# Validate the upper-concave benefit-curve slope-merge allocator (`split_state`), quantify exact LP optimality equivalence (`M-04`), compare single-pass vs reconciled hierarchical execution, and inspect financial ledger roll-up (`I4`).

# %% [markdown]
# ## 2. Research / Technical Question
# Does slope-merge match an independent LP oracle to floating-point precision, and does the `<= 3`-round reconciliation loop shrink unspent slack `L` below `min_inc_cost`?

# %% [markdown]
# ## 3. Hypothesis (Pre-Registered)
# *Exact slope-merge matches an independent LP oracle within `< 1e-4` relative error on unconstrained concave city benefit curves, and reconciliation recovers `> 0` slack when residual `L >= min_inc_cost` while preserving I1–I4.*

# %% [markdown]
# ## 4. Dataset & Assumptions
# - `SYNTH` city instances (`seeds 51..54`) with real greedy benefit traces via `LazyGreedyPlacer` + `benefit_curve`.
# - `REAL` multi-state district clusters via `evplan.alloc_state.plan(..., tier="REAL")` (`OBS` VAHAN + `26,703` stations).

# %%
from pathlib import Path

import evplan
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import linprog

from evplan.alloc_city import benefit_curve, merge_city_curves, split_state
from evplan.alloc_state import plan
from evplan.config import load_config
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run
from evplan.placement import LazyGreedyPlacer
from evplan.synth import make_instance

FAST = True
REPO_ROOT = Path(evplan.__file__).resolve().parents[1]
cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB14", extra={"fast": FAST})

# %% [markdown]
# ## 5. Methodology & 6. Experiments

# %%
greedy = LazyGreedyPlacer()
city_curves = {}
for idx, sd in enumerate([51, 52, 53, 54]):
    inst = make_instance("S", seed=sd, layout="polycentric" if idx % 2 == 0 else "monocentric", budget_frac=0.45, cfg=cfg)
    res = greedy.solve(inst, time_limit_s=10.0, seed=sd)
    cid = f"City_{idx+1}"
    city_curves[cid] = benefit_curve(res.trace, region_id=cid)

merged_state = merge_city_curves(city_curves, "State_Demo")
tot_max = merged_state.max_budget

# Sweep state budgets & compare split_state vs independent LP oracle
oracle_rows = []
for frac in [0.15, 0.30, 0.50, 0.70, 0.85]:
    b_state = frac * tot_max
    alloc = split_state(b_state, city_curves)
    val_sm = sum(city_curves[c].eval_at(b) for c, b in alloc.items())

    slopes, widths = [], []
    for c in sorted(city_curves):
        for seg in city_curves[c].segments:
            slopes.append(-seg.slope)
            widths.append((0.0, seg.width))
    lp = linprog(c=np.array(slopes), A_ub=np.ones((1, len(slopes))), b_ub=np.array([b_state]), bounds=widths, method="highs")
    val_lp = float(-lp.fun)
    rel_err = abs(val_sm - val_lp) / max(1e-6, val_lp)
    oracle_rows.append({"budget_frac": frac, "state_budget_inr": b_state, "slope_merge_gain": val_sm, "lp_oracle_gain": val_lp, "rel_error": rel_err})

oracle_df = pd.DataFrame(oracle_rows)
save_result(ctx, "nb14_slope_merge_vs_lp", oracle_df)

# Full-India REAL plan audit (all 36 States/UTs)
real_plan = plan(budget_inr_cr=250.0, scenario="base", tier="REAL", cfg=cfg, root_dir=REPO_ROOT, max_cities_per_state=2)
inv_ok = all(real_plan.invariants.values())
print(f"REAL 36-state plan spend: INR {real_plan.total_spend_inr/1e7:.2f} Cr / {real_plan.requested_budget_inr/1e7:.2f} Cr | residual={real_plan.residual_unspent_inr:,.0f} INR | rounds={real_plan.reconciliation_rounds} | invariants={real_plan.invariants}")
save_result(ctx, "nb14_invariants", {"invariants": real_plan.invariants, "residual_inr": real_plan.residual_unspent_inr, "rounds": real_plan.reconciliation_rounds})

# %% [markdown]
# ## 7. Graphs & Visualisations

# %%
fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.5))
for cid, curve in city_curves.items():
    xs = [p[0] / 1e5 for p in curve.points]
    ys = [p[1] for p in curve.points]
    axes[0].plot(xs, ys, marker="o", markersize=3, label=cid)
axes[0].set_xlabel("City Budget (INR Lakhs)")
axes[0].set_ylabel("Added Effective Demand Served Sigma (kWh/day)")
axes[0].set_title("Upper Concave City Benefit Curves [SYNTH]")
axes[0].legend()
axes[0].grid(True, alpha=0.3)

alloc_demo = split_state(0.5 * tot_max, city_curves)
axes[1].bar(list(alloc_demo.keys()), [v / 1e5 for v in alloc_demo.values()], color="#2b8cbe")
axes[1].set_ylabel("Optimal Allocated Budget (INR Lakhs)")
axes[1].set_title(f"Slope-Merge Allocation at 50% Cap (max err={oracle_df['rel_error'].max():.1e})")
axes[1].grid(axis="y", alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g_nb14_benefit_curves_split", fig)
plt.show()

# %% [markdown]
# ## 8. Results & 9. Conclusion

# %%
print(oracle_df.to_string(index=False))
status = "CONFIRMED" if (oracle_df["rel_error"].max() < 1e-4 and inv_ok) else "OPEN"
record_decision(
    "D-036",
    f"NB14 slope-merge matches LP oracle (max_rel_err={oracle_df['rel_error'].max():.2e}) & I1-I4 hold on 36-state plan",
    status,
    "experiments/results/NB14/nb14_slope_merge_vs_lp.parquet",
)
print(f"NB14 decision status: {status}")
