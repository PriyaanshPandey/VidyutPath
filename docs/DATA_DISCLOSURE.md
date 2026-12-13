# Data Sources & Attribution Disclosure

## 1. Upgraded Indian Fuel Pump Database (MIT License)
- **Dataset:** `Electricity-Data/fuel-pumps/india_fuel_pumps.csv` (`104,882` raw outlets; `104,881` valid in `data/snapshots/v2_upgraded/fuel_stations.parquet`, `1` out-of-India row quarantined).
- **Source:** `ForceGT/india-fuel-pumps` (OMC & private retail outlets: IOCL, BPCL, HPCL, Nayara, JioBP, Shell).
- **Licence:** **MIT License**. Attribution is hereby provided per MIT License terms.

## 2. IHMCL Multi-Month Toll Traffic (`data_scope = ANNUAL_PASS`)
- **Dataset:** `Trafic data/ihmcl_monthly/*.csv` (`11` months: `Aug–Dec 2025`, `Feb–Jul 2026`; `10,279` rows).
- **Source:** IHMCL / NHAI Monthly Annual Pass Reports (public transport data).
- **Scope Rule:** Stored in `v2_upgraded/toll_traffic_monthly.parquet` with `data_scope = 'ANNUAL_PASS'` and used **only** as a plaza-level seasonality multiplier on `Jan 2026` `FULL_TRAFFIC` (`866` rows). Aug 2025 (`15–31 Aug`) is flagged `is_half_month_scaled = True` (`31/17` scaling).

## 3. VAHAN RTO EV Population (`ELECTRIC(BOV)`)
- **Dataset:** `EV-Population/vahan/` (`36` States/UTs, `1,372` RTOs, `6,429,726` BOVs as of `2026-12-11`).
- **Source:** MoRTH VAHAN Dashboard (`reportview.xhtml`).
- **Scope Rule:** In `v2_upgraded/ev_registrations.parquet`, all `6,429,726` BOVs (including `29,696` `OTHER` class vehicles) are retained so RTO sums reconcile `100.000%` (`0` diff) to `ev_state_totals.csv`. The `8` `low`-confidence statewide RTOs (`DL13, DL51, DL52, DL53, KL15, HR70, PB1, HP62`) are split across their state's districts by WorldPop `2020` 1-km population share and flagged `is_pop_split = True`.
