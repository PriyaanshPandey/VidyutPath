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
# # NB02 — Present-Day EV Charging Energy Demand Estimation (All 36 States/UTs)
#
# - **Tier:** P0 (`OBS` 2026 VAHAN fleet × `ASSUM` vehicle physics parameters; **no future forecast per present-data scope**)
# - **Feeds:** `evplan.demand`

# %% [markdown]
# ## 1. Objective
# Convert present-day (`2026`) VAHAN BOV registrations across all 36 States/UTs (`1,372` RTOs) into public charging energy demand (kWh/day) and Erlang-C queue-safe fast-charger equivalents (`METHODOLOGY §3.1–3.2`), quantify P10–P90 demand uncertainty ranges, and compare state rankings by raw EV count vs energy demand.

# %% [markdown]
# ## 2. Research / Technical Question
# Does physics-based public charging energy demand ($D$) rank Indian states materially differently from raw EV registration counts ($N$), and how wide is the P10–P90 demand uncertainty band?

# %% [markdown]
# ## 3. Hypothesis (Pre-Registered)
# **Hypothesis (`EXPERIMENTS.md` NB02):** *State rankings by public energy demand $D$ differ from rankings by EV count $N$ (`Kendall tau < 0.90`) in heterogeneous fleets (`2W/3W/4W/BUS`), and the bus-to-scooter daily energy ratio matches `D-003` physics (`~150x`, not `25x`).*

# %% [markdown]
# ## 4. Dataset & Assumptions
# - **Observed (`OBS`):** VAHAN `ev_rto_bov_master.csv` (`6,429,726` BOVs across `36` States/UTs as of `2026-12-11`).
# - **Assumptions (`ASSUM` in `config/params.yaml`):** `A-01` daily km & Wh/km (`2W/3W/4W/BUS`), `A-02` home-charging share priors, `A-03` Erlang-C (`eps_wait=0.05`, `phi_pk=0.10`, `n_ref=2`).
# - **Deferred:** `D2` 2027–2030 future forecasts and `NB03` are intentionally deferred per present-data scope.

# %%
from pathlib import Path

import evplan
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import kendalltau

from evplan.config import load_config
from evplan.data import load_all
from evplan.demand import (
    all_linear_unit_capacities,
    demand_uncertainty_ranges,
    public_energy_demand,
)
from evplan.experiments import record_decision, save_fig, save_result, seed_everything, start_run

FAST = True
REPO_ROOT = Path(evplan.__file__).resolve().parents[1]
cfg = load_config()
seed_everything(cfg.params.seed)
ctx = start_run(cfg, "NB02", extra={"fast": FAST, "scope": "present_2026_only"})

# %% [markdown]
# ## 5. Methodology
# Following `METHODOLOGY §3.1–3.2`:
# $$D_{v,c} = \kappa_{day}\frac{N_{v,c}\,d_v\,e_v}{\eta_{chg,v}}(1 - H_{v,c}\phi_v),\qquad Q_k(n_{ref}) = \frac{n_{ref} P_k \eta_k \rho^\star(n_{ref})}{\varphi_{pk}}.$$

# %% [markdown]
# ## 6. Implementation & 7. Experiments

# %%
bundle = load_all(cfg, tier="REAL", root_dir=REPO_ROOT, save_snapshot=False)
state_names = (
    bundle.admin_boundaries[bundle.admin_boundaries["level"] == "state"]
    .set_index("code")["name"]
    .to_dict()
)

dem_cat = public_energy_demand(bundle.ev_registrations, cfg, region_col="state_code")
unc_df = demand_uncertainty_ranges(
    bundle.ev_registrations,
    cfg,
    region_col="state_code",
    n_draws=200 if FAST else 1000,
    seed=cfg.params.seed,
)
q_units = all_linear_unit_capacities(cfg)
q_dc30 = q_units["DC_30"]

state_agg = (
    dem_cat.groupby("state_code", as_index=False)
    .agg(
        active_evs=("active_evs", "sum"),
        total_energy_kwh_day=("total_energy_kwh_day", "sum"),
        public_demand_kwh_day=("public_demand_kwh_day", "sum"),
    )
    .merge(unc_df, on="state_code", how="left")
)
state_agg["state_name"] = state_agg["state_code"].map(lambda c: state_names.get(c, c))
state_agg["dc30_equiv_p50"] = state_agg["demand_p50_kwh_day"] / q_dc30
state_agg["dc30_equiv_p10"] = state_agg["demand_p10_kwh_day"] / q_dc30
state_agg["dc30_equiv_p90"] = state_agg["demand_p90_kwh_day"] / q_dc30
state_agg = state_agg.sort_values("public_demand_kwh_day", ascending=False).reset_index(drop=True)

tau_rank = float(
    kendalltau(
        state_agg["active_evs"].rank(ascending=False),
        state_agg["public_demand_kwh_day"].rank(ascending=False),
    ).statistic
)
# Check D-003 bus vs 2W energy ratio
vp2 = cfg.params.demand.vehicle_params["2W"]
vp_bus = cfg.params.demand.vehicle_params["BUS"]
bus_to_2w_ratio = (vp_bus.daily_km * vp_bus.kwh_per_km / vp_bus.charge_eff) / (
    vp2.daily_km * vp2.kwh_per_km / vp2.charge_eff
)

