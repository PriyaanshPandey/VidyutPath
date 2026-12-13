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
# # NB06 — MCDA Weighting Comparison & H4 Four-Stage Pipeline Evaluation
#
# - **Tier:** P1 (`REAL` 36-State covariates + `SYNTH` 2-Axis Suite `A1–A5`, `B1–B4`)
# - **Feeds:** `evplan.criteria`, `config/weights.yaml`

# %% [markdown]
# ## 1. Objective
# Compare Equal, ROC, Entropy, CRITIC, PCA, AHP, Hybrid, LP-Dual, and the **H4 4-stage box-constrained** weighting method across All-India state indicators, tune `lambda` across `lambda_candidates`, and evaluate against the pre-registered 2-axis suite (`EXPERIMENTS §4, §8`).

# %%
from pathlib import Path

import evplan
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from evplan.api.service import PlannerService
from evplan.config import load_config
from evplan.criteria import (
    compute_h4_weights,
    critic_weights,
    entropy_weights,
    equal_weights,
    evaluate_weight_suite,
    pca_weights,
    roc_weights,
)
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run

FAST = True
REPO_ROOT = Path(evplan.__file__).resolve().parents[1]
cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB06", extra={"fast": FAST})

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
tables_by_setting = {s: feat_df for s in cfg.weights.ranks_by_setting}

# Compare all weighting methods on India's 36-state matrix
ranks_urb = cfg.weights.ranks_by_setting["urban"]
methods = {
    "Equal": equal_weights(criteria),
    "ROC": roc_weights(ranks_urb, criteria),
    "Entropy": entropy_weights(feat_df, criteria),
    "CRITIC": critic_weights(feat_df, criteria),
    "PCA": pca_weights(feat_df, criteria),
    "H4_Final": compute_h4_weights(tables_by_setting, "urban", cfg).w_final,
}
w_df = pd.DataFrame(methods)
save_result(ctx, "nb06_method_weights", w_df)

# Evaluate H4 lambda candidates via 2-axis suite
lam_rows = []
for lam in cfg.weights.lambda_candidates:
    h4_l = compute_h4_weights(tables_by_setting, "urban", cfg, lambda_override=lam)
    suite = evaluate_weight_suite(tables_by_setting, cfg, setting="urban", weights_override=h4_l.w_final, seed=17)
    lam_rows.append({"lambda": lam, **suite.metrics, "all_passed": suite.all_passed})
lam_df = pd.DataFrame(lam_rows)
save_result(ctx, "nb06_lambda_ablation", lam_df)
print(lam_df.to_string(index=False))

# %%
fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))
w_df.plot(kind="bar", ax=axes[0], width=0.8)
axes[0].set_ylabel("Weight Value (Sum = 1.0)")
axes[0].set_title("Comparison of 6 Weighting Methods on 36 India States [REAL]")
axes[0].tick_params(axis="x", rotation=30)
axes[0].grid(axis="y", alpha=0.3)

axes[1].plot(lam_df["lambda"], lam_df["a1_spearman"], marker="o", label="A1 Spearman >= 0.80")
axes[1].plot(lam_df["lambda"], lam_df["a3_stability_tau"], marker="s", label="A3 Kendall tau >= 0.85")
axes[1].plot(lam_df["lambda"], lam_df["b4_lofo_retention"], marker="^", label="B4 LOFO Retention")
axes[1].axhline(0.80, color="gray", linestyle="--", alpha=0.6)
axes[1].set_xlabel("H4 Blend Weight lambda")
axes[1].set_ylabel("Metric Score")
axes[1].set_title("H4 Lambda Sensitivity Across Axis A & B Checks")
axes[1].legend()
axes[1].grid(True, alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g_nb06_weights_comparison", fig)
plt.show()

# %%
best_row = lam_df.sort_values(["a3_stability_tau", "a1_spearman"], ascending=False).iloc[0]
record_decision(
    "D-039",
    f"NB06 H4 weighting evaluated across 36 states (best lambda={best_row['lambda']}, A1 rho={best_row['a1_spearman']:.3f}, A3 tau={best_row['a3_stability_tau']:.3f})",
    "CONFIRMED" if float(best_row["a3_stability_tau"]) >= 0.85 else "OPEN",
    "experiments/results/NB06/nb06_lambda_ablation.parquet",
)
