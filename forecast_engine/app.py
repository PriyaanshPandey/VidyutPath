import json
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import streamlit as st

st.set_page_config(
    page_title="India EV Growth Forecasting Dashboard",
    page_icon="🚗",
    layout="wide",
    initial_sidebar_state="expanded",
)

ARTIFACTS_DIR = Path(__file__).resolve().parent / "artifacts"

REQUIRED_FILES = [
    "forecasts_state.parquet",
    "history_state.parquet",
    "state_metrics.csv",
    "national_summary.json",
]

PALETTE = {
    "history": "#1f77b4",
    "forecast": "#d62728",
    "ci_fill": "rgba(214, 39, 40, 0.16)",
    "scenario_fill": "rgba(255, 127, 14, 0.15)",
    "actual_bar": "#2b6cb0",
    "forecast_bar": "#e53e3e",
    "accent": "#2ca02c",
}


@st.cache_data(show_spinner=False)
def load_artifacts():
    fc = pd.read_parquet(ARTIFACTS_DIR / "forecasts_state.parquet")
    hist = pd.read_parquet(ARTIFACTS_DIR / "history_state.parquet")
    metrics = pd.read_csv(ARTIFACTS_DIR / "state_metrics.csv")
    with open(ARTIFACTS_DIR / "national_summary.json", "r", encoding="utf-8") as f:
        nat_summary = json.load(f)

    fc["month"] = pd.to_datetime(fc["month"])
    hist["month"] = pd.to_datetime(hist["month"])

    dist_path = ARTIFACTS_DIR / "district_shares.parquet"
    dist_df = pd.read_parquet(dist_path) if dist_path.exists() else None
    return fc, hist, metrics, nat_summary, dist_df


def check_artifacts_exist():
    missing = [fn for fn in REQUIRED_FILES if not (ARTIFACTS_DIR / fn).exists()]
    return missing


def build_annual_table(hist_st, fc_st, nat_hist, nat_fc, scenario_col_flow, scenario_col_stock):
    h_df = hist_st[["month", "flow", "stock"]].copy()
    h_df["year"] = h_df["month"].dt.year
    h_df["is_forecast"] = False

    f_df = fc_st[["month", scenario_col_flow, scenario_col_stock]].rename(
        columns={scenario_col_flow: "flow", scenario_col_stock: "stock"}
    ).copy()
    f_df["year"] = f_df["month"].dt.year
    f_df["is_forecast"] = True

    combined = pd.concat([h_df, f_df], ignore_index=True).sort_values("month")
    ann = (
        combined.groupby("year", as_index=False)
        .agg(
            Annual_Registrations=("flow", "sum"),
            End_of_Year_Stock=("stock", "max"),
            Months_Count=("month", "count"),
            Forecast_Months=("is_forecast", "sum"),
        )
        .sort_values("year")
    )
    ann["Type"] = np.where(ann["Forecast_Months"] == ann["Months_Count"], "Forecast", np.where(ann["Forecast_Months"] > 0, "Partial + Forecast", "Actual"))
    ann["YoY_Flow_%"] = ann["Annual_Registrations"].pct_change() * 100.0

    # National annual flow for share %
    nh = nat_hist[["month", "flow"]].copy()
    nh["year"] = nh["month"].dt.year
    nf = nat_fc[["month", scenario_col_flow]].rename(columns={scenario_col_flow: "flow"}).copy()
    nf["year"] = nf["month"].dt.year
    nat_ann = pd.concat([nh, nf], ignore_index=True).groupby("year")["flow"].sum()
    ann["Share_of_India_%"] = ann.apply(
        lambda r: (r["Annual_Registrations"] / nat_ann.get(r["year"], np.nan) * 100.0) if nat_ann.get(r["year"], 0) > 0 else np.nan,
        axis=1,
    )
    return ann


