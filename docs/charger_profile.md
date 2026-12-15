# Charger CSV Profile (`EV-Charger/india_ev_charging_raw.csv`)

- **Source file:** `C:\Users\Vikra\OneDrive\Desktop\Grand Final IITB\VidyutPath\EV-Charger\india_ev_charging_raw.csv`
- **Total rows:** `39,641`
- **Exact duplicate rows:** `8,428`
- **Columns:** `12`

## 1. Column Null/Empty Rates & Distinct Counts

| Column | Empty / Null Count | Null Rate (%) | Distinct Values |
|---|---:|---:|---:|
| `CPO Name` | 0 | 0.000% | 70 |
| `Govt/Private` | 0 | 0.000% | 2 |
| `State` | 0 | 0.000% | 46 |
| `District` | 0 | 0.000% | 1,288 |
| `City/Village` | 0 | 0.000% | 5,905 |
| `Location` | 0 | 0.000% | 29,106 |
| `Latitude` | 0 | 0.000% | 28,904 |
| `Longitude` | 0 | 0.000% | 28,881 |
| `Types of Chargers Installed/ Connector` | 0 | 0.000% | 19 |
| `Charger Rating` | 0 | 0.000% | 28 |
| `Connector Rating` | 0 | 0.000% | 26 |
| `No. of Connector` | 0 | 0.000% | 3 |

## 2. Coordinate Diagnostics

- **In India bounding box (`lat` 6..38, `lon` 68..98):** `39,524`
- **Swapped (`lat` 68..98, `lon` 6..38):** `0`
- **Out of India bounds (neither valid nor swapped):** `117`
  - `lat == lon` (corrupted duplicate coordinate): `104`
  - Non-numeric `Latitude` / `Longitude`: `0` / `1` (e.g. `'###########'`)
  - Zero `Latitude` / `Longitude`: `0` / `0`
- **Too few decimals (`< 3` decimal places):** `Latitude=0`, `Longitude=1`
- **Inside India bbox but outside simplified `core.states` polygon (`ST_Contains = false`):** `35` (`21` within <=5 km of border/coastline; `14` >5 km away)

| Stated State | Stated District | Lat | Lon | Nearest Polygon State | Distance (m) |
|---|---|---:|---:|---|---:|
| Andhra Pradesh | Kakinada | 17.205900 | 82.527517 | Andhra Pradesh | 2959.8 |
| Bihar | Kishanganj | 13.919338 | 87.896122 | Andaman & Nicobar | 527451.9 |
| Bihar | Siwan | 12.785787 | 84.345050 | Tamil Nadu | 437294.7 |
| Bihar | Sheohar | 26.773238 | 85.302870 | Bihar | 2291.7 |
| Bihar | Patna | 28.000000 | 85.082153 | Bihar | 86244.8 |
| Delhi | South Delhi | 28.496189 | 77.287741 | Delhi | 1.7 |
| Gujarat | Surat | 21.077361 | 72.657319 | Gujarat | 175.3 |
| Gujarat | Kachchh | 20.124567 | 70.654870 | Gujarat | 65187.3 |
| Gujarat | Kachchh | 22.774733 | 69.683014 | Gujarat | 2775.0 |
| Gujarat | Kachchh | 22.774733 | 69.683014 | Gujarat | 2775.0 |
| Gujarat | Kachchh | 22.774733 | 69.683014 | Gujarat | 2775.0 |
| Gujarat | Kachchh | 22.774733 | 69.683014 | Gujarat | 2775.0 |
| Gujarat | Kachchh | 22.798443 | 69.710136 | Gujarat | 821.3 |
| Gujarat | Kachchh | 22.798443 | 69.710136 | Gujarat | 821.3 |
| Gujarat | Kachchh | 22.798443 | 69.710136 | Gujarat | 821.3 |
| Jammu & Kashmir | JAMMU | 32.482620 | 74.534540 | Jammu & Kashmir | 13763.4 |
| Karnataka | Dakshina Kannada | 12.811469 | 74.840996 | Karnataka | 38.1 |
| Karnataka | UDUPI | 13.770000 | 74.630000 | Karnataka | 153.6 |
| Karnataka | Chikkaballapura | 30.120000 | 96.120000 | Arunachal Pradesh | 73061.0 |
| Kerala | Kannur | 11.884300 | 75.342051 | Kerala | 68.3 |
| Kerala | Kollam | 8.873139 | 76.594083 | Kerala | 12.7 |
| Kerala | KOZHIKODE | 11.394000 | 75.711000 | Kerala | 190.9 |
| Kerala | ALAPPUZHA | 9.241420 | 76.243600 | Kerala | 17120.3 |
| Kerala | Ernakulam | 10.013780 | 76.213360 | Kerala | 272.3 |
| Kerala | Ernakulam | 10.013780 | 76.213360 | Kerala | 272.3 |
| Kerala | KOZHIKODE | 11.494047 | 75.614000 | Kerala | 222.9 |
| Lakshadweep | Lakshadweep | 10.570220 | 72.637194 | Lakshadweep | 18.6 |
| Odisha | Jajapur | 21.043470 | 86.977890 | Odisha | 9296.9 |
| Punjab | Fazilka | 28.012373 | 85.567261 | Bihar | 119555.0 |
| Punjab | Moga | 30.845440 | 73.565420 | Punjab | 52944.6 |
| Tamil Nadu | Salem | 10.417010 | 75.496815 | Kerala | 58207.1 |
| Uttar Pradesh | MEERUT | 30.000000 | 90.000000 | Sikkim | 245252.5 |
| Uttar Pradesh | MEERUT | 12.000000 | 90.000000 | Andaman & Nicobar | 244488.4 |
| West Bengal | Purba Bardhaman | 17.495710 | 87.743847 | Odisha | 307487.2 |
| West Bengal | South 24 Parganas | 22.186309 | 88.177733 | West Bengal | 376.8 |

