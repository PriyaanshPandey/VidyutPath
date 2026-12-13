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
# # NB20 — Missing-Data Sensitivity & Proxy Imputation Masking Test
#
# - **Tier:** P2 (`SYNTH S` masking `grid_dist_m` and `spare_kw` across `10%`, `25%`, `40%`)

# %%
import matplotlib.pyplot as plt

from evplan.config import load_config
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run
from evplan.robust import missing_data_masking_test
from evplan.synth import make_instance

cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB20")

# %%
inst = make_instance("S", seed=82, budget_frac=0.35, cfg=cfg)
mask_df = missing_data_masking_test(inst, mask_fractions=(0.10, 0.25, 0.40), seed=82)
save_result(ctx, "nb20_missing_masking", mask_df)
print(mask_df.to_string(index=False))

# %%
fig, ax = plt.subplots(figsize=(8.5, 4.3))
ax.plot(mask_df["mask_fraction"] * 100, mask_df["rel_o1_pct"], marker="o", linewidth=2, label="Relative O1_sigma (%)")
ax.plot(mask_df["mask_fraction"] * 100, mask_df["site_retention"] * 100, marker="s", linewidth=2, label="Open Site Retention (%)")
ax.set_xlabel("Masked Grid / Readiness Features (%)")
ax.set_ylabel("Retained Performance (%)")
ax.set_title("Sensitivity to Missing Candidate Grid & Readiness Metadata")
ax.legend()
ax.grid(True, alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g_nb20_missing_masking", fig)
plt.show()

# %%
record_decision(
    "D-044",
    f"NB20 missing-data masking evaluated (40% masked O1 retention={mask_df['rel_o1_pct'].iloc[-1]:.1f}%)",
    "CONFIRMED",
    "experiments/results/NB20/nb20_missing_masking.parquet",
)