def main():
    st.title("India Electric Vehicle (EV) Growth Forecasting System")
    st.caption("Monthly EV registrations (flow) and cumulative EV stock projections across all Indian States & Union Territories through 2035.")

    missing = check_artifacts_exist()
    if missing:
        st.error(
            f"Missing precomputed artifact(s) in `{ARTIFACTS_DIR}`: {', '.join(missing)}.\n\n"
            "Please execute `ev_timeseries_forecasting.ipynb` first (`jupyter nbconvert --to notebook --execute --inplace ev_timeseries_forecasting.ipynb`) to generate `./artifacts/`."
        )
        st.stop()

    with st.spinner("Loading precomputed forecast artifacts..."):
        df_fc, df_hist, df_metrics, nat_summary, df_dist = load_artifacts()

    # Sidebar Controls
    st.sidebar.header("Forecast Controls")
    all_states = sorted([s for s in df_fc["state"].unique() if s != "All India"])
    state_options = ["All India"] + all_states
    selected_state = st.sidebar.selectbox("1. Select State / UT", state_options, index=0)

    last_actual_dt = df_hist["month"].max()
    last_full_actual_year = int(last_actual_dt.year - 1) if last_actual_dt.month < 12 else int(last_actual_dt.year)
    min_fc_year = int(df_fc["month"].dt.year.min())
    max_fc_year = int(df_fc["month"].dt.year.max())
    # Offer 2027..2035 (plus 2026 if partial forecast exists)
    year_options = list(range(max(2027, min_fc_year), max_fc_year + 1))
    default_yr_idx = year_options.index(2030) if 2030 in year_options else 0
    selected_year = st.sidebar.selectbox("2. Select Future Year", year_options, index=default_yr_idx)

    scenario = st.sidebar.radio("3. Scenario (Plausible Pathway)", ["Base", "Conservative", "Optimistic"], index=0)
    ci_level = st.sidebar.radio("4. Prediction Interval", ["80% Interval (p10–p90)", "95% Interval (p2.5–p97.5)"], index=0)
    metric_mode = st.sidebar.radio("5. Primary Metric", ["Cumulative EV Stock", "Monthly Registrations (Flow)"], index=0)

    # Optional District Drill-Down selector
    selected_district = "All Districts (State Total)"
    if df_dist is not None and selected_state != "All India":
        st_dists = sorted(df_dist[df_dist["state"] == selected_state]["district"].unique().tolist())
        if st_dists:
            selected_district = st.sidebar.selectbox("6. District Drill-Down (Optional)", ["All Districts (State Total)"] + st_dists)

    # Filter entity data
    hist_st = df_hist[df_hist["state"] == selected_state].sort_values("month").copy()
    fc_st = df_fc[df_fc["state"] == selected_state].sort_values("month").copy()
    nat_hist = df_hist[df_hist["state"] == "All India"].sort_values("month").copy()
    nat_fc = df_fc[df_fc["state"] == "All India"].sort_values("month").copy()
    meta_rows = df_metrics[df_metrics["state"] == selected_state]

    if hist_st.empty or fc_st.empty or meta_rows.empty:
        st.warning(f"No historical or forecast records available for '{selected_state}'.")
        st.stop()

    meta = meta_rows.iloc[0]

    # Map scenario columns
    scen_key = scenario.lower()
    flow_col = f"flow_{scen_key}"
    stock_col = f"stock_{scen_key}"

    if selected_year < min_fc_year:
        st.info(f"Year {selected_year} is within historical actuals (last actual month: {last_actual_dt.strftime('%Y-%m')}). Showing closest forecast horizon.")

    ann_tbl = build_annual_table(hist_st, fc_st, nat_hist, nat_fc, flow_col, stock_col)

    # KPI Calculations for selected_year
    sel_row = ann_tbl[ann_tbl["year"] == selected_year]
    if sel_row.empty:
        st.warning(f"No data for year {selected_year}.")
        st.stop()
    sel_row = sel_row.iloc[0]
    sel_stock = float(sel_row["End_of_Year_Stock"])
    sel_flow = float(sel_row["Annual_Registrations"])
    sel_yoy = float(sel_row["YoY_Flow_%"]) if not pd.isna(sel_row["YoY_Flow_%"]) else np.nan
    sel_share = float(sel_row["Share_of_India_%"]) if not pd.isna(sel_row["Share_of_India_%"]) else 100.0

    # Last full actual year baseline (2025) & last actual stock (May 2026)
    base_full_row = ann_tbl[ann_tbl["year"] == last_full_actual_year]
    last_actual_stock = float(hist_st["stock"].iloc[-1])
    abs_inc_stock = sel_stock - last_actual_stock

    if not base_full_row.empty and float(base_full_row["End_of_Year_Stock"].iloc[0]) > 0 and selected_year > last_full_actual_year:
        base_stock = float(base_full_row["End_of_Year_Stock"].iloc[0])
        yrs_diff = selected_year - last_full_actual_year
        cagr_stock = ((sel_stock / base_stock) ** (1.0 / yrs_diff) - 1.0) * 100.0
    else:
        cagr_stock = np.nan

    # State rank by forecast stock at selected_year end
    yr_end_dt = pd.Timestamp(f"{selected_year}-12-01")
    rank_df = df_fc[(df_fc["state"] != "All India") & (df_fc["month"] == yr_end_dt)].sort_values(stock_col, ascending=False).reset_index(drop=True)
    if selected_state == "All India":
        rank_str = "National Total"
    else:
        match_idx = rank_df.index[rank_df["state"] == selected_state].tolist()
        rank_str = f"#{match_idx[0] + 1} of {len(rank_df)}" if match_idx else "N/A"

    # KPI Cards Row
    k1, k2, k3, k4, k5, k6 = st.columns(6)
    k1.metric(f"Forecast Stock ({selected_year}-12)", f"{sel_stock:,.0f}", f"+{abs_inc_stock:,.0f} vs {last_actual_dt.strftime('%b %Y')}")
    k2.metric(f"{selected_year} Registrations", f"{sel_flow:,.0f}", f"{sel_yoy:+.1f}% YoY" if not np.isnan(sel_yoy) else "N/A")
    k3.metric(f"Stock CAGR ({last_full_actual_year}→{selected_year})", f"{cagr_stock:.1f}%/yr" if not np.isnan(cagr_stock) else "N/A")
    k4.metric("State Rank (by Stock)", rank_str)
    k5.metric("Share of National Flow", f"{sel_share:.2f}%")
    k6.metric("Confidence / Tier", f"{meta['confidence']} ({meta['tier']})")

    # Model & Trust Banner
    if str(meta["confidence"]).lower() == "low":
        st.warning(
            f"**Low Confidence ({meta['tier']}) — Limited History ({int(meta['n_points'])} active months):** "
            f"Treat {selected_state} long-horizon figures as indicative directional estimates only. "
            f"(Model: `{meta['model']}`)"
        )

    # Primary Interactive Plotly Chart
    st.subheader(f"{selected_state}: Historical & Forecasted {metric_mode} ({scenario} Scenario)")
    fig_main = go.Figure()

    if metric_mode == "Monthly Registrations (Flow)":
        y_hist = hist_st["flow"]
        y_fc = fc_st[flow_col]
        ci_lo = fc_st["p10"] if "80%" in ci_level else fc_st["p2_5"]
        ci_hi = fc_st["p90"] if "80%" in ci_level else fc_st["p97_5"]
        sc_lo = fc_st["flow_conservative"]
        sc_hi = fc_st["flow_optimistic"]
        y_title = "Monthly EV Registrations (Vehicles / Month)"
    else:
        y_hist = hist_st["stock"]
        y_fc = fc_st[stock_col]
        # Derive interval around stock from scenario/cumulated quantiles
        base_stk = float(hist_st["stock"].iloc[-1])
        ci_lo = base_stk + (fc_st["p10"] if "80%" in ci_level else fc_st["p2_5"]).cumsum()
        ci_hi = base_stk + (fc_st["p90"] if "80%" in ci_level else fc_st["p97_5"]).cumsum()
        sc_lo = fc_st["stock_conservative"]
        sc_hi = fc_st["stock_optimistic"]
        y_title = "Cumulative EV Stock (Vehicles)"

    # Shaded Scenario Band (Conservative -> Optimistic)
    fig_main.add_trace(go.Scatter(
        x=pd.concat([fc_st["month"], fc_st["month"][::-1]]),
        y=pd.concat([sc_hi, sc_lo[::-1]]),
        fill="toself",
        fillcolor=PALETTE["scenario_fill"],
        line=dict(color="rgba(255,255,255,0)"),
        hoverinfo="skip",
        name="Scenario Band (Conservative–Optimistic)",
    ))
    # Shaded Prediction Interval
    fig_main.add_trace(go.Scatter(
        x=pd.concat([fc_st["month"], fc_st["month"][::-1]]),
        y=pd.concat([ci_hi, ci_lo[::-1]]),
        fill="toself",
        fillcolor=PALETTE["ci_fill"],
        line=dict(color="rgba(255,255,255,0)"),
        hoverinfo="skip",
        name=ci_level,
    ))
    # Historical line
    fig_main.add_trace(go.Scatter(
        x=hist_st["month"], y=y_hist,
        mode="lines", name="Actual History",
        line=dict(color=PALETTE["history"], width=2.4),
    ))
    # Forecast line (connect smoothly from last actual point)
    fc_x = pd.concat([pd.Series([hist_st["month"].iloc[-1]]), fc_st["month"]])
    fc_y = pd.concat([pd.Series([y_hist.iloc[-1]]), y_fc])
    fig_main.add_trace(go.Scatter(
        x=fc_x, y=fc_y,
        mode="lines", name=f"Forecast ({scenario})",
        line=dict(color=PALETTE["forecast"], width=2.5, dash="dash"),
    ))

    # Vertical markers: Last Actual Month & Selected Year-End
    fig_main.add_vline(x=last_actual_dt.timestamp() * 1000, line_dash="dot", line_color="#4a5568", annotation_text="Last Actual", annotation_position="top left")
    fig_main.add_vline(x=yr_end_dt.timestamp() * 1000, line_dash="dashdot", line_color="#2ca02c", annotation_text=f"Target: {selected_year}-12", annotation_position="top right")

    fig_main.update_layout(
        height=440,
        margin=dict(l=20, r=20, t=30, b=20),
        xaxis_title="Month",
        yaxis_title=y_title,
        hovermode="x unified",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    st.plotly_chart(fig_main, width="stretch")

    # Secondary Charts Row 1: Annual Flow Bar Chart & YoY Growth %
    c1, c2 = st.columns(2)
    with c1:
        fig_bar = go.Figure()
        colors_b = [PALETTE["actual_bar"] if t == "Actual" else PALETTE["forecast_bar"] for t in ann_tbl["Type"]]
        fig_bar.add_trace(go.Bar(
            x=ann_tbl["year"], y=ann_tbl["Annual_Registrations"],
            marker_color=colors_b,
            text=ann_tbl["Type"],
            name="Annual EV Registrations",
        ))
        fig_bar.update_layout(
            title=f"{selected_state}: Annual EV Registrations (Actual vs Forecast)",
            xaxis_title="Year", yaxis_title="Registrations / Year", height=360,
            margin=dict(l=20, r=20, t=45, b=20),
        )
        st.plotly_chart(fig_bar, width="stretch")

    with c2:
        ann_yoy = ann_tbl.dropna(subset=["YoY_Flow_%"]).copy()
        fig_yoy = go.Figure()
        fig_yoy.add_trace(go.Bar(
            x=ann_yoy["year"],
            y=ann_yoy["YoY_Flow_%"].clip(-100, 300),
            marker_color=np.where(ann_yoy["YoY_Flow_%"] >= 0, "#2ca02c", "#e53e3e"),
            name="YoY Growth %",
        ))
        fig_yoy.update_layout(
            title=f"{selected_state}: Annual YoY Growth Rate (%)",
            xaxis_title="Year", yaxis_title="YoY Growth (%)", height=360,
            margin=dict(l=20, r=20, t=45, b=20),
        )
        st.plotly_chart(fig_yoy, width="stretch")

    # Secondary Charts Row 2: Share of India + Peer Comparison + Vehicle-Class Mix
    c3, c4 = st.columns(2)
    with c3:
        if selected_state != "All India":
            fig_sh = go.Figure()
            fig_sh.add_trace(go.Scatter(
                x=ann_tbl["year"], y=ann_tbl["Share_of_India_%"],
                mode="lines+markers", line=dict(color="#805ad5", width=2.4),
                name=f"{selected_state} Share (%)",
            ))
            fig_sh.update_layout(
                title=f"{selected_state}: Share of All-India EV Registrations Over Time",
                xaxis_title="Year", yaxis_title="Share of National EVs (%)", height=360,
                margin=dict(l=20, r=20, t=45, b=20),
            )
            st.plotly_chart(fig_sh, width="stretch")
        else:
            top5_names = df_metrics[df_metrics["state"] != "All India"].nlargest(5, "total_hist_evs")["state"].tolist()
            fig_sh = go.Figure()
            for pst in top5_names:
                p_ann = build_annual_table(
                    df_hist[df_hist["state"] == pst], df_fc[df_fc["state"] == pst],
                    nat_hist, nat_fc, flow_col, stock_col
                )
                fig_sh.add_trace(go.Scatter(x=p_ann["year"], y=p_ann["Share_of_India_%"], mode="lines+markers", name=pst))
            fig_sh.update_layout(
                title="Top 5 States Share of National EV Registrations Over Time",
                xaxis_title="Year", yaxis_title="Share of India (%)", height=360,
                margin=dict(l=20, r=20, t=45, b=20),
            )
            st.plotly_chart(fig_sh, width="stretch")

    with c4:
        # Vehicle-class mix over time (historical actuals)
        h_cls = hist_st.copy()
        h_cls["year"] = h_cls["month"].dt.year
        cls_ann = h_cls.groupby("year", as_index=False)[["ev_2w", "ev_3w", "ev_4w", "ev_bus"]].sum()
        cls_melt = cls_ann.melt(id_vars="year", var_name="Vehicle_Class", value_name="Count")
        cls_melt["Vehicle_Class"] = cls_melt["Vehicle_Class"].map({
            "ev_2w": "2-Wheelers", "ev_3w": "3-Wheelers", "ev_4w": "4-Wheelers", "ev_bus": "Buses"
        })
        fig_cls = px.area(
            cls_melt, x="year", y="Count", color="Vehicle_Class",
            title=f"{selected_state}: Historical EV Registrations by Vehicle Class",
        )
        fig_cls.update_layout(xaxis_title="Year", yaxis_title="Annual EVs", height=360, margin=dict(l=20, r=20, t=45, b=20))
        st.plotly_chart(fig_cls, width="stretch")

    # Peer Comparison Chart
    st.subheader("Peer State Comparison")
    default_peers = [s for s in ["Uttar Pradesh", "Maharashtra", "Karnataka", "Tamil Nadu", "Delhi"] if s != selected_state and s in all_states][:3]
    peer_choices = st.multiselect("Compare selected state against peers (Base Forecast Stock):", all_states, default=default_peers)
    compare_list = ([selected_state] if selected_state != "All India" else []) + [p for p in peer_choices if p != selected_state]
    if compare_list:
        fig_peer = go.Figure()
        for cst in compare_list:
            ch = df_hist[df_hist["state"] == cst].sort_values("month")
            cf = df_fc[df_fc["state"] == cst].sort_values("month")
            cx = pd.concat([ch["month"], cf["month"]])
            cy = pd.concat([ch["stock"], cf[stock_col]])
            fig_peer.add_trace(go.Scatter(x=cx, y=cy, mode="lines", name=cst, line=dict(width=2.6 if cst == selected_state else 1.8)))
        fig_peer.update_layout(
            title=f"Cumulative EV Stock Comparison ({scenario} Scenario)",
            xaxis_title="Month", yaxis_title="Cumulative EV Stock", height=380,
            margin=dict(l=20, r=20, t=45, b=20), hovermode="x unified",
        )
        st.plotly_chart(fig_peer, width="stretch")

    # Optional District Drill-Down Section
    if df_dist is not None and selected_state != "All India":
        st_dists_df = df_dist[df_dist["state"] == selected_state].copy()
        if not st_dists_df.empty:
            st.subheader(f"{selected_state}: District-Level EV Distribution & {selected_year} Projection")
            st_dists_df[f"Proj_Annual_{selected_year}"] = (st_dists_df["district_share"] * sel_flow).round(0)
            st_dists_df[f"Proj_Stock_{selected_year}"] = (st_dists_df["district_share"] * sel_stock).round(0)
            if selected_district != "All Districts (State Total)":
                d_row = st_dists_df[st_dists_df["district"] == selected_district].iloc[0]
                d1, d2, d3 = st.columns(3)
                d1.metric(f"{selected_district} Share of {selected_state}", f"{d_row['district_share']*100:.2f}%")
                d2.metric(f"Projected {selected_year} Registrations", f"{d_row[f'Proj_Annual_{selected_year}']:,.0f}")
                d3.metric(f"Projected {selected_year} Stock", f"{d_row[f'Proj_Stock_{selected_year}']:,.0f}")
            top_d = st_dists_df.sort_values("district_share", ascending=False).head(15)
            fig_d = px.bar(
                top_d.iloc[::-1], x=f"Proj_Stock_{selected_year}", y="district", orientation="h",
                title=f"Top Districts in {selected_state} by Projected {selected_year} EV Stock (Share-Disaggregated)",
            )
            fig_d.update_layout(xaxis_title="Projected EV Stock", yaxis_title="District", height=380, margin=dict(l=20, r=20, t=45, b=20))
            st.plotly_chart(fig_d, width="stretch")

    # Year-by-Year Analytics Table + CSV Download
    st.subheader(f"Year-by-Year Forecast Analytics — {selected_state} ({scenario})")
    disp_tbl = ann_tbl[["year", "Type", "Annual_Registrations", "End_of_Year_Stock", "YoY_Flow_%", "Share_of_India_%"]].copy()
    disp_tbl["Annual_Registrations"] = disp_tbl["Annual_Registrations"].round(0).astype(int)
    disp_tbl["End_of_Year_Stock"] = disp_tbl["End_of_Year_Stock"].round(0).astype(int)
    disp_tbl["YoY_Flow_%"] = disp_tbl["YoY_Flow_%"].round(2)
    disp_tbl["Share_of_India_%"] = disp_tbl["Share_of_India_%"].round(2)
    st.dataframe(disp_tbl, width="stretch", hide_index=True)

    st.download_button(
        label=f"Download {selected_state} ({scenario}) Forecast CSV",
        data=disp_tbl.to_csv(index=False).encode("utf-8"),
        file_name=f"ev_forecast_{selected_state.lower().replace(' ', '_')}_{scenario.lower()}.csv",
        mime="text/csv",
    )

    # Model & Trust Panel + Methodology Expander
    t_col, m_col = st.columns([1, 1.3])
    with t_col:
        st.subheader("Model & Trust Diagnostics")
        wmape_str = f"{meta['backtest_wMAPE_%']:.2f}%" if not pd.isna(meta["backtest_wMAPE_%"]) else "N/A (Tier D)"
        mase_str = f"{meta['backtest_MASE']:.3f}" if not pd.isna(meta["backtest_MASE"]) else "N/A"
        st.markdown(
            f"""
            - **Selected Model:** `{meta['model']}`
            - **Data Tier:** `{meta['tier']}` | **Confidence:** `{meta['confidence']}`
            - **History Window:** `{meta['history_start']}` → `{meta['history_end']}` (`{int(meta['n_points'])}` active non-zero months)
            - **Backtest Accuracy:** `wMAPE = {wmape_str}` | `MASE = {mase_str}`
            - **Last Actual National Month:** `{nat_summary.get('last_actual_month', '2026-05-01')}`
            """
        )

    with m_col:
        with st.expander("Methodology, Assumptions & Limitations", expanded=False):
            st.markdown(
                f"""
                - **Primary Granularity:** `{nat_summary.get('primary_level', 'State')}` (Monthly), chosen because `EV Sales Data.xlsx` covers 36 States/UTs over 149 months (`99.86%` of EV volume in states with `>= 24` months). District shares (`district_shares.parquet`) are derived from `vahan/ev_rto_bov_yearly.csv` & `rto_district_mapping.csv`.
                - **Fuel Unification:** Combines `ELECTRIC(BOV) + PURE EV + PLUG-IN HYBRID EV` to correct Vahan's March 2024 category split.
                - **Tiered Forecasting & Reconciliation:** Tier A (`>= 60m`) ensembles top backtested models; Tier B (`24–59m`) & Tier C (`12–23m`) use regularised damped-trend/Theta/ETS models; Tier D (`< 12m`, e.g. Telangana) uses national-scaled growth-analog forecasting. State flows are proportionally reconciled to All India.
                - **Sanity Cap & Scenarios:** {nat_summary.get('saturation_cap_note', '')} Conservative (`p10`), Base (`p50`), and Optimistic (`p90`) represent scenario pathways, not certainties.
                """
            )


if __name__ == "__main__":
    main()
