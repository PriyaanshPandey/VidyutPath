# URJA-X Assumptions & Limitations (Honest Disclosure)

Every planning parameter, mapping uncertainty, and upstream data boundary in the URJA-X PostgreSQL/PostGIS platform is recorded here (cross-referenced with `docs/OPEN_QUESTIONS.md`, `docs/ASSUMPTIONS.md`, and `docs/ev_reconciliation.md`). No missing numbers are fabricated silently.

---

## 1. Unverified Vehicle Class Mappings (`core.vehicle_class_map`)

- VAHAN State-by-Class file (`ev_state_totals.csv`, B3) reports **19 vehicle class codes**: `2-3N`, `2-3T`, `2WIC`, `2WN`, `2WT`, `3WIC`, `3WN`, `3WT`, `4WIC`, `HGV`, `HMV`, `HPV`, `LGV`, `LMV`, `LPV`, `MGV`, `MMV`, `MPV`, `OTH`.
- All 19 rows seeded into `core.vehicle_class_map` currently have **`verified = false`** (`docs/OPEN_QUESTIONS.md` `OQ-101`–`OQ-119`).
- **Key uncertainties & demand impact:**
  - **Transport vs. Non-Transport (`2WN` vs `2WT`, `LMV` vs `LPV`, `3WN` vs `3WT`):** Commercial fleets log substantially higher daily km and public fast-charging dependence than personal EVs; grouping them identically alters regional public kWh demand forecasts.
  - **Combi & Goods Classes (`2-3N`, `2-3T`, `HGV`, `HMV`, `LGV`, `MGV`, `MMV`, `MPV`):** `2-3N`/`2-3T` are mapped to `OTHER` and `MPV`/`HPV` to `BUS` as provisional placeholders; changing `LGV` (`4W`) or `MPV` (`BUS` vs `4W`) shifts connector mix recommendations (`AC_7_4` vs `DC_30`/`DC_60` vs heavy DC).
  - **`OTH` / `others` (`29,696` BOVs in F2 `ev_rto_bov_master.csv`):** Daily km and public-charging share for `OTHER` are unverified placeholders (`OQ-003`).

## 2. Unmapped & Medium-Confidence RTOs (`core.rto`)

- Out of **`1,372` RTOs** in `core.rto`:
  - **`1,246` RTOs** resolve to `core.districts` (`high` confidence: `1,158`; `medium` confidence: `206`, where newer LGD districts sometimes map to parent Census 2011 district shapes — `OQ-002`).
  - **`126` RTOs (`district_id IS NULL`)** remain intentionally unmapped rather than guessed, including **8 statewide/special `low`-confidence RTOs** (`DL13`, `DL51`, `DL52`, `DL53`, `KL15`, `HR70`, `PB1`, `HP62`, representing `56,351` BOVs — `OQ-001`) and unmatched district spelling variants awaiting human review in `data_lake/reference/district_alias_review.csv`.
- **Mitigation in DB:** `core.v_ev_by_district` restricts district-level attribution to confident mappings and emits an explicit **`UNMAPPED (RTO District Unassigned)`** remainder row per state so state totals stay conserved.

## 3. VAHAN Reconciliation: State Totals vs. RTO Sums & Pre-2014 Cumulative Counts

- Across all **36 States/UTs**, `F2 (sum of RTO total_bov) == F3 (state_totals.total_bov)` shows **`0` states exceeding the `5%` discrepancy threshold** (`0.000%` F2−F3 gap) and `0` per-RTO arithmetic mismatches (`docs/ev_reconciliation.md`).
- **Pre-2014 Registration Gap (`F1 cumulative_total_bov - F1 sum_2014_2026`):** `53,694` older BOV registrations across `905` RTOs occurred prior to 2014 (largest cumulative counts in Karnataka `9,972` / `1.91%`, Tamil Nadu `8,331` / `2.33%`, Maharashtra `5,802` / `0.98%`). Yearly growth models (`2014–2026`) exclude pre-2014 tail vehicles unless calibrated explicitly.
- **Partial Year (`2026`):** Year `2026` counts in `core.ev_registrations_yearly` carry `is_partial = true` alongside `as_of_date`.

## 4. Sources Without Open Unattended APIs

- Public portals (**MoRTH VAHAN**, **BEE EV-Yatra**, **NHAI / IHMCL FASTag**) use JSF viewstates, captchas, or session limits without documented unattended public REST APIs.
- URJA-X strictly prohibits automated bypassing or undocumented scraping (`docs/DATA_SOURCES.md` §8). In `pipeline/sources.yaml`, these sources use `type: manual_upload`: administrators drop verified manual CSV exports into `data_lake/inbox/<source>/` (or trigger via an authorized API endpoint URL configured later).
- Large reference files (129 MB `india_transmission_lines.geojson`, WorldPop GeoTIFF, VIIRS GeoTIFF) remain on disk in `data_lake/` rather than bloating PostgreSQL tables (`Hard Rule 7`).

## 5. Stale Data Windows & Operational Limits

- **Station Inactivation Policy:** Unseen stations increment `missed_refreshes` rather than getting deleted: `>= 3` misses -> `potentially_inactive`, `>= 6` misses -> `inactive`. Nodal-officer completions (`source = 'nodal_officer'`, `status = 'completed_new'`) remain exempt until corroborated and merged by a subsequent external refresh within 50 m.
- **Charger Text Parsing & Quarantine:** Free-text fields (`Types of Chargers Installed/ Connector`, `Charger Rating`, `Connector Rating`) preserve original strings in `raw_text_*`; rows failing India coordinate bounds, polygon state agreement, valid kW bounds (`0 < kW <= 1000`), or positive connector counts are quarantined in `staging.quarantine` (`2,606` rows quarantined in current dataset) rather than silently dropped.
- **IHMCL Monthly Traffic Coverage:** January 2026 captures `FULL_TRAFFIC` PCU counts, whereas the remaining 11 monthly CSVs capture `ANNUAL_PASS` scope with 19.1%–26.9% missing coordinates (`OQ-006`).
- **Placeholder Cost, Demand & Grid Headroom Parameters:** DISCOM feeder capacity (`spare_kw` from OSM power points, `OQ-005`) and techno-economic defaults in `config/params.yaml` and `config/costs.yaml` (`OQ-007`, `ASSUMPTIONS.md` `A-01`–`A-09`) remain labeled `ASSUM` / `PLACEHOLDER` pending utility/ARAI validation. DPRs generated by the worker strictly read DB values without synthesizing external figures.
