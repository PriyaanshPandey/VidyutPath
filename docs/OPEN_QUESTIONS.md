# Open Questions & Unverified Items

> **Rule:** Never invent data, mappings, or unit definitions. Any uncertain mapping, unit, or semantic interpretation is logged here and marked **`unverified`** until confirmed with primary evidence or domain stakeholders.

## 1. General Data & Model Open Questions

| ID | Dataset / Area | Item | Status | Details & Impact |
|---|---|---|---|---|
| OQ-001 | `EV-Population/vahan/rto_district_mapping.csv` | 8 `low`-confidence statewide/special RTOs (`DL13`, `DL51`, `DL52`, `DL53`, `KL15`, `HR70`, `PB1`, `HP62`) | `unverified` | Currently lack a 1:1 physical district mapping (`56,351` BOVs). Stored in `core.rto` with `district_id = NULL` or quarantined until authoritative state transport confirmation. |
| OQ-002 | `EV-Population/vahan/rto_district_mapping.csv` | 206 `medium`-confidence RTOs (2011 Census vs newer LGD districts) | `unverified` | Newly carved districts map to parent districts in some notes; needs reconciliation against `data/boundaries/india_districts.geojson` (`735` ADM2 shapes). |
| OQ-003 | `EV-Population/vahan/ev_rto_bov_master.csv` | `others` column (`29,696` BOVs across 79 VAHAN vehicle classes) | `unverified` | Mapped to `OTHER` in `core.ev_registrations_by_category`; charging demand profile (`daily_km`, `kwh_per_km`, `home_share`) for `OTHER` is unverified. |
| OQ-004 | `EV-Charger/india_ev_charging_raw.csv` | Multi-valued/free-text charger & connector ratings + missing uptime | `unverified` | Columns `"Types of Chargers Installed/ Connector"`, `"Charger Rating"`, and `"Connector Rating"` contain mixed units/delimiters; raw text is preserved in `core.charger_units`. Missing uptime uses `ASSUM` prior (`0.90`). |
| OQ-005 | `Electricity-Data/Points/india_electricity_final.csv` | Substation/transformer available feeder capacity (`spare_kw`) | `unverified` | Raw OSM power points lack DISCOM feeder headroom (`kVA` capacity). Distance-bucket heuristic in `real_candidates.py` is marked unverified until DISCOM data arrives. |
| OQ-006 | `Trafic data/ihmcl_monthly/*.csv` | `ANNUAL_PASS` vs `FULL_TRAFFIC` scaling across non-Jan months | `unverified` | 11 monthly files contain `ANNUAL_PASS` scope only with 19.1%–26.9% null coordinates; seasonality scaling assumes constant pass-to-total ratio across months. |
| OQ-007 | `config/params.yaml` & `config/costs.yaml` | Vehicle daily km, public charging share, civil/grid/equipment INR costs | `unverified` | All labeled `ASSUM placeholder` until sourced from ARAI/BEE/CPO/DISCOM schedules (`researchpaper.md` not yet provided). |

## 2. Unverified `core.vehicle_class_map` Guesses (VAHAN B3 `ev_state_totals.csv`)

Every row seeded by `db/seeds/seed_vehicle_class_map.py` has `verified = false` until human review confirms the VAHAN class code meaning and planning category (`2W` | `3W` | `4W` | `BUS` | `OTHER`):

| ID | `vehicle_class_code` | Best-Guess `category` | Best-Guess Description | Status | Uncertainty / Review Note |
|---|---|---|---|---|---|+++++++++++
| OQ-101 | `2-3N` | `OTHER` | 2/3-wheeler non-transport combi | `unverified` | Mixed 2W/3W vehicle class; unclear whether majority are 2W or 3W EVs. |
| OQ-102 | `2-3T` | `OTHER` | 2/3-wheeler transport combi | `unverified` | Mixed 2W/3W commercial combi class; needs VAHAN class definition check. |
| OQ-103 | `2WIC` | `2W` | Two-wheeler invalid carriage | `unverified` | Assumed `LEV` / `2W` charging compatibility. |
| OQ-104 | `2WN` | `2W` | Two-wheeler non-transport | `unverified` | Personal e-scooters/motorcycles. |
| OQ-105 | `2WT` | `2W` | Two-wheeler transport | `unverified` | Commercial delivery/taxi 2-wheelers (higher daily km than `2WN`, unverified split). |
| OQ-106 | `3WIC` | `3W` | Three-wheeler invalid carriage | `unverified` | Assumed `3W` charging profile. |
| OQ-107 | `3WN` | `3W` | Three-wheeler non-transport | `unverified` | Personal 3-wheelers. |
| OQ-108 | `3WT` | `3W` | Three-wheeler transport / e-rickshaw | `unverified` | Dominant BOV class in several states (e.g., UP); confirm whether cargo e-carts are included here. |
| OQ-109 | `4WIC` | `4W` | Four-wheeler invalid carriage | `unverified` | Assumed `4W` (`LMV`) compatibility. |
| OQ-110 | `HGV` | `OTHER` | Heavy goods vehicle | `unverified` | Heavy electric trucks; unclear whether to treat under `HD` (`BUS`/heavy DC) or `OTHER`. |
| OQ-111 | `HMV` | `OTHER` | Heavy motor vehicle | `unverified` | Could include both heavy goods trucks and buses. |
| OQ-112 | `HPV` | `BUS` | Heavy passenger vehicle / bus | `unverified` | Assumed electric buses (`BUS`); confirm if coaches/other heavy passenger vehicles differ. |
| OQ-113 | `LGV` | `4W` | Light goods vehicle | `unverified` | Light commercial goods EVs (`LCV` shares `LMV` chargers with `4W` in `config/charger_types.yaml`, but may differ from passenger `4W` demand). |
| OQ-114 | `LMV` | `4W` | Light motor vehicle | `unverified` | Personal electric cars/SUVs. |
| OQ-115 | `LPV` | `4W` | Light passenger vehicle | `unverified` | Cabs/vans/e-taxis; confirm if any 3-wheelers fall under `LPV` in VAHAN. |
| OQ-116 | `MGV` | `OTHER` | Medium goods vehicle | `unverified` | Medium commercial EV trucks; charging group (`LMV` vs `HD`) unverified. |
| OQ-117 | `MMV` | `OTHER` | Medium motor vehicle | `unverified` | Mixed medium commercial vehicles; category unverified. |
| OQ-118 | `MPV` | `BUS` | Medium passenger vehicle / minibus | `unverified` | Could be minibuses (`BUS`) or large passenger vans (`4W`); confirm VAHAN weight thresholds. |
| OQ-119 | `OTH` | `OTHER` | Other / unclassified VAHAN vehicles | `unverified` | Catch-all class; charging profile unknown. |