## 3. Sample Values (Up to 40 Most Frequent per Column)

### `Types of Chargers Installed/ Connector` (19 distinct shown)

| Value | Count |
|---|---:|
| `LEV AC Charge point` | 16,351 |
| `Bharat AC-001` | 4,907 |
| `CCS` | 4,215 |
| `Type-II AC` | 4,174 |
| `CCS-II` | 3,604 |
| `Bharat AC` | 1,894 |
| `Bharat DC-001` | 1,781 |
| `LEV DC Charge Point (IS-17017-2-7)` | 1,217 |
| `Combo (CCS-II+CHAdeMO)` | 355 |
| `LEV DC Charge Point (IS-17017-2-6)` | 313 |
| `Type II` | 276 |
| `Combo (CCS-II + CHAdeMo + Type II)` | 245 |
| `LEV DC` | 232 |
| `CHAdeMO` | 43 |
| `Combo(CCS-II+Type-II)` | 13 |
| `CHAdeMo` | 11 |
| `Combo ( Bharat AC-001 + Type-II AC)` | 5 |
| `CHADEMO` | 4 |
| `LEV AC Charge Point` | 1 |

### `Charger Rating` (28 distinct shown)

| Value | Count |
|---|---:|
| `3.3` | 19,622 |
| `60` | 4,877 |
| `7.4` | 3,241 |
| `30` | 2,619 |
| `3` | 2,506 |
| `10` | 1,968 |
| `15` | 1,565 |
| `7` | 901 |
| `25` | 527 |
| `50` | 353 |
| `1.1` | 328 |
| `120` | 246 |
| `22` | 230 |
| `142` | 126 |
| `122` | 119 |
| `18` | 110 |
| `20` | 76 |
| `9.9` | 66 |
| `7.5` | 54 |
| `7.7` | 34 |
| `7.2` | 28 |
| `11` | 12 |
| `100` | 10 |
| `82` | 7 |
| `72` | 6 |
| `10.7` | 5 |
| `80` | 4 |
| `12` | 1 |

### `Connector Rating` (26 distinct shown)

| Value | Count |
|---|---:|
| `3.3` | 21,656 |
| `60` | 4,785 |
| `7.4` | 3,241 |
| `30` | 2,576 |
| `3` | 2,506 |
| `15` | 1,433 |
| `7` | 1,137 |
| `25` | 684 |
| `1.1` | 328 |
| `120` | 241 |
| `22` | 230 |
| `50` | 210 |
| `60+60+22` | 126 |
| `50+50+22` | 119 |
| `18` | 110 |
| `7.2` | 60 |
| `7.5` | 54 |
| `20` | 42 |
| `7.7` | 34 |
| `10` | 34 |
| `11` | 12 |
| `30+30+22` | 7 |
| `50+22` | 6 |
| `3.3+7.4` | 5 |
| `80` | 4 |
| `12` | 1 |

### `No. of Connector` (3 distinct shown)

| Value | Count |
|---|---:|
| `1` | 35,508 |
| `2` | 3,841 |
| `3` | 292 |

## 4. Parsing & Cleaning Rules Derived Directly from Observed Data

1. **CPO / Operator names (`70` distinct):** Collapse stray internal PDF/OCR spaces (`CORPORAT ION OF CHENNAI`, `corporatio n`, `Departmen t`, `Federatrio n`, `Plug &Go`) and normalise case/whitespace into `core.operators`.
2. **Govt/Private (`2` distinct):** `'Govt.'` -> `'govt'`, `'Private'` -> `'private'`.
3. **Coordinates:** Flag `lat == lon` (`104` rows), non-numeric strings (`'###########'`, `1` row), and out-of-India points (`12` rows with corrupted longitude `< 68`) to `staging.quarantine`. Keep `swapped` detection (`lat` in `68..98` and `lon` in `6..38`) ready for future files.
4. **Connector Type (`19` distinct):** Normalise single connectors (`LEV AC Charge point` -> `LEV_AC`, `Bharat AC-001` / `Bharat AC` -> `BHARAT_AC_001`, `Bharat DC-001` -> `BHARAT_DC_001`, `CCS` / `CCS-II` -> `CCS2`, `Type-II AC` / `Type II` -> `TYPE2`, `LEV DC...` -> `LEV_DC`, `CHAdeMO`/`CHADEMO` -> `CHADEMO`) and combo chargers (`Combo (CCS-II+CHAdeMO)`, `Combo (CCS-II + CHAdeMo + Type II)`, `Combo(CCS-II+Type-II)`, `Combo ( Bharat AC-001 + Type-II AC)` -> `COMBO_*`). Always preserve `raw_text_charger_type`.
5. **Ratings (`28` Charger Rating, `26` Connector Rating):** `Charger Rating` parses cleanly to numeric kW (`1.1`–`142`). `Connector Rating` contains `5` `+`-delimited combo strings (`60+60+22`, `50+50+22`, `30+30+22`, `50+22`, `3.3+7.4`); when `+`-delimited, leave scalar `connector_rating_kw = NULL`, preserve `raw_text_rating`, and log `multi_valued_connector_rating` count.
6. **No. of Connector (`3` distinct: `1`, `2`, `3`):** Parse strictly to integer (`> 0`).