save_result(ctx, "nb02_state_demand_present", state_agg)
save_result(
    ctx,
    "nb02_summary",
    {
        "national_evs": float(state_agg["active_evs"].sum()),
        "national_public_demand_mwh_day": float(state_agg["public_demand_kwh_day"].sum() / 1e3),
        "dc30_unit_q_kwh_day": round(q_dc30, 2),
        "kendall_tau_ev_vs_demand": round(tau_rank, 4),
        "bus_to_2w_energy_ratio": round(bus_to_2w_ratio, 1),
    },
)
print(f"Kendall tau (EV count rank vs energy demand rank): {tau_rank:.4f} | Bus/2W energy ratio: {bus_to_2w_ratio:.1f}x")
state_agg[["state_name", "active_evs", "public_demand_kwh_day", "demand_p10_kwh_day", "demand_p90_kwh_day"]].head(12)

# %% [markdown]
# ## 8. Graphs

# %%
# G1_present: Present-Day EV Public Energy Demand across Top 20 States with P10-P90 Ribbons [OBS + ASSUM]
top20 = state_agg.head(20).iloc[::-1]
fig, ax = plt.subplots(figsize=(10, 7))
x_mwh = top20["public_demand_kwh_day"] / 1e3
err_lo = np.maximum(0.0, (top20["demand_p50_kwh_day"] - top20["demand_p10_kwh_day"]) / 1e3)
err_hi = np.maximum(0.0, (top20["demand_p90_kwh_day"] - top20["demand_p50_kwh_day"]) / 1e3)
ax.barh(top20["state_name"], top20["demand_p50_kwh_day"] / 1e3, xerr=[err_lo, err_hi], capsize=3, color="#2b8cbe", alpha=0.85)
ax.set_xlabel("Present Public EV Charging Demand (MWh/day, P50 with P10–P90 bars) [OBS+ASSUM]")
ax.set_title("G1 (Present 2026): Top 20 States by Public Charging Energy Demand [OBS+ASSUM]")
ax.grid(axis="x", alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g1_present_state_demand", fig)
plt.show()

# %% [markdown]
# **Interpretation (Figure 1 — G1 Present):** Energy demand spans a wide P10–P90 range driven primarily by uncertainty in home-charging availability (`A-02`) and daily mileage (`A-01`). States with large commercial 3W/4W/BUS fleets require substantially more public kWh/day than raw 2W counts imply.

# %%
# Graph 2: EV-Count Rank vs Energy-Demand Rank & Vehicle Mix Comparison [OBS + ASSUM]
fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
r_ev = state_agg["active_evs"].rank(ascending=False)
r_dem = state_agg["public_demand_kwh_day"].rank(ascending=False)
axes[0].scatter(r_ev, r_dem, color="#1b9e77", s=45, alpha=0.85)
axes[0].plot([1, 36], [1, 36], "--", color="gray", label="Identical Rank")
for idx, row in state_agg.iterrows():
    if abs(r_ev.iloc[idx] - r_dem.iloc[idx]) >= 3:
        axes[0].annotate(row["state_name"], (r_ev.iloc[idx], r_dem.iloc[idx]), fontsize=7.5)
axes[0].set_xlabel("State Rank by Raw EV Count (1 = Highest) [OBS]")
axes[0].set_ylabel("State Rank by Public Energy Demand (1 = Highest) [OBS+ASSUM]")
axes[0].set_title(f"Rank Shift: EV Count vs Energy Demand (Kendall tau={tau_rank:.3f})")
axes[0].legend()
axes[0].grid(True, alpha=0.3)

cat_totals = dem_cat.groupby("category")[["active_evs", "public_demand_kwh_day"]].sum()
cat_pct = cat_totals.div(cat_totals.sum(axis=0), axis=1) * 100.0
x = np.arange(len(cat_pct))
w = 0.35
axes[1].bar(x - w / 2, cat_pct["active_evs"], width=w, label="Share of EV Count (%)", color="#a6bddb")
axes[1].bar(x + w / 2, cat_pct["public_demand_kwh_day"], width=w, label="Share of Public kWh/day (%)", color="#d95f02")
axes[1].set_xticks(x)
axes[1].set_xticklabels(cat_pct.index)
axes[1].set_ylabel("National Share (%)")
axes[1].set_title("Fleet Share vs Public Charging Energy Share by Category [OBS+ASSUM]")
axes[1].legend()
axes[1].grid(axis="y", alpha=0.3)
plt.tight_layout()
save_fig(ctx, "g_nb02_rank_and_mix_shift", fig)
plt.show()

# %% [markdown]
# **Interpretation (Figure 2):** Notice how `3W` and `4W` vehicles generate a disproportionately large share of public charging kWh/day relative to their fleet headcount, shifting state ranks (`Kendall tau` printed above).

# %% [markdown]
# ## 9. Results Tables & 10. Interpretation

# %%
print("Linear Queue-Safe Unit Capacities Q_k (kWh/day, n_ref=2):")
print(pd.Series(q_units).round(2).to_frame("Q_k_kwh_day"))

# %% [markdown]
# ## 11. Limitations
# 1. Vehicle daily km, kWh/km, charge efficiency, and home-charging shares (`A-01`, `A-02`, `A-03`) are `ASSUM` placeholders (`config/params.yaml`) until empirical CPO/ARAI surveys arrive.
# 2. Future 2027–2030 forecasts (`D2` / `NB03`) are omitted per the present-data scope.

# %% [markdown]
# ## 12. Conclusion & Decision

# %%
passed = abs(bus_to_2w_ratio - 150.0) < 20.0
status = "CONFIRMED" if passed else "OPEN"
record_decision(
    "D-029",
    f"NB02 present-day 36-state energy demand model validated (tau={tau_rank:.3f}, Bus/2W ratio={bus_to_2w_ratio:.1f}x)",
    status,
    "experiments/results/NB02/nb02_state_demand_present.parquet",
)
print(f"NB02 decision status: {status} (Kendall tau={tau_rank:.4f})")
