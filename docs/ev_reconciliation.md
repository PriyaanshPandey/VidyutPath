# VAHAN EV Registrations Reconciliation Report

- **Data Quality Run ID:** `d611e932-954e-4227-b62b-da81df1042f5`
- **F1 (`ev_rto_bov_yearly.csv`):** `1,372` RTO rows
- **F2 (`ev_rto_bov_master.csv`):** `1,372` RTO rows
- **F3 (`ev_state_totals.csv`):** `36` State/UT rows
- **F4 (`rto_district_mapping.csv`):** `1,372` RTO mapping rows

## 1. RTO-to-District Mapping Summary
- **Total RTOs in `core.rto`:** `1,372`
- **Mapped to `district_id` (`high` / `medium` resolved):** `1,246`
- **Unmapped (`district_id IS NULL` — low-confidence or unresolved district):** `126`
- **By confidence:** `{'high': 1158, 'medium': 206, 'low': 8}`

## 2. Check 1 & Check 2 — Per-RTO Internal Arithmetic
- **F2 (`two_wheeler + three_wheeler + four_wheeler + bus + others == total_bov`):** `0` mismatches out of `1,372` RTOs.
- **F1 (`sum(y2014..y2026) == sum_2014_2026`):** `0` mismatches out of `1,372` RTOs.
- **F1 `cumulative_total_bov - sum_2014_2026` (pre-2014 registrations):** `53,694` BOVs across `905` RTOs.

## 3. Check 3 — State Totals (F1/F2 RTO Sum vs. F3 State Total)
- **States flagged (`|gap| > 5%` between F2 RTO sum and F3 state total):** `0`

### Worst 10 Gaps (Ordered by `|F2 - F3|`, then `|pre-2014 gap|`)

| State | F1 Cumul. | F1 2014–26 | F2 RTO Sum | F3 State Total | F2−F3 Gap | F2−F3 % | Pre-2014 (F1 Cumul − 2014–26) | Flag >5% |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Karnataka | 521,627 | 511,655 | 521,627 | 521,627 | 0 | 0.000% | 9,972 (1.91%) | no |
| Tamil Nadu | 356,966 | 348,635 | 356,966 | 356,966 | 0 | 0.000% | 8,331 (2.33%) | no |
| Maharashtra | 593,437 | 587,635 | 593,437 | 593,437 | 0 | 0.000% | 5,802 (0.98%) | no |
| West Bengal | 230,715 | 227,099 | 230,715 | 230,715 | 0 | 0.000% | 3,616 (1.57%) | no |
| Andhra Pradesh | 141,568 | 138,321 | 141,568 | 141,568 | 0 | 0.000% | 3,247 (2.29%) | no |
| Delhi | 386,256 | 383,017 | 386,256 | 386,256 | 0 | 0.000% | 3,239 (0.84%) | no |
| Madhya Pradesh | 238,478 | 235,639 | 238,478 | 238,478 | 0 | 0.000% | 2,839 (1.19%) | no |
| Uttar Pradesh | 1,313,546 | 1,310,776 | 1,313,546 | 1,313,546 | 0 | 0.000% | 2,770 (0.21%) | no |
| Gujarat | 236,355 | 233,732 | 236,355 | 236,355 | 0 | 0.000% | 2,623 (1.11%) | no |
| Kerala | 221,826 | 219,291 | 221,826 | 221,826 | 0 | 0.000% | 2,535 (1.14%) | no |

### All 36 States/UTs Reconciliation Table

