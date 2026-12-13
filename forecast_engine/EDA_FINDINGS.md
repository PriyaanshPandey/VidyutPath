# Exploratory Data Analysis (EDA) Findings — India EV & Charging Infrastructure Datasets

**Project Directory:** `C:/Users/samar/MachineLearning/Forecasting_Chargers_EV`  
**Primary Analysis Notebook:** [ev_timeseries_forecasting.ipynb](file:///C:/Users/samar/MachineLearning/Forecasting_Chargers_EV/ev_timeseries_forecasting.ipynb)

---

## 1. Dataset Inventory & Schema Audit

A full inventory of `./Datasets/` discovered **270 files** across 9 top-level subdirectories (noting that `charging_infra_raw/`, `opencity_ev_data/`, and `vahan_raw_data/` are mirrored inside `EV-Vehicle/`). Only unique sources were loaded to avoid double-counting.

| Dataset | Role | Shape | Date Coverage | Nulls / Quality Notes |
|---|---|---|---|---|
| [EV Sales Data.xlsx](file:///C:/Users/samar/MachineLearning/Forecasting_Chargers_EV/Datasets/EV-Vehicle/EV%20Sales%20Data.xlsx) (`evdb_statewise`) | **National Monthly EV Registrations** | `121,487 × 36` | `2014-01` – `2026-05` (**149 consecutive months**, 0 gaps) | `15` exact duplicate rows removed; `PURE EV`, `PLUG-IN HYBRID EV`, `STRONG HYBRID EV` are `NaN` in `96,845` pre-Mar-2024 rows (valid structural zeros). |
| [india_ev_charging_raw.csv](file:///C:/Users/samar/MachineLearning/Forecasting_Chargers_EV/Datasets/EV-Charger/india_ev_charging_raw.csv) | **National CPO Charging Registry** | `39,641 × 12` | **None (static snapshot)** | `8,428` duplicate rows; `29,363` unique `(Location, Lat, Lon)` sites; `44,066` total connectors; `3` nulls in `City/Village`; state casing inconsistencies (e.g., `Uttrakhand`, `Tamil nadu`). |
| [bee_state_level_benchmarks.csv](file:///C:/Users/samar/MachineLearning/Forecasting_Chargers_EV/Datasets/charging_infra_raw/bee_state_level_benchmarks.csv) | **Official BEE State Operational PCS** | `23 × 3` | **None (static snapshot)** | `0` nulls, `0` duplicates; sums to `22,508` operational Public Charging Stations across 23 States/UTs. |
| [national_chargers_registry.csv](file:///C:/Users/samar/MachineLearning/Forecasting_Chargers_EV/Datasets/charging_infra_raw/national_chargers_registry.csv) | **OpenStreetMap Charger Registry** | `602 × 12` | **None (static snapshot)** | `594` nulls in `City`, `599` nulls in `State`. |
| `opencity_ev_data/Hyderabad ... 2021..2024` | **Hyderabad Annual Charging Stations** | `42 / 85 / 186 / 226` rows | `2021` – `2024` (**4 annual snapshots**) | Despite the OpenCity package title, the CSVs have no month column (`43 → 90 → 212 → 267` `totservices`). |
| [BESCOM EV Consumption Data](file:///C:/Users/samar/MachineLearning/Forecasting_Chargers_EV/Datasets/opencity_ev_data/BESCOM%20EV%20Consumption%20Data_EV%20Consumption%20Data%202020-21%20to%202022-23.csv) | **Bengaluru Utility Charging Benchmark** | `9 × 4` | `2020-21` to `2022-23` (**3 fiscal years**) | HT station rows are `NaN` prior to `2022-23`; LT + HT stations grew `38 → 79 → 344`. |
| `opencity_ev_data/*RTO-wise*2021..2025.csv` | **5-City Monthly RTO EV Registrations** | `2,406 × 10` (filtered `ELECTRIC`) | `2021` – `2025` | Covers Bengaluru, Chennai, Delhi, Kolkata, Mumbai; `0` nulls/duplicates. |
| `vahan_raw_data/vahan_fuel_2023..2026.xlsx` | **Annual 4W Vahan Fuel Summary** | `4` workbooks | `2023` – `2026` | 4-wheeler `ELECTRIC(BOV)` totals: `80,107` (2023), `73,220` (2024), `53,168` (2025), `12,963` (2026 YTD). |

---

## 2. Critical Data Taxonomy & Coverage Discoveries

1. **Vahan March 2024 Fuel Taxonomy Split (`ELECTRIC(BOV)` → `PURE EV`)**:
   - Prior to March 2024, all battery-electric registrations in `EV Sales Data.xlsx` were recorded under `ELECTRIC(BOV)`.
   - Beginning **March 2024**, Vahan introduced `PURE EV` (`3,204` in Mar 2024, rising to `1,546,997` in 2025 and `971,572` in Jan–May 2026) alongside `PLUG-IN HYBRID EV` (`32` in 2024, `64` in 2025, `12` in 2026) and `STRONG HYBRID EV` (`53,078` in 2024, `98,793` in 2025).
   - Consequently, `ELECTRIC(BOV)` alone shows an artificial decline (`1,525,182` in 2023 → `1,438,644` in 2024 → `703,394` in 2025). Unifying **`ev_count = ELECTRIC(BOV) + PURE EV + PLUG-IN HYBRID EV`** recovers the true continuous EV adoption trajectory (`1,525,182` → `1,927,606` → `2,250,455`).
2. **Telangana Late Migration to Vahan (2026)**:
   - Although `Telangana` appears among the 36 States/UTs in `EV Sales Data.xlsx`, it has only **11 rows, all in 2026** (`1,288` `ELECTRIC(BOV)` + `11,001` `PURE EV` = `12,289` EVs), because Telangana migrated onto the central Vahan portal in 2026.
   - Therefore, 2021–2024 Telangana EV totals are absent from Vahan and cannot be paired directly with the 2021–2024 Hyderabad charger series; matched temporal EV-to-charger analysis instead pairs **Bengaluru RTO EVs with BESCOM stations (2021–2023)**.
3. **Static vs. Longitudinal Charging Station Gap**:
   - The national charger registries (`39,641` CPO entries and `22,508` BEE PCS) contain **no commissioning dates**, while longitudinal station counts exist only as **4 annual Hyderabad totals** (`2021–2024`) and **3 fiscal BESCOM totals** (`FY21–FY23`). This restricts monthly time-series decomposition, stationarity testing, and ML/LSTM forecasting to the **149-month EV series**, while limiting charger time-series modeling to parsimonious annual trend baselines.

---

## 3. National EV Adoption Trends & Descriptive Statistics (2014–2026)

Across **149 consecutive months** (`Jan 2014 – May 2026`), India recorded **8,810,476 EV registrations** out of **282,601,547 total vehicle registrations** (**3.12% cumulative EV share**).

### 3.1 Monthly Distribution (`df_clean`, N = 149)

| Metric | Mean | Std Dev | Min | 25% | Median | 75% | Max | Skewness |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `ev_count` (Monthly EVs) | 59,130.71 | 74,457.02 | 149.00 | 4,582.00 | 14,066.00 | 115,756.00 | 279,326.00 | 1.10 |
| `Total` (All-Fuel Vehicles) | 1,896,654.68 | 439,202.10 | 242,392.00 | 1,657,646.00 | 1,862,734.00 | 2,091,336.00 | 4,025,838.00 | 0.63 |
| `ev_share_pct` (%) | 2.83 | 3.34 | 0.01 | 0.28 | 0.73 | 5.96 | 10.79 | 0.89 |
| `ev_2wheelers` | 32,684.04 | 45,645.12 | 76.00 | 144.00 | 2,941.00 | 65,028.00 | 190,941.00 | 1.24 |
| `ev_3wheelers` | 22,717.01 | 24,163.81 | 0.00 | 4,354.00 | 10,543.00 | 42,034.00 | 88,270.00 | 0.93 |
| `ev_4wheelers` | 3,377.06 | 5,384.51 | 3.00 | 74.00 | 257.00 | 6,004.00 | 25,646.00 | 1.92 |
| `ev_bus` | 112.81 | 153.35 | 0.00 | 0.00 | 33.00 | 200.00 | 578.00 | 1.38 |

### 3.2 Annual EV Volume, Penetration & YoY Growth

| Year | EV Registrations | Total Vehicles | EV Market Share (%) | YoY EV Growth (%) | Structural Phase |
|---|---:|---:|---:|---:|---|
| 2014 | 2,392 | 19,307,443 | 0.01% | — | Nascent / pilot phase |
| 2015 | 7,805 | 19,666,142 | 0.04% | +226.30% | Early E-rickshaw entry |
| 2016 | 49,855 | 21,318,832 | 0.23% | +538.76% | 3W E-rickshaw takeoff |
| 2017 | 87,420 | 23,286,184 | 0.38% | +75.35% | Gradual 3W expansion |
| 2018 | 130,254 | 25,401,505 | 0.51% | +49.00% | Pre-FAME-II steady growth |
| 2019 | 166,819 | 24,123,168 | 0.69% | +28.07% | FAME-II launch |
| 2020 | 124,690 | 18,607,112 | 0.67% | -25.25% | **COVID-19 lockdown shock** |
| 2021 | 331,498 | 18,885,735 | 1.76% | +165.86% | Post-COVID 2W inflection |
| 2022 | 1,024,723 | 21,552,299 | 4.75% | +209.12% | **1M+ annual EV milestone** |
| 2023 | 1,525,182 | 23,836,724 | 6.40% | +48.84% | Mass 2W & 3W scaling |
| 2024 | 1,927,606 | 25,880,960 | 7.45% | +26.39% | Subsidy transition & consolidation |
| 2025 | 2,250,455 | 27,984,044 | 8.04% | +16.75% | **2.25M+ EVs/yr** |
| 2026 *(Jan–May)* | 1,181,777 | 12,751,399 | 9.27% | — *(5 mo)* | Peaked at `279,326` EVs in Mar 2026 (`10.79%` share peak) |

---

## 4. Segment & Geographic Concentration of EVs

### 4.1 Vehicle Category & Class Breakdown
EV adoption in India is heavily skewed toward light two- and three-wheeled mobility rather than passenger cars:
- **2-Wheelers**: `4,869,922` (**55.27%**) — dominated by `M-CYCLE/SCOOTER` (`4,649,799`, `52.78%` of all EVs) and `MOPED` (`122,993`, `1.40%`).
- **3-Wheelers**: `3,384,835` (**38.42%**) — led by `E-RICKSHAW(P)` (`2,482,402`, `28.18%`), `THREE WHEELER (PASSENGER)` (`515,056`, `5.85%`), and `E-RICKSHAW WITH CART (G)` (`266,048`, `3.02%`).
- **4-Wheelers**: `503,182` (**5.71%**) — `MOTOR CAR` (`466,816`, `5.30%`) and `MOTOR CAB` (`35,155`, `0.40%`).
- **Others**: `35,728` (**0.41%**) and **Bus**: `16,809` (**0.19%**).

### 4.2 Top-10 States by Cumulative EV Registrations
The top 10 states account for **~77%** of all recorded Indian EV registrations:

| Rank | State / UT | Cumulative EVs | Share of National EVs (%) | EV Penetration in State (%) |
|---:|---|---:|---:|---:|
| 1 | **Uttar Pradesh** | 1,646,199 | 18.68% | 4.26% |
| 2 | **Maharashtra** | 1,030,257 | 11.69% | 3.34% |
| 3 | **Karnataka** | 791,084 | 8.98% | 3.96% |
| 4 | **Tamil Nadu** | 603,305 | 6.85% | 2.63% |
| 5 | **Rajasthan** | 508,260 | 5.77% | 2.94% |
| 6 | **Bihar** | 498,035 | 5.65% | 3.61% |
| 7 | **Delhi** | 493,633 | 5.60% | **6.18%** *(highest among large states)* |
| 8 | **Madhya Pradesh** | 435,419 | 4.94% | 2.61% |
| 9 | **Gujarat** | 367,602 | 4.17% | 1.80% |
| 10 | **Kerala** | 360,077 | 4.09% | 3.40% |

---

## 5. Time-Series Diagnostics: Outliers, Seasonality, Stationarity & Correlations

### 5.1 Outlier Detection (`|rolling_z| > 2.5` or `> 1.5 × IQR`)
Five months were flagged without silent removal (`is_outlier` preserved with a rolling-median `ev_count_capped` sensitivity series):
- **Jun–Sep 2015 (`287`, `383`, `711`, `968` EVs; `rolling_z` = `+2.52` to `+2.91`)**: Early low-base E-rickshaw surge off near-zero 2014 volumes.
- **April 2020 (`975` EVs; `rolling_z = -2.65`)**: Nationwide COVID-19 lockdown halt (down from `~15,317.5` rolling median baseline).

### 5.2 STL Decomposition & Calendar Seasonality
- **STL Decomposition** (`log1p(ev_count)`, `period = 12`, robust):
  - **Trend Strength**: `0.9629` (overwhelmingly trend-dominated growth).
  - **Seasonal Strength**: `0.1218` (moderate on log scale, amplifying strongly in absolute terms post-2021).
- **2021–2026 Monthly Pattern**:
  - **March Peak**: Mean `156,354` EVs/month (median `171,954`, peak `279,326` in Mar 2026) — driven by Indian fiscal year-end buying and subsidy expiry pull-forwards (e.g., FAME-II transition in Mar 2024: `203,699`).
  - **October–November Festive Surge**: Mean `149,959` (Oct) and `145,551` (Nov) — Navratri/Diwali consumer demand.
  - **June Trough**: Mean `101,889` (lowest post-March seasonal lull).

### 5.3 Stationarity Tests (ADF & KPSS)

| Series Transformation | ADF Statistic | ADF p-value | KPSS Statistic | KPSS p-value | Verdict |
|---|---:|---:|---:|---:|---|
| **Raw Level (`ev_count`)** | `1.1877` | `0.9959` | `1.4719` | `0.0100` | **Non-Stationary** (strong upward drift & unit root) |
| **First Difference (`d = 1`)** | `-0.6819` | `0.8514` | `0.4188` | `0.0690` | **Borderline** (growing seasonal amplitude violates homoskedasticity) |
| **Seasonal + First Diff (`d=1, D=1`)** | `-1.6034` | `0.4819` | `0.1561` | `0.1000` | **Borderline** (additive variance still scales with level) |
| **Log First Difference (`log1p.diff(1)`)** | `-3.5069` | **`0.0078`** | `0.1090` | **`0.1000`** | **Stationary** (both ADF and KPSS agree at 5% significance) |

### 5.4 Correlation & PCA Structure
- Monthly `ev_count` correlates almost linearly with `ev_2wheelers` (`r = 0.993`), `ev_3wheelers` (`r = 0.973`), `ev_share_pct` (`r = 0.969`), `ev_4wheelers` (`r = 0.946`), and `ev_bus` (`r = 0.907`), and moderately with total vehicle registrations (`r = 0.530`).
- **PCA on 42 Lagged/Calendar/Rolling Features (Fit on Train Only)**: Just **10 principal components** explain **95.38%** of total variance, reflecting high multicollinearity among lags (`1, 2, 3, 6, 12`) and rolling windows (`3, 6, 12`).

---

## 6. EV Charging Infrastructure Findings

### 6.1 National Snapshot (`india_ev_charging_raw.csv` & `bee_state_level_benchmarks.csv`)
- **Scale & Ownership**: `39,641` charger entries (`29,363` unique site coordinates, `44,066` connectors) split fairly evenly between **Government (`20,945`, 52.8%)** and **Private (`18,696`, 47.2%)** deployments.
- **Top Charge Point Operators (CPOs)**: Public-sector oil marketing companies dominate by site count — **IOCL (`8,364`)**, **UJOY (`7,644`)**, **BPCL (`6,617`)**, followed by **Reliance BP (`3,635`)**, **Tata Power (`3,240`)**, **HPCL (`2,316`)**, **Ather (`1,207`)**, **KAZAM (`909`)**, **KSEB (`834`)**, and **EESL (`627`)**.
- **Power & Connector Mix**: Slow/light AC dominates — **mean rating `15.71 kW`, median `3.30 kW`**, `75th percentile 15.00 kW`, max `142.00 kW`. Only **`8,894` entries (`22.4%`) are fast chargers (`>= 25 kW`)**. Top connectors are `LEV AC Charge point` (`16,351`), `Bharat AC-001` (`4,907`), `CCS` (`4,215`), `Type-II AC` (`4,174`), and `CCS-II` (`3,604`).
- **Top-10 States by CPO Registry Entries**: Karnataka (`8,246`), Maharashtra (`5,747`), Delhi (`3,475`), Haryana (`2,877`), Tamil Nadu (`2,623`), Uttar Pradesh (`2,622`), Kerala (`2,040`), Rajasthan (`1,673`), Gujarat (`1,424`), Telangana (`1,382`).
- **State-Level EV vs. Charger Alignment (BEE Benchmark)**:
  - Across BEE's 23 benchmarked states (`22,508` operational PCS), cumulative Vahan EVs correlate positively with operational chargers (**`r = 0.6484`** across all 23 states; **`r = 0.6590`** across the 22 states with full Vahan history excluding Telangana).
  - **Regional Mismatch**: Uttar Pradesh leads in EV volume (`1,646,199` EVs, driven heavily by E-rickshaws) yet has `770.3 EVs per BEE PCS` (and Madhya Pradesh `821.5 EVs/PCS`), whereas Karnataka (`134.5 EVs/PCS`), Haryana (`245.5`), Delhi (`253.0`), and Maharashtra (`275.0`) have substantially denser public charging coverage.

### 6.2 Longitudinal City Benchmarks (Hyderabad & Bengaluru/BESCOM)
- **Hyderabad Charging Services (`2021–2024`, 4 annual points)**:
  - Active stations (`totservices`): **`43` (2021) → `90` (2022, +109.3%) → `212` (2023, +135.6%) → `267` (2024, +25.9%)** (**6.2× growth**).
  - Energy throughput (`units`): **`12,754` → `54,590` → `247,106` → `449,414 kWh`** (**35.2× growth**), with per-station utilization rising **5.7×** from **`296.6 kWh/station` (2021) to `1,683.2 kWh/station` (2024)**. Connected load rose from `797 kW` to `8,654.57 kW`.
- **BESCOM Bengaluru Stations (`FY 2020-21` to `FY 2022-23`, 3 fiscal points)**:
  - Stations expanded **9.1×**: **`38` (2020-21) → `79` (2021-22) → `344` (2022-23: `330 LT + 14 HT`)**, while LT consumption jumped from `28,820 kWh` to `2,295,349 kWh` (plus `9,861,717 kWh` on the `14` HT hubs).
  - Matching Bengaluru RTO annual EV registrations (`19,483` in 2021, `57,504` in 2022, `91,104` in 2023) against BESCOM stations shows annual EVs per station moved from `512.7` (2021) → `727.9` (2022) before dropping sharply to **`264.8` (2023)** as BESCOM added 265 new stations.
- **National EV-to-Charger Ratio**: Against `8.81M` cumulative Indian EVs (May 2026), static national benchmarks imply **`391.4 EVs per BEE PCS`** (`22,508` PCS) and **`300.1 EVs per unique CPO site`** (`29,363` locations) — underscoring that rapid 2W/3W home-charging adoption far outpaces public fast-charging rollouts.

---

## 7. Modeling Implications Derived from EDA

1. **Level-Scale Seasonal Models Over Log-Exponential Extrapolation**: Because `ev_count` shifted from exponential percentage growth (`>200%`/yr in 2021–2022) toward steadier linear-volume expansion (`+17%–26%`/yr in 2024–2025), fitting additive trend models in log-space over-predicts exponentially (`>500k`/mo), whereas raw-scale **Holt-Winters (additive trend, multiplicative seasonality)** captures growing seasonal amplitude cleanly (`RMSE = 20,309.7`, `R² = 0.7191` on the 30-month holdout).
2. **Data Collection Priority**: Obtaining commissioning timestamps for the `39,641` national CPO records is the single highest-value improvement needed to unlock monthly national charger forecasting and EV-charger Granger lead-lag modeling.
