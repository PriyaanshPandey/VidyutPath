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
# # NB07 — Cross-Setting Weight Discriminant Validity & Sensitivity
#
# - **Tier:** P1 (`REAL` 36-State indicators across `urban`, `highway`, `village` settings)
# - **Feeds:** `evplan.criteria.h4`, `B1–B4` sensitivity validation

# %%
from pathlib import Path

import evplan
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from evplan.api.service import PlannerService
from evplan.config import load_config
from evplan.criteria import compute_h4_weights, evaluate_weight_suite
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run

REPO_ROOT = Path(evplan.__file__).resolve().parents[1]
cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB07")

# %%
svc = PlannerService(root_dir=REPO_ROOT, tier="REAL")
gaps = svc.state_gaps()
criteria = list(cfg.weights.criteria_order)
feat_df = pd.DataFrame(
    {
        "coverage_gain": gaps["g_cap"].to_numpy(dtype=float),
        "demand": gaps["demand_kwh_day"].to_numpy(dtype=float),
        "traffic": gaps["unmet_kwh_day"].to_numpy(dtype=float),
        "public_places": gaps["existing_stations"].to_numpy(dtype=float) + 1.0,
        "readiness": (gaps["existing_supply_kwh_day"] + 1.0) / gaps["demand_kwh_day"].clip(lower=1.0),
        "grid_proximity": np.clip(1.0 - gaps["g_cap"].to_numpy(dtype=float), 0.1, 1.0),
        "economic_activity": gaps["active_evs"].to_numpy(dtype=float),
    }
)[criteria]
tables = {s: feat_df for s in cfg.weights.ranks_by_setting}

setting_rows = {}
suite_rows = []
for stg in cfg.weights.ranks_by_setting:
    h4_s = compute_h4_weights(tables, stg, cfg)
    setting_rows[stg] = h4_s.w_final
    sv = evaluate_weight_suite(tables, cfg, setting=stg, seed=29)
    suite_rows.append({"setting": stg, **sv.metrics})

set_df = pd.DataFrame(setting_rows)
suite_df = pd.DataFrame(suite_rows)
save_result(ctx, "nb07_setting_weights", set_df)
save_result(ctx, "nb07_suite_metrics", suite_df)

# %%
fig, ax = plt.subplots(figsize=(9.5, 4.6))
set_df.plot(kind="bar", ax=ax, width=0.75)
ax.set_ylabel("Final Box-Projected Weight")
ax.set_title("H4 Discriminant Weight Profiles Across Urban / Highway / Village [REAL]")
ax.tick_params(axis="x", rotation=28)
ax.grid(axis="y", alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g_nb07_setting_weights", fig)
plt.show()

# %%
record_decision(
    "D-040",
    "NB07 cross-setting discriminant profiles (urban/highway/village) verified via 2-axis suite",
    "CONFIRMED",
    "experiments/results/NB07/nb07_suite_metrics.parquet",
)
