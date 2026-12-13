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
# # NB16 — All-India 36-State Equity-Efficiency Pareto (α-Fairness Sweep)
#
# - **Tier:** P1 (`REAL` All-India 36 States/UTs)
# - **Feeds:** `evplan.evaluate.fairness`, Deliverable `G9`

# %%
from pathlib import Path

import evplan
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from evplan.alloc_state import plan
from evplan.config import load_config
from evplan.evaluate import fairness_report, lorenz_curve
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run

REPO_ROOT = Path(evplan.__file__).resolve().parents[1]
cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB16")

# %%
alphas = [0.0, 0.5, 1.0, 1.5, 2.0, 3.0]
rows = []
lorenz_data = {}
for al in alphas:
    p_res = plan(budget_inr_cr=250.0, scenario="base", tier="REAL", cfg=cfg, root_dir=REPO_ROOT, alpha_override=al, max_cities_per_state=2)
    st_df = p_res.state_summary
    ratios = ((st_df["sigma_0_kwh_day"] + st_df["added_served_kwh_day"]) / st_df["demand_kwh_day"].clip(lower=1.0)).to_numpy(dtype=float)
    w_dem = st_df["demand_kwh_day"].to_numpy(dtype=float)
    rep = fairness_report(ratios, weights=w_dem, epsilon=cfg.policy.atkinson_epsilon)
    rows.append({"alpha": al, "total_added_kwh_day": float(st_df["added_served_kwh_day"].sum()), **rep})
    if al in (0.0, 1.0, 2.0):
        lorenz_data[al] = lorenz_curve(ratios, weights=w_dem)

sweep_df = pd.DataFrame(rows)
save_result(ctx, "nb16_alpha_fairness_sweep", sweep_df)
print(sweep_df.to_string(index=False))

# %%
fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6))
axes[0].plot(sweep_df["gini"], sweep_df["total_added_kwh_day"] / 1e3, marker="o", color="#2b8cbe")
for _, r in sweep_df.iterrows():
    axes[0].annotate(f"α={r['alpha']}", (r["gini"], r["total_added_kwh_day"] / 1e3), fontsize=8)
axes[0].set_xlabel("Weighted Gini of State Service Ratio (Lower = Fairer)")
axes[0].set_ylabel("Total Added Served Demand (MWh/day)")
axes[0].set_title("G9a: Equity-Efficiency Trade-Off Across All 36 States [REAL]")
axes[0].grid(True, alpha=0.3)

axes[1].plot([0, 1], [0, 1], "k--", alpha=0.4, label="Perfect Equality")
for al, (lx, ly) in lorenz_data.items():
    axes[1].plot(lx, ly, linewidth=2.0, label=f"α={al}")
axes[1].set_xlabel("Cumulative Share of National EV Demand")
axes[1].set_ylabel("Cumulative Share of Service Ratio")
axes[1].set_title("G9b: Lorenz Curves Across India (36 States) [REAL]")
axes[1].legend()
axes[1].grid(True, alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g9_equity_efficiency_lorenz", fig)
plt.show()

# %%
g0 = float(sweep_df.loc[sweep_df["alpha"] == 0.0, "gini"].iloc[0])
g2 = float(sweep_df.loc[sweep_df["alpha"] == 2.0, "gini"].iloc[0])
record_decision(
    "D-041",
    f"NB16 36-state alpha sweep confirmed (Gini alpha=0->2: {g0:.3f}->{g2:.3f})",
    "CONFIRMED" if g2 <= g0 + 0.02 else "OPEN",
    "experiments/results/NB16/nb16_alpha_fairness_sweep.parquet",
)
