# India EV Growth Forecasting System (`ev_timeseries_forecasting.ipynb` & `app.py`)

End-to-end, leakage-free forecasting pipeline (`SEED = 42`) and interactive Streamlit dashboard projecting **monthly EV registrations (flow)** and **cumulative EV stock** across India (`All India` + all **36 States/UTs**) through **December 2035**.

> **Scope Exclusion:** Per project requirements, this system models **Electric Vehicle registrations and stock exclusively**. All charging-station, grid, road, nightlights, and population files in `./Datasets/` were intentionally excluded.

---

## How to Run

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
2. **Execute the notebook to generate `./artifacts/`:**
   ```bash
   python -m nbconvert --to notebook --execute --inplace ev_timeseries_forecasting.ipynb
   ```
3. **Launch the Streamlit dashboard:**
   ```bash
   streamlit run app.py
   ```

---

## Data Assumptions & Chosen Granularity

- **Primary Analysis Level (`State`, Monthly):** Evaluated across the Geography Ladder (`Town -> RTO/District -> State`). Town-level monthly data is unavailable; monthly RTO data (`opencity_ev_data/`) covers only 45 metro RTOs (`7.23%` of volume); all-India RTO/district data (`vahan/ev_rto_bov_yearly.csv` + `rto_district_mapping.csv`, `1,372` RTOs / `722` districts) is yearly only (`13` points). `EV-Vehicle/EV Sales Data.xlsx` provides **149 consecutive monthly points (`2014-01` to `2026-05`)** across all **36 States/UTs**, with **32/36 states (`88.89%`)** holding `>= 24` monthly points and **99.86%** of national EV volume (`8,810,476` EVs). District shares from `vahan/` are exported to `artifacts/district_shares.parquet` for optional Streamlit drill-down.
- **EV Fuel Unification:** Combines `ELECTRIC(BOV) + PURE EV + PLUG-IN HYBRID EV` to correct Vahan's March 2024 fuel-category split.
- **Long-Horizon Sanity Cap & Reconciliation:** Projections (`2026-06` to `2035-12`) are softly capped at an `85%` EV share ceiling over each state's `4%/yr`-grown total vehicle registration base, and proportionally reconciled so state flows sum to `All India` (`max diff = 1.16e-10`).

---

## Tier Definitions & Limitations

- **Tier A (`>= 60` active months, 28 states):** Rolling-origin backtest over ETS, Theta, Prophet (with COVID/policy regressors), and Optuna-tuned Global ML; top-2 ensemble per state (`median wMAPE = 17.90%`).
- **Tier B (`24–59` months, 4 states):** Backtest over damped ETS, Theta, damped log-linear trend, and Global ML (`median wMAPE = 37.15%`).
- **Tier C (`12–23` months, 3 UTs — `Lakshadweep`, `Ladakh`, `Sikkim`):** Regularised damped trend / Theta with wide intervals (`Low` confidence, `median wMAPE = 96.01%`).
- **Tier D (`< 12` months, 1 state — `Telangana`):** Has `1` monthly row (`2026-05 = 12,289`) in `EV Sales Data.xlsx` due to late central Vahan onboarding; uses national-scaled growth-analog forecasting (`Low` confidence).
- **Limitations:** Policy subsidy shifts, Vahan reporting transitions, and 9.6-year horizon uncertainty widen prediction intervals (`Conservative`/`Base`/`Optimistic` are scenarios, not predictions).
