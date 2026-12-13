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
# # NB18 — Latin Hypercube Uncertainty Propagation & Sensitivity Attribution
#
# - **Tier:** P1 (`SYNTH S` full LHS propagation + Spearman sensitivity ranking)
# - **Feeds:** `evplan.robust.uncertainty`, API P10/P50/P90 ranges

# %%
import matplotlib.pyplot as plt
import pandas as pd

from evplan.config import load_config
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run
from evplan.placement import LazyGreedyPlacer
from evplan.robust import propagate_uncertainty
from evplan.synth import make_instance

cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB18")

# %%
inst = make_instance("S", seed=61, budget_frac=0.35, cfg=cfg)
res = LazyGreedyPlacer().solve(inst, time_limit_s=10.0, seed=61)
unc = propagate_uncertainty(inst, res, cfg, n_draws=100, seed=61)

band_rows = [
    {"metric": k, "p10": unc[k].p10, "p50": unc[k].p50, "p90": unc[k].p90, "mean": unc[k].mean, "std": unc[k].std}
    for k in ("demand_kwh_day", "spend_inr", "O1_sigma")
]
band_df = pd.DataFrame(band_rows)
sens_df = pd.DataFrame([{"pair": k, "spearman_r": v} for k, v in unc["sensitivity_spearman"].items()])
save_result(ctx, "nb18_uncertainty_bands", band_df)
save_result(ctx, "nb18_spearman_sensitivity", sens_df)
print(band_df.to_string(index=False))

# %%
fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.5))
axes[0].hist(unc["draws"]["daily_km_mult"] * unc["draws"]["kwh_per_km_mult"], bins=20, color="#2b8cbe", edgecolor="white")
axes[0].set_xlabel("Demand Multiplier (daily_km x kwh/km)")
axes[0].set_ylabel("LHS Draw Count")
axes[0].set_title("LHS Stratified Demand Uncertainty Distribution (N=100)")
axes[0].grid(axis="y", alpha=0.3)

s_sig = sens_df[sens_df["pair"].str.startswith("sigma_vs_")].sort_values("spearman_r")
axes[1].barh(s_sig["pair"], s_sig["spearman_r"], color="#1b9e77")
axes[1].set_xlabel("Spearman Rank Correlation with Served Demand O1_sigma")
axes[1].set_title("Tornado Attribution of Output Uncertainty")
axes[1].grid(axis="x", alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g_nb18_uncertainty_tornado", fig)
plt.show()

# %%
record_decision(
    "D-042",
    "NB18 LHS P10/P50/P90 uncertainty bands & Spearman sensitivity attribution verified",
    "CONFIRMED",
    "experiments/results/NB18/nb18_uncertainty_bands.parquet",
)
