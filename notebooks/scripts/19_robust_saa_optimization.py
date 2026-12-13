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
# # NB19 — Two-Stage SAA + CVaR Robust Portfolio Optimization
#
# - **Tier:** P2 (`SYNTH S` multi-scenario stress testing + Rockafellar-Uryasev CVaR vs Minimax Regret)

# %%
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from evplan.config import load_config
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run
from evplan.placement import LazyGreedyPlacer, MILPPlacer, PlacementInstance, PlacementParams, PopProportionalPlacer, evaluate
from evplan.robust import minimax_regret_selection, solve_saa_cvar
from evplan.synth import make_instance

cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB19")

# %%
base_inst = make_instance("S", seed=71, budget_frac=0.35, cfg=cfg)
# Candidate policies trained under nominal vs conservative budget vs greedy vs pop-prop
policies = {
    "MILP_Nominal": MILPPlacer(enforce_cov_floor=False, lexicographic_min_cost=False).solve(base_inst, time_limit_s=10.0, seed=71),
    "LazyGreedy": LazyGreedyPlacer().solve(base_inst, time_limit_s=10.0, seed=71),
    "PopProp": PopProportionalPlacer().solve(base_inst, seed=71),
}

# Evaluate across LHS demand & cost multiplier scenarios
rng = np.random.default_rng(71)
n_scen = 10
scen_mults = np.clip(rng.normal(1.0, 0.25, size=n_scen), 0.55, 1.55)
dem_cols = [f"d_{g}" for g in base_inst.groups if f"d_{g}" in base_inst.cells.columns]

mat = np.zeros((len(policies), n_scen), dtype=float)
p_names = list(policies.keys())
for w_idx, dm in enumerate(scen_mults):
    c_mod = base_inst.cells.copy()
    for col in dem_cols:
        c_mod[col] = c_mod[col] * float(dm)
    inst_w = PlacementInstance(
        cells=c_mod, existing=base_inst.existing, candidates=base_inst.candidates,
        types=base_inst.types, tau=base_inst.tau, decay=base_inst.decay,
        budget=base_inst.budget, params=base_inst.params, groups=base_inst.groups, cfg=cfg,
    )
    for d_idx, pn in enumerate(p_names):
        pr = policies[pn]
        ev = evaluate(inst_w, pr.o, pr.n, pr.grid_tier, status="EVAL")
        mat[d_idx, w_idx] = ev.objective["O1_sigma"]

cvar_res = solve_saa_cvar(mat, p_names, beta=cfg.scenarios.cvar_beta, lambda_r=cfg.scenarios.cvar_lambda_r)
_, reg_name, max_reg = minimax_regret_selection(mat, p_names)
out_df = pd.DataFrame(mat, index=p_names, columns=[f"Scen_{i}" for i in range(n_scen)])
save_result(ctx, "nb19_saa_scenario_matrix", out_df.reset_index())
print(f"SAA+CVaR winner: {cvar_res.chosen_name} (E[O1]={cvar_res.expected_o1:.1f}, CVaR={cvar_res.cvar_o1:.1f}) | Minimax Regret: {reg_name} ({max_reg:.1f})")

# %%
fig, ax = plt.subplots(figsize=(9.5, 4.5))
for idx, pn in enumerate(p_names):
    ax.plot(range(n_scen), mat[idx], marker="o", label=f"{pn} (mean={mat[idx].mean():.0f})")
ax.set_xlabel("Demand Stress Scenario Index")
ax.set_ylabel("Effective Served Demand O1_sigma (kWh/day)")
ax.set_title(f"Two-Stage SAA + CVaR Robust Portfolio Evaluation (Winner: {cvar_res.chosen_name})")
ax.legend()
ax.grid(True, alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g_nb19_saa_cvar", fig)
plt.show()

# %%
record_decision(
    "D-043",
    f"NB19 Rockafellar-Uryasev SAA+CVaR winner={cvar_res.chosen_name}, minimax_regret={reg_name}",
    "CONFIRMED",
    "experiments/results/NB19/nb19_saa_scenario_matrix.parquet",
)
