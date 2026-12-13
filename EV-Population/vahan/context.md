# Context Note — VAHAN EV (BOV) Extraction (Complete National Coverage)

## What Was Done
- Extracted **all 36 States/UTs** (`1,372` RTOs) from VAHAN (`reportview.xhtml`) as of `2026-12-11` (`ELECTRIC(BOV)` only):
  - `ev_state_totals.csv`: 36 States/UTs totaling **6,429,726** BOVs.
  - `ev_rto_bov_master.csv`: 1,372 RTO rows totaling **6,429,726** BOVs (`0.000%` reconciliation gap across all 36 states, `0` bucket-sum mismatches).
  - `ev_rto_bov_yearly.csv`: 1,372 RTO rows with calendar-year counts from **2014 to 2026** (`y2014`–`y2026`, summing to `6,376,032`, with `53,694` pre-2014 BOVs).
  - `rto_district_mapping.csv`: 1,372 RTO rows (`1,158` `high`, `206` `medium`, `8` `low` confidence; 0 unmapped).
  - `raw/`: Per-state cumulative vehicle-class CSVs (`*_rto_bov.csv`) and 2014–2026 yearly CSVs (`*_rto_bov_yearly.csv`).

## What's Pending
1. **Close Excel & consolidate GJ/AP raw yearly filenames (optional cleanup)**: `raw/gujarat_rto_bov_yearly.csv` and `raw/andhra_pradesh_rto_bov_yearly.csv` were locked open in Excel during the 2026-12-11 run, so the updated 2014–2026 raw files were written to `raw/gujarat_rto_bov_yearly_2014_2026.csv` and `raw/andhra_pradesh_rto_bov_yearly_2014_2026.csv`. `ev_rto_bov_yearly.csv` already incorporates the updated 2014–2026 data for both states.
2. **Manual review of 8 `low`-confidence rows** in `rto_district_mapping.csv`: `DL13`, `DL51`, `DL52`, `DL53`, `KL15`, `HR70`, `PB1`, `HP62`.
3. **2011 Census vs current LGD alignment**: Review the `206` `medium`-confidence rows (documented with 2011 Census parents in `notes`) before joining with charger and electricity datasets.

## What the Next Agent Must Know
- **Dynamic PrimeFaces IDs**: VAHAN's JSF `j_idt*` widget IDs shifted between Dec 1 and Dec 11 (`j_idt32`/`j_idt41`/`j_idt72` -> `j_idt27`/`j_idt40`/`j_idt75`). Always discover widget IDs dynamically from `.ui-selectonemenu` option text rather than hardcoding `j_idt*`.
- **Headless browser is blocked (HTTP 403)**: Always run Playwright Chromium with `headless=False`.
- **`Calendar Year` X-Axis limit**: `#yearList` only goes back to `2017` and caps at 5 years per query; `2014–2016` must be queried per-year using `X-Axis = Vehicle Category` and `YearType = Calendar Year (C)`.
- **`PURE EV` vs `ELECTRIC(BOV)`**: Excluded `PURE EV` (`~4.82M`), `STRONG HYBRID EV`, `PLUG-IN HYBRID EV`, and `SOLAR` per task scope.
