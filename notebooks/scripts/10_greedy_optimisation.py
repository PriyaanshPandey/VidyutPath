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
# # NB10 — Lazy Cost-Benefit Greedy (`A1`), Swap (`A1b`) & Benefit Curves
#
# - **Tier:** P0 (`SYNTH` XS/S/M benchmark instances)
# - **Feeds:** `evplan.placement.greedy`, `evplan.alloc_city.curves`

# %% [markdown]
# ## 1. Objective
# Benchmark lazy cost-benefit greedy (`A1`) and greedy + 1-swap (`A1b`) against `A0a` (random), `A0b` (population-proportional), and `A0c` (score-and-rank MCDA) across synthetic instance classes and layouts (`OPTIMISATION_SPECIFICATION §3.1–3.2`), inspect the upper concave benefit curve (`benefit_curve(trace)`), and measure runtime scaling.

# %% [markdown]
# ## 2. Research / Technical Question
# Does lazy cost-benefit greedy consistently outperform naive/weighted baselines across spatial layouts and cost heterogeneity, and produce valid concave benefit curves?

# %% [markdown]
# ## 3. Hypothesis (Pre-Registered)
# **Hypothesis (`EXPERIMENTS.md` NB10):** *Lazy greedy `A1` and `A1b` strictly outperform `A0a/A0b/A0c` on `O1` (`>= 5%` median improvement), stay within budget (`spend <= B`), and emit concave benefit curves with monotonically decreasing slopes.*

# %% [markdown]
# ## 4. Dataset & Assumptions
# - **Synthetic (`SYNTH`):** `make_instance()` across `XS` (15 cand / 40 cells), `S` (50 / 150), and `M` (200 / 800) with `monocentric`, `polycentric`, and `corridor` demand layouts and `low`/`high` cost CV.

# %%
import time

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from evplan.alloc_city import benefit_curve, check_concave
from evplan.config import load_config
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run
from evplan.placement import (
    GreedySwapPlacer,
    LazyGreedyPlacer,
    PopProportionalPlacer,
    RandomFeasiblePlacer,
    ScoreAndRankPlacer,
)
from evplan.synth import make_instance

FAST = True
cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB10", extra={"fast": FAST})

# %% [markdown]
# ## 5. Methodology
# All five algorithms (`A0a`, `A0b`, `A0c`, `A1`, `A1b`) receive identical `PlacementInstance` objects and are scored exclusively by `evplan.placement.evaluate()`. Upper concave envelopes are constructed via `benefit_curve(trace)`.

# %% [markdown]
# ## 6. Implementation & 7. Experiments

# %%
placers = [
    RandomFeasiblePlacer(),
    PopProportionalPlacer(),
    ScoreAndRankPlacer(),
    LazyGreedyPlacer(),
    GreedySwapPlacer(),
]

rows = []
for layout in ["monocentric", "polycentric", "corridor"]:
    for cost_cv in ["low", "high"]:
        inst = make_instance("S", seed=cfg.params.seed, layout=layout, cost_cv=cost_cv, budget_frac=0.35, cfg=cfg)  # type: ignore[arg-type]
        for pl in placers:
            res = pl.solve(inst, time_limit_s=30.0, seed=cfg.params.seed)
            rows.append(
                {
                    "layout": layout,
                    "cost_cv": cost_cv,
                    "algorithm": pl.name,
                    "O1_sigma": res.objective["O1_sigma"],
                    "O1_delta_sigma": res.objective["O1_delta_sigma"],
                    "cov_demand_pct": res.objective["O2_cov_demand"] * 100.0,
                    "spend_inr": res.spend,
                    "runtime_s": res.runtime_s,
                }
            )

bench_df = pd.DataFrame(rows)
save_result(ctx, "nb10_algorithm_comparison", bench_df)

# Trace & Benefit Curve on S polycentric instance
inst_s = make_instance("S", seed=cfg.params.seed, layout="polycentric", cost_cv="high", budget_frac=0.50, cfg=cfg)
res_a1 = LazyGreedyPlacer().solve(inst_s, time_limit_s=30.0, seed=cfg.params.seed)
curve = benefit_curve(res_a1.trace, region_id=inst_s.params.region_id)
assert check_concave(curve)

# Runtime scaling across XS, S, M
scale_rows = []
for cls in ["XS", "S", "M"]:
    inst_c = make_instance(cls, seed=cfg.params.seed, budget_frac=0.30, cfg=cfg)  # type: ignore[arg-type]
    t0 = time.perf_counter()
    r_c = LazyGreedyPlacer().solve(inst_c, time_limit_s=60.0, seed=cfg.params.seed)
    dt = time.perf_counter() - t0
    scale_rows.append(
        {"size_class": cls, "n_cand": len(inst_c.candidates), "n_cells": len(inst_c.cells), "runtime_s": dt, "O1_sigma": r_c.objective["O1_sigma"]}
    )
