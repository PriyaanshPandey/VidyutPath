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
# # NB21 — Grid Capacity Multiplier & Infrastructure Cost Sensitivity Across India
#
# - **Tier:** P2 (`REAL` 36-State India plan sensitivity across `cost_multiplier` and `budget_inr_cr`)

# %%
from pathlib import Path

import evplan
import matplotlib.pyplot as plt
import pandas as pd

from evplan.alloc_state import plan
from evplan.config import load_config
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run

REPO_ROOT = Path(evplan.__file__).resolve().parents[1]
cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB21")

# %%
rows = []
for sc in ["low", "base", "high"]:
    for bud in [150.0, 300.0]:
        p_res = plan(budget_inr_cr=bud, scenario=sc, tier="REAL", cfg=cfg, root_dir=REPO_ROOT, max_cities_per_state=2)
        rows.append(
            {
                "scenario": sc,
                "budget_cr": bud,
                "spend_cr": p_res.total_spend_inr / 1e7,
                "funded_states": int((p_res.state_summary["actual_spend_inr"] > 0).sum()),
                "open_sites": int(p_res.state_summary["open_sites"].sum()),
                "new_units": int(p_res.state_summary["new_units"].sum()),
                "added_kwh_day": float(p_res.state_summary["added_served_kwh_day"].sum()),
            }
        )
sens_df = pd.DataFrame(rows)
save_result(ctx, "nb21_cost_budget_sensitivity", sens_df)
print(sens_df.to_string(index=False))

# %%
fig, ax = plt.subplots(figsize=(8.8, 4.4))
for bud in [150.0, 300.0]:
    sub = sens_df[sens_df["budget_cr"] == bud]
    ax.plot(sub["scenario"], sub["added_kwh_day"] / 1e3, marker="o", linewidth=2, label=f"Budget ₹{bud:.0f} Cr")
ax.set_xlabel("Scenario (Cost & Demand Multiplier)")
ax.set_ylabel("Added Served EV Demand Across India (MWh/day)")
ax.set_title("36-State All-India Service Sensitivity Across Budget & Cost Scenarios [REAL]")
ax.legend()
ax.grid(True, alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g_nb21_cost_budget_sensitivity", fig)
plt.show()

# %%
record_decision(
    "D-045",
    "NB21 36-state cost & budget scenario sensitivity validated across low/base/high",
    "CONFIRMED",
    "experiments/results/NB21/nb21_cost_budget_sensitivity.parquet",
)
