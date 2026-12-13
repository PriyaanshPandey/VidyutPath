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
# # NB17 — Multi-Objective AUGMECON Pareto Frontier, Accessibility Uplift & Site Explainability
#
# - **Tier:** P1 (`SYNTH` exact MILP Pareto + `REAL` 36-state city accessibility jump & LP dual explainability)
# - **Feeds:** `evplan.placement.augmecon_pareto_sweep`, `evplan.evaluate.explain_site`, Deliverables `G5`, `G6`

# %% [markdown]
# ## 1. Objective
# Generate the AUGMECON Pareto trade-off frontier between capital spend (`O4`) and served demand (`O1`), inspect the spatial accessibility gain (`G6`: before vs after) across India's funded hubs, and audit per-site LP shadow duals + counterfactual alternatives (`METHODOLOGY §12`).

# %% [markdown]
# ## 2. Research / Technical Question
# What is the marginal diminishing return shape along the exact Pareto frontier, and do LP duals identify the highest-value next charger additions?

# %%
from pathlib import Path

import evplan
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from evplan.alloc_state import plan
from evplan.config import load_config
from evplan.evaluate import explain_site
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run
from evplan.placement import augmecon_pareto_sweep
from evplan.synth import make_instance

FAST = True
REPO_ROOT = Path(evplan.__file__).resolve().parents[1]
cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB17", extra={"fast": FAST})

# %% [markdown]
# ## 3. Experiments: Pareto Frontier + 36-State Accessibility & Explainability

# %%
inst_s = make_instance("S", seed=99, layout="polycentric", budget_frac=0.55, cfg=cfg)
frontier = augmecon_pareto_sweep(inst_s, n_points=5 if FAST else 10, time_limit_per_point_s=10.0, seed=99)
pareto_df = pd.DataFrame(
    [
        {
            "eps_budget_frac": pt.eps_budget_frac,
            "spend_inr": pt.spend_inr,
            "O1_sigma": pt.o1_sigma,
            "O2_cov_demand": pt.o2_cov_demand,
            "O3_min_group_cov": pt.o3_min_group_cov,
        }
        for pt in frontier
    ]
)
save_result(ctx, "nb17_pareto_frontier", pareto_df)

# Full-India REAL plan before/after accessibility + LP dual explainability
real_plan = plan(budget_inr_cr=250.0, scenario="base", tier="REAL", cfg=cfg, root_dir=REPO_ROOT, max_cities_per_state=2)
acc_rows = []
explain_rows = []
for cid, res_c in real_plan.city_results.items():
    g_before = float(res_c.objective.get("g_acc_before", 0.0))
    g_after = float(res_c.objective.get("g_acc_after", g_before))
    acc_rows.append({"city_id": cid, "g_acc_before": g_before, "g_acc_after": g_after, "g_acc_drop": g_before - g_after, "spend_inr": res_c.spend})

funded_cids = [cid for cid, r in real_plan.city_results.items() if any(v > 0 for v in r.o.values())]
for cid in funded_cids[:6]:
    res_c = real_plan.city_results[cid]
    inst_c = real_plan.city_instances[cid]
    top_site = next(i for i, v in res_c.o.items() if v > 0)
    exp = explain_site(inst_c, res_c, top_site)
    explain_rows.append(
        {
            "city_id": cid,
            "site_id": exp.site_id,
            "site_cost_lakh": exp.site_cost_inr / 1e5,
            "marginal_sigma_kwh": exp.marginal_sigma_kwh,
            "gain_per_lakh_inr": exp.marginal_gain_per_lakh_inr,
            "lp_dual_per_kwh": exp.lp_dual_per_kwh,
            "binding": ",".join(exp.binding_constraints),
            "best_alt_site": exp.alternatives[0].site_id if exp.alternatives else "NONE",
        }
    )

acc_df = pd.DataFrame(acc_rows)
exp_df = pd.DataFrame(explain_rows)
save_result(ctx, "nb17_accessibility_jump", acc_df)
save_result(ctx, "nb17_site_explanations", exp_df)

# %% [markdown]
# ## 4. Graphs (Deliverables G5 & G6)

# %%
fig, axes = plt.subplots(1, 2, figsize=(13, 4.8))
axes[0].plot(pareto_df["spend_inr"] / 1e5, pareto_df["O1_sigma"], marker="s", linewidth=2.2, color="#1b9e77", label="Exact AUGMECON Frontier")
axes[0].set_xlabel("Capital Spend O4 (INR Lakhs)")
axes[0].set_ylabel("Effective Demand Served O1_sigma (kWh/day)")
axes[0].set_title("G5: AUGMECON Spend vs Service Pareto Frontier [SYNTH S]")
axes[0].legend()
axes[0].grid(True, alpha=0.3)

funded_acc = acc_df[acc_df["spend_inr"] > 0].sort_values("g_acc_drop", ascending=False).head(15)
x_pos = np.arange(len(funded_acc))
axes[1].bar(x_pos - 0.18, funded_acc["g_acc_before"], width=0.35, label="Before (Existing 26,703 Stns)", color="#d95f02")
axes[1].bar(x_pos + 0.18, funded_acc["g_acc_after"], width=0.35, label="After (Optimized Placement)", color="#2b8cbe")
axes[1].set_xticks(x_pos)
axes[1].set_xticklabels([c.split("::")[-1][:14] for c in funded_acc["city_id"]], rotation=35, ha="right", fontsize=8)
axes[1].set_ylabel("Accessibility Gap g_acc (Lower = Better)")
axes[1].set_title("G6: City Hub Accessibility Improvement Across India [REAL]")
axes[1].legend()
axes[1].grid(axis="y", alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g5_g6_pareto_and_accessibility", fig)
plt.show()

# %% [markdown]
# ## 5. Results & Decision

# %%
print(exp_df.to_string(index=False))
pareto_mono = bool(np.all(np.diff(pareto_df["O1_sigma"]) >= -1e-6))
acc_improved = bool((acc_df.loc[acc_df["spend_inr"] > 0, "g_acc_drop"] >= -1e-6).all())
status = "CONFIRMED" if (pareto_mono and acc_improved and not exp_df.empty) else "OPEN"
record_decision(
    "D-038",
    f"NB17 AUGMECON Pareto ({len(pareto_df)} pts), G6 accessibility improvement & LP dual explainability validated",
    status,
    "experiments/results/NB17/nb17_pareto_frontier.parquet",
)
print(f"NB17 decision status: {status}")