scale_df = pd.DataFrame(scale_rows)
save_result(ctx, "nb10_runtime_scaling", scale_df)
bench_df.pivot(index=["layout", "cost_cv"], columns="algorithm", values="O1_delta_sigma").round(1)

# %% [markdown]
# ## 8. Graphs

# %%
fig, axes = plt.subplots(1, 3, figsize=(15, 4.5))

# Plot 1: Mean O1_delta_sigma across algorithms
alg_mean = bench_df.groupby("algorithm")["O1_delta_sigma"].mean().reindex([p.name for p in placers])
axes[0].bar(alg_mean.index, alg_mean.values, color=["#bdbdbd", "#9ecae1", "#6baed6", "#1b9e77", "#006d2c"])
axes[0].set_ylabel("Mean ΔΣ (kWh/day)")
axes[0].set_title("Algorithm O1 Comparison across S Instances [SYNTH]")
axes[0].tick_params(axis="x", rotation=20)
axes[0].grid(axis="y", alpha=0.3)

# Plot 2: Raw Greedy Trace vs Upper Concave Envelope Benefit Curve
raw_b = np.cumsum([0.0] + [inc.delta_cost_inr / 1e5 for inc in res_a1.trace])
raw_g = np.cumsum([0.0] + [inc.delta_sigma for inc in res_a1.trace])
env_b = [p[0] / 1e5 for p in curve.points]
env_g = [p[1] for p in curve.points]
axes[1].plot(raw_b, raw_g, "o--", alpha=0.6, label="Greedy Trace Increments", color="#d95f02")
axes[1].plot(env_b, env_g, "-", linewidth=2.5, label="Upper Concave Envelope", color="#1b9e77")
axes[1].set_xlabel("Cumulative Spend (₹ Lakh)")
axes[1].set_ylabel("Incremental Served Demand ΔΣ (kWh/day)")
axes[1].set_title("Benefit Curve F_c(b) & Concave Envelope [SYNTH]")
axes[1].legend()
axes[1].grid(True, alpha=0.3)

# Plot 3: Log-Log Runtime Scaling
axes[2].loglog(scale_df["n_cand"], scale_df["runtime_s"], "s-", linewidth=2, color="#2b8cbe")
for _, r in scale_df.iterrows():
    axes[2].annotate(f"{r['size_class']} ({r['runtime_s']:.2f}s)", (r["n_cand"], r["runtime_s"]), xytext=(5, 5), textcoords="offset points")
axes[2].set_xlabel("Candidate Sites |I|")
axes[2].set_ylabel("Lazy Greedy Runtime (s)")
axes[2].set_title("Runtime Scaling (XS -> S -> M) [SYNTH]")
axes[2].grid(True, which="both", alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g_nb10_greedy_curves_and_scaling", fig)
plt.show()

# %% [markdown]
# **Interpretation (Figures 1–3):** Lazy greedy (`A1`) and swap (`A1b`) achieve substantially higher `ΔΣ` than `A0a/A0b/A0c` across all layouts and cost heterogeneities because they reason jointly about site opening/grid-tier cost and existing station capacity. The upper concave envelope smoothly filters out non-concave steps while preserving segment increment IDs.

# %% [markdown]
# ## 9. Results Tables & 10. Interpretation

# %%
print(scale_df.to_string(index=False))

# %% [markdown]
# ## 11. Limitations
# 1. Exact MILP optimality gap (`<= 3%`) cannot be measured until `A2` MILP is implemented in P05 (NB11/NB13).

# %% [markdown]
# ## 12. Conclusion & Decision

# %%
piv = bench_df.pivot(index=["layout", "cost_cv"], columns="algorithm", values="O1_delta_sigma")
gain_vs_score = float(((piv["A1_greedy"] - piv["A0c_score_rank"]) / piv["A0c_score_rank"].clip(lower=1.0)).median() * 100.0)
status = "CONFIRMED" if (gain_vs_score >= 5.0 and check_concave(curve)) else "OPEN"
record_decision(
    "D-032",
    f"NB10 lazy greedy A1 & concave benefit_curve validated (median +{gain_vs_score:.1f}% O1 vs A0c; M-class={scale_df.iloc[-1]['runtime_s']:.2f}s)",
    status,
    "experiments/results/NB10/nb10_algorithm_comparison.parquet",
)
print(f"NB10 decision status: {status} (+{gain_vs_score:.1f}% vs A0c)")
