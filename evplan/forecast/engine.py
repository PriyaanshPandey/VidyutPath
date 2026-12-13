"""Bridge EDA/PCA EV Forecasting artifacts (2014-2035) into the Urja-X evplan planner."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

import geopandas as gpd
import numpy as np
import pandas as pd

from evplan.config.models import RunConfig
from evplan.data import DatasetBundle, match_admin_names
from evplan.demand import (
    aggregate_demand_by_group,
    linear_unit_capacity,
    public_energy_demand,
    station_effective_supply,
)
from evplan.exceptions import DataValidationError

ForecastPathway = Literal["conservative", "base", "optimistic"]


@dataclass
class ForecastBundle:
    """Loaded time-series EV forecast artifacts from `forecast_engine/artifacts`."""

    forecasts_state: pd.DataFrame
    history_state: pd.DataFrame
    state_metrics: pd.DataFrame
    district_shares: pd.DataFrame
    leaderboard: pd.DataFrame
    geo_coverage: pd.DataFrame
    national_summary: dict[str, Any]
    best_params: dict[str, Any]


def load_forecast_bundle(cfg: RunConfig, *, root_dir: Path | None = None) -> ForecastBundle:
    """Load precomputed state/national EV growth forecasts (`2014-2035`)."""
    repo_root = root_dir or Path(__file__).resolve().parents[2]
    art_dir = Path(cfg.data_sources.forecast_artifacts_dir)
    if not art_dir.is_absolute():
        art_dir = repo_root / art_dir
    if not (art_dir / "forecasts_state.parquet").exists():
        raise DataValidationError(
            "Missing forecast artifacts directory",
            details={"expected_dir": str(art_dir)},
        )

    fc = pd.read_parquet(art_dir / "forecasts_state.parquet")
    fc["month"] = pd.to_datetime(fc["month"])
    fc["year"] = fc["month"].dt.year.astype(int)

    hist = pd.read_parquet(art_dir / "history_state.parquet")
    hist["month"] = pd.to_datetime(hist["month"])
    hist["year"] = hist["month"].dt.year.astype(int)

    sm = pd.read_csv(art_dir / "state_metrics.csv")
    ds_path = art_dir / "district_shares.parquet"
    ds = pd.read_parquet(ds_path) if ds_path.exists() else pd.DataFrame()
    lb_path = art_dir / "leaderboard.csv"
    lb = pd.read_csv(lb_path) if lb_path.exists() else pd.DataFrame()
    geo_path = art_dir / "geo_coverage.csv"
    geo = pd.read_csv(geo_path) if geo_path.exists() else pd.DataFrame()
    nat_sum = json.loads((art_dir / "national_summary.json").read_text(encoding="utf-8"))
    bp_path = art_dir / "best_params.json"
    bp = json.loads(bp_path.read_text(encoding="utf-8")) if bp_path.exists() else {}

    return ForecastBundle(
        forecasts_state=fc,
        history_state=hist,
        state_metrics=sm,
        district_shares=ds,
        leaderboard=lb,
        geo_coverage=geo,
        national_summary=nat_sum,
        best_params=bp,
    )


def map_forecast_states_to_adm1(
    forecast_states: list[str],
    boundaries: gpd.GeoDataFrame,
) -> dict[str, tuple[str, str]]:
    """Map forecast state names -> `(state_code, state_name)` in `boundaries` without hardcoding."""
    adm_st = boundaries
    if "level" in adm_st.columns and bool(adm_st["level"].isin(["state", "ADM1"]).any()):
        adm_st = adm_st[adm_st["level"].isin(["state", "ADM1"])]
    code_col = "code" if "code" in adm_st.columns else "state_code"
    name_col = "name" if "name" in adm_st.columns else "state_name"

    name_to_code = dict(
        zip(adm_st[name_col].astype(str), adm_st[code_col].astype(str), strict=False)
    )
    matched = match_admin_names(
        [s for s in forecast_states if s != "All India"],
        sorted(name_to_code.keys()),
    )
    out: dict[str, tuple[str, str]] = {}
    for fc_name, adm_name in matched.items():
        if adm_name and adm_name in name_to_code:
            out[fc_name] = (name_to_code[adm_name], adm_name)
    return out


def state_growth_multipliers(
    fc_bundle: ForecastBundle,
    boundaries: gpd.GeoDataFrame,
    *,
    target_year: int = 2026,
    pathway: ForecastPathway = "base",
    present_evs_by_state: dict[str, float] | None = None,
) -> dict[str, float]:
    """Compute per-ADM1 `state_code` stock growth factor relative to present stock."""
    adm_st = boundaries
    if "level" in adm_st.columns and bool(adm_st["level"].isin(["state", "ADM1"]).any()):
        adm_st = adm_st[adm_st["level"].isin(["state", "ADM1"])]
    code_col = "code" if "code" in adm_st.columns else "state_code"
    all_codes = adm_st[code_col].astype(str).unique().tolist()
    if int(target_year) <= 2026:
        return dict.fromkeys(all_codes, 1.0)

    fc = fc_bundle.forecasts_state
    hist = fc_bundle.history_state
    stock_col = f"stock_{pathway}"
    if stock_col not in fc.columns:
        stock_col = "stock_base"

    base_stock = hist.sort_values("month").groupby("state")["stock"].last().to_dict()
    yr_fc = fc[fc["year"] == int(target_year)]
    if yr_fc.empty:
        max_yr = int(fc["year"].max())
        yr_fc = fc[fc["year"] == max_yr]
    tgt_stock = yr_fc.sort_values("month").groupby("state")[stock_col].last().to_dict()

    fc_to_adm = map_forecast_states_to_adm1(
        sorted(fc["state"].astype(str).unique().tolist()), boundaries
    )
    mults: dict[str, float] = dict.fromkeys(all_codes, 1.0)
    nat_base = max(1.0, float(base_stock.get("All India", 1.0)))
    nat_tgt = float(tgt_stock.get("All India", nat_base))
    nat_mult = max(1.0, nat_tgt / nat_base)

    pres_map = present_evs_by_state or {}
    for fc_name, (sc, _) in fc_to_adm.items():
        b_val = float(base_stock.get(fc_name, 0.0))
        # Guard late-onboarding states (e.g. Tier D Telangana with 1 monthly row) using observed VAHAN stock
        denom = max(b_val, float(pres_map.get(sc, 0.0)))
        t_val = float(tgt_stock.get(fc_name, 0.0))
        mults[sc] = max(1.0, t_val / denom) if denom > 0.0 and t_val > 0.0 else nat_mult
    return mults


def predict_charger_needs(
    bundle: DatasetBundle,
    fc_bundle: ForecastBundle,
    cfg: RunConfig,
    *,
    target_year: int = 2030,
    pathway: ForecastPathway = "base",
) -> pd.DataFrame:
    """Predict EV fleet, daily energy demand, deficit, and AC/DC chargers needed per state."""
    dem = public_energy_demand(bundle.ev_registrations, cfg)
    dem_st = dem.groupby("state_code", as_index=False).agg(
        present_active_evs=("active_evs", "sum"),
        present_demand_kwh_day=("public_demand_kwh_day", "sum"),
    )
    pres_evs_map = dict(
        zip(
            dem_st["state_code"].astype(str),
            dem_st["present_active_evs"].astype(float),
            strict=False,
        )
    )
    mults = state_growth_multipliers(
        fc_bundle,
        bundle.admin_boundaries,
        target_year=target_year,
        pathway=pathway,
        present_evs_by_state=pres_evs_map,
    )
    dem_grp = (
        aggregate_demand_by_group(dem, region_col="state_code")
        .pivot(index="state_code", columns="group", values="demand_kwh_day")
        .fillna(0.0)
        .reset_index()
    )
    sup = station_effective_supply(bundle.charging_stations, bundle.charger_units, cfg)
    sup_st = (
        sup.groupby("state_code", as_index=False).agg(
            existing_stations=("station_id", "count"),
            existing_supply_kwh_day=("effective_supply_kwh_day", "sum"),
        )
        if not sup.empty
        else pd.DataFrame(columns=["state_code", "existing_stations", "existing_supply_kwh_day"])
    )

    adm_st = bundle.admin_boundaries
    if "level" in adm_st.columns and bool(adm_st["level"].isin(["state", "ADM1"]).any()):
        adm_st = adm_st[adm_st["level"].isin(["state", "ADM1"])]
    st_meta = (
        adm_st[["code", "name"]]
        .drop_duplicates("code")
        .rename(columns={"code": "state_code", "name": "state_name"})
    )

    fc_states = sorted(fc_bundle.forecasts_state["state"].astype(str).unique().tolist())
    fc_map = map_forecast_states_to_adm1(fc_states, bundle.admin_boundaries)
    code_to_fc = {sc: fc_n for fc_n, (sc, _) in fc_map.items()}
    metrics_by_fc = fc_bundle.state_metrics.set_index("state").to_dict(orient="index")

    merged = (
        st_meta.merge(dem_st, on="state_code", how="left")
        .merge(dem_grp, on="state_code", how="left")
        .merge(sup_st, on="state_code", how="left")
        .fillna(0.0)
    )

    cap_ac = max(1.0, linear_unit_capacity("AC_7_4", cfg))
    cap_dc = max(1.0, linear_unit_capacity("DC_60", cfg))
    pow_ac = float(cfg.charger_types.charger_types["AC_7_4"].power_kw)
    pow_dc = float(cfg.charger_types.charger_types["DC_60"].power_kw)

    rows: list[dict[str, Any]] = []
    for r in merged.itertuples(index=False):
        sc = str(r.state_code)
        m = float(mults.get(sc, 1.0))
        pres_evs = float(r.present_active_evs)
        proj_evs = pres_evs * m
        pres_dem = float(r.present_demand_kwh_day)
        proj_dem = pres_dem * m
        ex_sup = float(r.existing_supply_kwh_day)
        deficit = max(0.0, proj_dem - ex_sup)

        lev_d = float(getattr(r, "LEV", 0.0))
        lmv_d = float(getattr(r, "LMV", 0.0))
        hd_d = float(getattr(r, "HD", 0.0))
        tot_g = max(1e-6, lev_d + lmv_d + hd_d)
        ac_share = lev_d / tot_g
        dc_share = (lmv_d + hd_d) / tot_g

        req_ac = int(math.ceil((deficit * ac_share) / cap_ac))
        req_dc = int(math.ceil((deficit * dc_share) / cap_dc))
        req_mw = (req_ac * pow_ac + req_dc * pow_dc) / 1000.0

        fc_name = code_to_fc.get(sc, "")
        m_info = metrics_by_fc.get(fc_name, {})

        rows.append(
            {
                "state_code": sc,
                "state_name": str(r.state_name),
                "target_year": int(target_year),
                "pathway": pathway,
                "growth_multiplier": round(m, 3),
                "present_active_evs": int(round(pres_evs)),
                "projected_active_evs": int(round(proj_evs)),
                "present_demand_kwh_day": round(pres_dem, 1),
                "projected_demand_kwh_day": round(proj_dem, 1),
                "existing_stations": int(r.existing_stations),
                "existing_supply_kwh_day": round(ex_sup, 1),
                "projected_deficit_kwh_day": round(deficit, 1),
                "needed_ac_units": req_ac,
                "needed_dc_fast_units": req_dc,
                "needed_total_chargers": req_ac + req_dc,
                "needed_power_mw": round(req_mw, 2),
                "forecast_model": str(m_info.get("model", "Ensemble")),
                "forecast_tier": str(m_info.get("tier", "Tier A")),
                "confidence": str(m_info.get("confidence", "Medium")),
                "backtest_wmape_pct": float(m_info.get("backtest_wMAPE_%", 0.0)),
                "provenance": "OBS" if int(target_year) <= 2026 else "FCST/MODEL",
            }
        )
    return (
        pd.DataFrame(rows)
        .sort_values("projected_deficit_kwh_day", ascending=False)
        .reset_index(drop=True)
    )


def state_forecast_series(
    fc_bundle: ForecastBundle,
    state_name: str = "All India",
    *,
    target_year: int = 2030,
    pathway: ForecastPathway = "base",
) -> dict[str, Any]:
    """Return full monthly history+forecast series, annual summary, KPIs & district shares."""
    hist = fc_bundle.history_state
    fc = fc_bundle.forecasts_state
    sm = fc_bundle.state_metrics

    h_st = hist[hist["state"] == state_name].sort_values("month").copy()
    f_st = fc[fc["state"] == state_name].sort_values("month").copy()
    if h_st.empty or f_st.empty:
        raise DataValidationError(
            f"Forecast entity '{state_name}' not found",
            details={"state": state_name},
        )

    flow_col = f"flow_{pathway}" if f"flow_{pathway}" in f_st.columns else "flow_base"
    stock_col = f"stock_{pathway}" if f"stock_{pathway}" in f_st.columns else "stock_base"

    # Build annual summary across 2014..2035
    h_part = pd.DataFrame(
        {
            "year": h_st["year"],
            "flow": h_st["flow"].astype(float),
            "stock": h_st["stock"].astype(float),
            "is_fc": False,
        }
    )
    f_part = pd.DataFrame(
        {
            "year": f_st["year"],
            "flow": f_st[flow_col].astype(float),
            "stock": f_st[stock_col].astype(float),
            "is_fc": True,
        }
    )
    ann = (
        pd.concat([h_part, f_part], ignore_index=True)
        .groupby("year", as_index=False)
        .agg(
            annual_registrations=("flow", "sum"),
            end_of_year_stock=("stock", "max"),
            months_count=("year", "count"),
            forecast_months=("is_fc", "sum"),
        )
        .sort_values("year")
    )
    ann["yoy_flow_pct"] = ann["annual_registrations"].pct_change() * 100.0
    ann["type"] = np.where(
        ann["forecast_months"] == ann["months_count"],
        "Forecast",
        np.where(ann["forecast_months"] > 0, "Partial + Forecast", "Actual"),
    )

    nat_h = hist[hist["state"] == "All India"][["year", "flow"]].copy()
    nat_f = fc[fc["state"] == "All India"][["year", flow_col]].rename(columns={flow_col: "flow"})
    nat_ann = pd.concat([nat_h, nat_f], ignore_index=True).groupby("year")["flow"].sum()
    ann["share_of_india_pct"] = [
        float(r.annual_registrations / nat_ann.get(int(r.year), 1.0) * 100.0)
        if nat_ann.get(int(r.year), 0.0) > 0.0
        else 0.0
        for r in ann.itertuples(index=False)
    ]

    sel_rows = ann[ann["year"] == int(target_year)]
    sel_row = ann.iloc[-1] if sel_rows.empty else sel_rows.iloc[0]

    last_actual_stock = float(h_st["stock"].iloc[-1])
    last_full_yr = int(h_st["year"].max()) - (1 if int(h_st["month"].dt.month.iloc[-1]) < 12 else 0)
    base_full = ann[ann["year"] == last_full_yr]
    cagr_pct = 0.0
    if (
        not base_full.empty
        and float(base_full["end_of_year_stock"].iloc[0]) > 0.0
        and int(target_year) > last_full_yr
    ):
        base_s = float(base_full["end_of_year_stock"].iloc[0])
        cagr_pct = (
            (float(sel_row["end_of_year_stock"]) / base_s)
            ** (1.0 / (int(target_year) - last_full_yr))
            - 1.0
        ) * 100.0

    # Rank across 36 states
    yr_dec = pd.Timestamp(f"{int(target_year)}-12-01")
    rk_df = (
        fc[(fc["state"] != "All India") & (fc["month"] == yr_dec)]
        .sort_values(stock_col, ascending=False)
        .reset_index(drop=True)
    )
    rank_idx = (
        rk_df.index[rk_df["state"] == state_name].tolist() if state_name != "All India" else []
    )

    m_row = sm[sm["state"] == state_name]
    meta = m_row.iloc[0].to_dict() if not m_row.empty else {}

    # District shares inside state
    ds = fc_bundle.district_shares
    dist_rows: list[dict[str, Any]] = []
    if not ds.empty and state_name != "All India":
        sub_d = ds[ds["state"] == state_name].sort_values("district_share", ascending=False)
        tgt_stock = float(sel_row["end_of_year_stock"])
        tgt_flow = float(sel_row["annual_registrations"])
        for drow in sub_d.head(30).itertuples(index=False):
            sh = float(drow.district_share)
            dist_rows.append(
                {
                    "district": str(drow.district),
                    "district_share_pct": round(sh * 100.0, 2),
                    "projected_stock": int(round(tgt_stock * sh)),
                    "projected_annual_flow": int(round(tgt_flow * sh)),
                    "recent_3y_actual": int(drow.recent_3y),
                }
            )

    # Stock quantile bands derived cleanly from cumulative flow bounds (matching forecast_engine/app.py)
    fc_series = [
        {
            "month": m.strftime("%Y-%m-%d"),
            "flow": float(fv),
            "stock": float(sv),
            "flow_conservative": float(fc_c),
            "flow_base": float(fc_b),
            "flow_optimistic": float(fc_o),
            "stock_conservative": float(sc_c),
            "stock_base": float(sc_b),
            "stock_optimistic": float(sc_o),
            "flow_p10": float(p10),
            "flow_p90": float(p90),
            "flow_p2_5": float(p25),
            "flow_p97_5": float(p975),
            "stock_p10": float(sp10),
            "stock_p90": float(sp90),
            "stock_p2_5": float(sp25),
            "stock_p97_5": float(sp975),
        }
        for m, fv, sv, fc_c, fc_b, fc_o, sc_c, sc_b, sc_o, p10, p90, p25, p975, sp10, sp90, sp25, sp975 in zip(
            f_st["month"],
            f_st[flow_col],
            f_st[stock_col],
            f_st["flow_conservative"],
            f_st["flow_base"],
            f_st["flow_optimistic"],
            f_st["stock_conservative"],
            f_st["stock_base"],
            f_st["stock_optimistic"],
            f_st["p10"],
            f_st["p90"],
            f_st["p2_5"],
            f_st["p97_5"],
            last_actual_stock + f_st["p10"].cumsum(),
            last_actual_stock + f_st["p90"].cumsum(),
            last_actual_stock + f_st["p2_5"].cumsum(),
            last_actual_stock + f_st["p97_5"].cumsum(),
            strict=True,
        )
    ]

    hist_series = [
        {
            "month": m.strftime("%Y-%m-%d"),
            "flow": float(fv),
            "stock": float(sv),
            "ev_2w": float(w2),
            "ev_3w": float(w3),
            "ev_4w": float(w4),
            "ev_bus": float(wb),
        }
        for m, fv, sv, w2, w3, w4, wb in zip(
            h_st["month"],
            h_st["flow"],
            h_st["stock"],
            h_st["ev_2w"],
            h_st["ev_3w"],
            h_st["ev_4w"],
            h_st["ev_bus"],
            strict=True,
        )
    ]

    return {
        "state": state_name,
        "target_year": int(target_year),
        "pathway": pathway,
        "kpis": {
            "last_actual_month": h_st["month"].max().strftime("%Y-%m"),
            "last_actual_stock": int(round(last_actual_stock)),
            "target_stock": int(round(float(sel_row["end_of_year_stock"]))),
            "incremental_stock": int(
                round(float(sel_row["end_of_year_stock"]) - last_actual_stock)
            ),
            "target_annual_flow": int(round(float(sel_row["annual_registrations"]))),
            "yoy_flow_pct": round(float(sel_row["yoy_flow_pct"]), 2)
            if pd.notna(sel_row["yoy_flow_pct"])
            else 0.0,
            "stock_cagr_pct": round(float(cagr_pct), 2),
            "share_of_india_pct": round(float(sel_row["share_of_india_pct"]), 2),
            "rank_by_stock": (rank_idx[0] + 1) if rank_idx else None,
            "total_states": len(rk_df),
            "model": str(meta.get("model", "")),
            "tier": str(meta.get("tier", "")),
            "confidence": str(meta.get("confidence", "")),
            "backtest_wmape_pct": float(meta.get("backtest_wMAPE_%", 0.0)),
            "n_points": int(meta.get("n_points", len(h_st))),
        },
        "history": hist_series,
        "forecast": fc_series,
        "annual_table": cast(
            list[dict[str, Any]], ann.fillna(0.0).round(2).to_dict(orient="records")
        ),
        "districts": dist_rows,
    }
