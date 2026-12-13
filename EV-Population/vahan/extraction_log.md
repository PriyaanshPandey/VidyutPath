# VAHAN ELECTRIC(BOV) Extraction Log (All 36 States/UTs, 2014–2026)

## Run Metadata
- **Extraction Window**: `2026-12-11 23:16:45 IST` to `2026-12-12 00:05:00 IST` (`UTC+05:30`)
- **Source URL**: `https://vahan.parivahan.gov.in/vahan4dashboard/vahan/view/reportview.xhtml`
- **Automation Method**: Playwright (headed Chrome session; headless rejected with HTTP 403 by VAHAN WAF), dynamic PrimeFaces widget discovery, AJAX `.ui-blockui` + `jQuery.active` waits, native Excel downloads via `a[id$=':xls']`.
- **Coverage**: All **36 States/UTs** (`1,372` RTOs) cumulative (`Till Today`, `as_of_date = 2026-12-11`) + annual counts for **2014–2026**.

## Filters Applied
- **Value Scale**: `Actual Value` (`A`)
- **Fuel Filter (`#fuel`)**: **`ELECTRIC(BOV)` ONLY** (`PURE EV`, `STRONG HYBRID EV`, `PLUG-IN HYBRID EV`, `SOLAR` excluded).
- **Cumulative Pass**: `Y-Axis = Rto`, `X-Axis = Vehicle Class`, `Year = Till Today (A)` -> `raw/<state>_rto_bov.csv` (all 79 VAHAN vehicle class columns + `total_bov`).
- **Yearly Growth Passes (2014–2026)**:
  - `2022–2026` and `2017–2021` via `Y-Axis = Rto`, `X-Axis = Calendar Year` (two 5-year batches due to VAHAN's 5-year UI cap; `#yearList` starts at 2017).
  - `2016`, `2015`, `2014` via `Y-Axis = Rto`, `X-Axis = Vehicle Category`, `YearType = Calendar Year (C)`.
  - Saved per state in `raw/<state>_rto_bov_yearly.csv` (note: for Gujarat and Andhra Pradesh, the updated 2014–2026 raw files are saved as `raw/gujarat_rto_bov_yearly_2014_2026.csv` and `raw/andhra_pradesh_rto_bov_yearly_2014_2026.csv` because the existing `*_rto_bov_yearly.csv` files were locked open in Excel during the run; `ev_rto_bov_yearly.csv` contains the updated 2014–2026 data for all 36 states).

## Extraction & Reconciliation Summary (All 36 States/UTs)

| Rank | State | Code | Status | Retries | RTOs Extracted | State Total (Step 1) | RTO Sum (Step 2) | Gap (%) | 2014–2026 Sum | Notes |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---|
| 1 | Uttar Pradesh | UP | OK | 0 | 76 | 1,313,546 | 1,313,546 | 0.000% | 1,310,776 | — |
| 2 | Maharashtra | MH | OK | 0 | 58 | 593,437 | 593,437 | 0.000% | 587,635 | — |
| 3 | Karnataka | KA | OK | 0 | 66 | 521,627 | 521,627 | 0.000% | 511,655 | — |
| 4 | Bihar | BR | OK | 0 | 38 | 410,488 | 410,488 | 0.000% | 410,182 | — |
| 5 | Delhi | DL | OK | 0 | 16 | 386,256 | 386,256 | 0.000% | 383,017 | — |
| 6 | Tamil Nadu | TN | OK | 0 | 147 | 356,966 | 356,966 | 0.000% | 348,635 | — |
| 7 | Rajasthan | RJ | OK | 0 | 60 | 337,835 | 337,835 | 0.000% | 336,188 | — |
| 8 | Telangana | TG | OK | 0 | 56 | 309,215 | 309,215 | 0.000% | 308,890 | — |
| 9 | Assam | AS | OK | 0 | 34 | 299,000 | 299,000 | 0.000% | 298,936 | — |
| 10 | Madhya Pradesh | MP | OK | 0 | 52 | 238,478 | 238,478 | 0.000% | 235,639 | — |
| 11 | Gujarat | GJ | OK | 0 | 38 | 236,355 | 236,355 | 0.000% | 233,732 | Yearly saved to `gujarat_rto_bov_yearly_2014_2026.csv` (original locked in Excel) |
| 12 | West Bengal | WB | OK | 0 | 56 | 230,715 | 230,715 | 0.000% | 227,099 | Blank rto_code (VAHAN null): BUNIADPUR ARTO, CANNING ARTO |
| 13 | Kerala | KL | OK | 0 | 86 | 221,826 | 221,826 | 0.000% | 219,291 | — |
| 14 | Odisha | OR | OK | 0 | 38 | 149,010 | 149,010 | 0.000% | 147,378 | — |
| 15 | Andhra Pradesh | AP | OK | 0 | 84 | 141,568 | 141,568 | 0.000% | 138,321 | Yearly saved to `andhra_pradesh_rto_bov_yearly_2014_2026.csv` (original locked in Excel) |
| 16 | Haryana | HR | OK | 0 | 98 | 135,552 | 135,552 | 0.000% | 135,296 | Blank rto_code (VAHAN null): CHHACHHRAULI |
| 17 | Chhattisgarh | CG | OK | 0 | 28 | 122,806 | 122,806 | 0.000% | 121,877 | — |
| 18 | Punjab | PB | OK | 0 | 94 | 101,543 | 101,543 | 0.000% | 99,738 | — |
| 19 | Jharkhand | JH | OK | 0 | 24 | 95,189 | 95,189 | 0.000% | 94,879 | — |
| 20 | Uttarakhand | UK | OK | 0 | 19 | 83,955 | 83,955 | 0.000% | 83,723 | — |
| 21 | Jammu and Kashmir | JK | OK | 0 | 20 | 37,365 | 37,365 | 0.000% | 37,317 | — |
| 22 | Tripura | TR | OK | 0 | 8 | 34,953 | 34,953 | 0.000% | 34,947 | — |
| 23 | Goa | GA | OK | 0 | 10 | 29,921 | 29,921 | 0.000% | 29,780 | — |
| 24 | Chandigarh | CH | OK | 0 | 1 | 18,994 | 18,994 | 0.000% | 18,984 | — |
| 25 | Puducherry | PY | OK | 0 | 7 | 10,164 | 10,164 | 0.000% | 9,376 | — |
| 26 | Himachal Pradesh | HP | OK | 0 | 92 | 4,939 | 4,939 | 0.000% | 4,896 | — |
| 27 | Manipur | MN | OK | 0 | 8 | 2,626 | 2,626 | 0.000% | 2,615 | — |
| 28 | Meghalaya | ML | OK | 0 | 12 | 2,029 | 2,029 | 0.000% | 2,021 | — |
| 29 | Mizoram | MZ | OK | 0 | 10 | 1,808 | 1,808 | 0.000% | 1,793 | — |
| 30 | UT of DNH and DD | DD | OK | 0 | 3 | 797 | 797 | 0.000% | 760 | — |
| 31 | Andaman & Nicobar Island | AN | OK | 0 | 1 | 283 | 283 | 0.000% | 275 | — |
| 32 | Arunachal Pradesh | AR | OK | 0 | 12 | 141 | 141 | 0.000% | 129 | — |
| 33 | Lakshadweep | LD | OK | 0 | 9 | 138 | 138 | 0.000% | 71 | — |
| 34 | Ladakh | LA | OK | 0 | 2 | 94 | 94 | 0.000% | 94 | — |
| 35 | Nagaland | NL | OK | 0 | 4 | 80 | 80 | 0.000% | 70 | — |
| 36 | Sikkim | SK | OK | 0 | 5 | 27 | 27 | 0.000% | 17 | — |
| **Total** | **All 36 States/UTs** | — | **36/36 OK** | **0** | **1,372** | **6,429,726** | **6,429,726** | **0.000%** | **6,376,032** | **100% national coverage** |

## Notes & Manual Review Items
- **Pre-2014 registrations**: Difference between cumulative `Till Today` (`6,429,726`) and `2014–2026` sum (`6,376,032`) is `53,694` vehicles (`0.835%`) registered before 2014.
- **Blank `rto_code` (3 RTOs)**: `Buniadpur ARTO` (`null62`), `Canning ARTO` (`null98`) in West Bengal, and `Chhachhrauli` (`null105`) in Haryana have literal `null*` codes in VAHAN's `#selectedRto` dropdown, so `rto_code` is left blank.
- **Low-confidence district mappings (8 rows in `rto_district_mapping.csv`)**: `DL13`, `DL51`, `DL52`, `DL53` (Delhi), `KL15` (Kerala KSRTC), `HR70` (Haryana HO Chandigarh), `PB1` (Punjab STA), `HP62` (Himachal Pradesh STA Shimla).