| State | F1 Cumul. | F1 2014–26 | F2 RTO Sum | F3 State Total | F3 Class Sum | F2−F3 Gap | F2−F3 % | Flag >5% |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| Uttar Pradesh | 1,313,546 | 1,310,776 | 1,313,546 | 1,313,546 | 1,313,546 | 0 | 0.000% | no |
| Maharashtra | 593,437 | 587,635 | 593,437 | 593,437 | 593,437 | 0 | 0.000% | no |
| Karnataka | 521,627 | 511,655 | 521,627 | 521,627 | 521,627 | 0 | 0.000% | no |
| Bihar | 410,488 | 410,182 | 410,488 | 410,488 | 410,488 | 0 | 0.000% | no |
| Delhi | 386,256 | 383,017 | 386,256 | 386,256 | 386,256 | 0 | 0.000% | no |
| Tamil Nadu | 356,966 | 348,635 | 356,966 | 356,966 | 356,966 | 0 | 0.000% | no |
| Rajasthan | 337,835 | 336,188 | 337,835 | 337,835 | 337,835 | 0 | 0.000% | no |
| Telangana | 309,215 | 308,890 | 309,215 | 309,215 | 309,215 | 0 | 0.000% | no |
| Assam | 299,000 | 298,936 | 299,000 | 299,000 | 299,000 | 0 | 0.000% | no |
| Madhya Pradesh | 238,478 | 235,639 | 238,478 | 238,478 | 238,478 | 0 | 0.000% | no |
| Gujarat | 236,355 | 233,732 | 236,355 | 236,355 | 236,355 | 0 | 0.000% | no |
| West Bengal | 230,715 | 227,099 | 230,715 | 230,715 | 230,715 | 0 | 0.000% | no |
| Kerala | 221,826 | 219,291 | 221,826 | 221,826 | 221,826 | 0 | 0.000% | no |
| Odisha | 149,010 | 147,378 | 149,010 | 149,010 | 149,010 | 0 | 0.000% | no |
| Andhra Pradesh | 141,568 | 138,321 | 141,568 | 141,568 | 141,568 | 0 | 0.000% | no |
| Haryana | 135,552 | 135,296 | 135,552 | 135,552 | 135,552 | 0 | 0.000% | no |
| Chhattisgarh | 122,806 | 121,877 | 122,806 | 122,806 | 122,806 | 0 | 0.000% | no |
| Punjab | 101,543 | 99,738 | 101,543 | 101,543 | 101,543 | 0 | 0.000% | no |
| Jharkhand | 95,189 | 94,879 | 95,189 | 95,189 | 95,189 | 0 | 0.000% | no |
| Uttarakhand | 83,955 | 83,723 | 83,955 | 83,955 | 83,955 | 0 | 0.000% | no |
| Jammu & Kashmir | 37,365 | 37,317 | 37,365 | 37,365 | 37,365 | 0 | 0.000% | no |
| Tripura | 34,953 | 34,947 | 34,953 | 34,953 | 34,953 | 0 | 0.000% | no |
| Goa | 29,921 | 29,780 | 29,921 | 29,921 | 29,921 | 0 | 0.000% | no |
| Chandigarh | 18,994 | 18,984 | 18,994 | 18,994 | 18,994 | 0 | 0.000% | no |
| Puducherry | 10,164 | 9,376 | 10,164 | 10,164 | 10,164 | 0 | 0.000% | no |
| Himachal Pradesh | 4,939 | 4,896 | 4,939 | 4,939 | 4,939 | 0 | 0.000% | no |
| Manipur | 2,626 | 2,615 | 2,626 | 2,626 | 2,626 | 0 | 0.000% | no |
| Meghalaya | 2,029 | 2,021 | 2,029 | 2,029 | 2,029 | 0 | 0.000% | no |
| Mizoram | 1,808 | 1,793 | 1,808 | 1,808 | 1,808 | 0 | 0.000% | no |
| Dadra and Nagar Haveli and Daman and Diu | 797 | 760 | 797 | 797 | 797 | 0 | 0.000% | no |
| Andaman & Nicobar | 283 | 275 | 283 | 283 | 283 | 0 | 0.000% | no |
| Arunachal Pradesh | 141 | 129 | 141 | 141 | 141 | 0 | 0.000% | no |
| Lakshadweep | 138 | 71 | 138 | 138 | 138 | 0 | 0.000% | no |
| Ladakh | 94 | 94 | 94 | 94 | 94 | 0 | 0.000% | no |
| Nagaland | 80 | 70 | 80 | 80 | 80 | 0 | 0.000% | no |
| Sikkim | 27 | 17 | 27 | 27 | 27 | 0 | 0.000% | no |

## 4. Check 4 — Cross-File RTO Presence
- **RTO keys in F1:** `1372` | **F2:** `1372` | **F4:** `1372`
- **In F1 not F2:** `0`
- **In F2 not F1:** `0`
- **In F2 not F4:** `0`
- **In F4 not F2:** `0`
