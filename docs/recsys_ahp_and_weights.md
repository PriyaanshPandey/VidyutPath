# Phase 4 Site Scoring v2: AHP Pairwise Matrices, Entropy Weights & Prior Calibration

- **Runtime:** `116.60 s`
- **Scored rows (`core.site_scores`):** `490,102` across horizons `[2027, 2030]` (`245,051` candidates/horizon)
- **Eligible vs Excluded (latest horizon):** `26,005` eligible | `219,046` excluded (`{'GRID_UNREACHABLE': 196956, 'LAND_TYPE_RESTRICTED': 56488, 'TOO_FAR_FROM_ROAD': 39901, 'NEAR_EXISTING_STATION': 29878}`)
- **Optional `operator_prior` (LightGBM, H3 res-4 Spatial Block 5-Fold CV):** Out-of-fold ROC-AUC = `0.8075`, Brier score = `0.1611` *(reveals historical operator siting preference only — explicitly NOT commercial profitability or success; weight capped at `0.10`)*.

## 1. Regional Weight Breakdown (60% AHP + 40% Entropy + 0.10 Operator Prior)

### Region Type: `metro` (AHP Consistency Ratio `CR = 0.0066` < `0.10`)

| Criterion | AHP Weight | Shannon Entropy Weight | Final Blended Weight |
|---|---:|---:|---:|
| `demand_served_potential` | 0.2414 | 0.2087 | 0.2055 |
| `gap_relief` | 0.2414 | 0.0811 | 0.1596 |
| `policy_gap_closed` | 0.1339 | 0.4360 | 0.2292 |
| `traffic_exposure` | 0.0545 | 0.0621 | 0.0518 |
| `dwell_suitability` | 0.1261 | 0.0029 | 0.0692 |
| `grid_readiness` | 0.1261 | 0.1578 | 0.1249 |
| `site_accessibility` | 0.0765 | 0.0513 | 0.0598 |
| `operator_prior` | — | — | 0.1000 |

**AHP Pairwise Matrix (`metro`):**

| Criterion | `demand_s` | `gap_reli` | `policy_g` | `traffic_` | `dwell_su` | `grid_rea` | `site_acc` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `demand_served_potential` | 1.00 | 1.00 | 2.00 | 4.00 | 2.00 | 2.00 | 3.00 |
| `gap_relief` | 1.00 | 1.00 | 2.00 | 4.00 | 2.00 | 2.00 | 3.00 |
| `policy_gap_closed` | 0.50 | 0.50 | 1.00 | 3.00 | 1.00 | 1.00 | 2.00 |
| `traffic_exposure` | 0.25 | 0.25 | 0.33 | 1.00 | 0.50 | 0.50 | 0.50 |
| `dwell_suitability` | 0.50 | 0.50 | 1.00 | 2.00 | 1.00 | 1.00 | 2.00 |
| `grid_readiness` | 0.50 | 0.50 | 1.00 | 2.00 | 1.00 | 1.00 | 2.00 |
| `site_accessibility` | 0.33 | 0.33 | 0.50 | 2.00 | 0.50 | 0.50 | 1.00 |

### Region Type: `urban` (AHP Consistency Ratio `CR = 0.0026` < `0.10`)

| Criterion | AHP Weight | Shannon Entropy Weight | Final Blended Weight |
|---|---:|---:|---:|
| `demand_served_potential` | 0.2126 | 0.3093 | 0.2262 |
| `gap_relief` | 0.2126 | 0.1068 | 0.1533 |
| `policy_gap_closed` | 0.2126 | 0.2077 | 0.1896 |
| `traffic_exposure` | 0.0654 | 0.0944 | 0.0693 |
| `dwell_suitability` | 0.1156 | 0.0036 | 0.0637 |
| `grid_readiness` | 0.1156 | 0.2237 | 0.1430 |
| `site_accessibility` | 0.0654 | 0.0545 | 0.0549 |
| `operator_prior` | — | — | 0.1000 |

**AHP Pairwise Matrix (`urban`):**

| Criterion | `demand_s` | `gap_reli` | `policy_g` | `traffic_` | `dwell_su` | `grid_rea` | `site_acc` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `demand_served_potential` | 1.00 | 1.00 | 1.00 | 3.00 | 2.00 | 2.00 | 3.00 |
| `gap_relief` | 1.00 | 1.00 | 1.00 | 3.00 | 2.00 | 2.00 | 3.00 |
| `policy_gap_closed` | 1.00 | 1.00 | 1.00 | 3.00 | 2.00 | 2.00 | 3.00 |
| `traffic_exposure` | 0.33 | 0.33 | 0.33 | 1.00 | 0.50 | 0.50 | 1.00 |
| `dwell_suitability` | 0.50 | 0.50 | 0.50 | 2.00 | 1.00 | 1.00 | 2.00 |
| `grid_readiness` | 0.50 | 0.50 | 0.50 | 2.00 | 1.00 | 1.00 | 2.00 |
| `site_accessibility` | 0.33 | 0.33 | 0.33 | 1.00 | 0.50 | 0.50 | 1.00 |

### Region Type: `rural` (AHP Consistency Ratio `CR = 0.0026` < `0.10`)

| Criterion | AHP Weight | Shannon Entropy Weight | Final Blended Weight |
|---|---:|---:|---:|
| `demand_served_potential` | 0.1308 | 0.2629 | 0.1652 |
| `gap_relief` | 0.1308 | 0.0822 | 0.1002 |
| `policy_gap_closed` | 0.2446 | 0.4404 | 0.2906 |
| `traffic_exposure` | 0.0441 | 0.0820 | 0.0533 |
| `dwell_suitability` | 0.0743 | 0.0005 | 0.0403 |
| `grid_readiness` | 0.2446 | 0.0886 | 0.1640 |
| `site_accessibility` | 0.1308 | 0.0435 | 0.0863 |
| `operator_prior` | — | — | 0.1000 |

**AHP Pairwise Matrix (`rural`):**

| Criterion | `demand_s` | `gap_reli` | `policy_g` | `traffic_` | `dwell_su` | `grid_rea` | `site_acc` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `demand_served_potential` | 1.00 | 1.00 | 0.50 | 3.00 | 2.00 | 0.50 | 1.00 |
| `gap_relief` | 1.00 | 1.00 | 0.50 | 3.00 | 2.00 | 0.50 | 1.00 |
| `policy_gap_closed` | 2.00 | 2.00 | 1.00 | 5.00 | 3.00 | 1.00 | 2.00 |
| `traffic_exposure` | 0.33 | 0.33 | 0.20 | 1.00 | 0.50 | 0.20 | 0.33 |
| `dwell_suitability` | 0.50 | 0.50 | 0.33 | 2.00 | 1.00 | 0.33 | 0.50 |
| `grid_readiness` | 2.00 | 2.00 | 1.00 | 5.00 | 3.00 | 1.00 | 2.00 |
| `site_accessibility` | 1.00 | 1.00 | 0.50 | 3.00 | 2.00 | 0.50 | 1.00 |

### Region Type: `highway` (AHP Consistency Ratio `CR = 0.0017` < `0.10`)

| Criterion | AHP Weight | Shannon Entropy Weight | Final Blended Weight |
|---|---:|---:|---:|
| `demand_served_potential` | 0.1192 | 0.2797 | 0.1650 |
| `gap_relief` | 0.1192 | 0.1372 | 0.1138 |
| `policy_gap_closed` | 0.2291 | 0.2068 | 0.1982 |
| `traffic_exposure` | 0.2291 | 0.1558 | 0.1798 |
| `dwell_suitability` | 0.1192 | 0.0259 | 0.0737 |
| `grid_readiness` | 0.0650 | 0.1579 | 0.0920 |
| `site_accessibility` | 0.1192 | 0.0367 | 0.0776 |
| `operator_prior` | — | — | 0.1000 |

**AHP Pairwise Matrix (`highway`):**

| Criterion | `demand_s` | `gap_reli` | `policy_g` | `traffic_` | `dwell_su` | `grid_rea` | `site_acc` |
|---|---:|---:|---:|---:|---:|---:|---:|
| `demand_served_potential` | 1.00 | 1.00 | 0.50 | 0.50 | 1.00 | 2.00 | 1.00 |
| `gap_relief` | 1.00 | 1.00 | 0.50 | 0.50 | 1.00 | 2.00 | 1.00 |
| `policy_gap_closed` | 2.00 | 2.00 | 1.00 | 1.00 | 2.00 | 3.00 | 2.00 |
| `traffic_exposure` | 2.00 | 2.00 | 1.00 | 1.00 | 2.00 | 3.00 | 2.00 |
| `dwell_suitability` | 1.00 | 1.00 | 0.50 | 0.50 | 1.00 | 2.00 | 1.00 |
| `grid_readiness` | 0.50 | 0.50 | 0.33 | 0.33 | 0.50 | 1.00 | 0.50 |
| `site_accessibility` | 1.00 | 1.00 | 0.50 | 0.50 | 1.00 | 2.00 | 1.00 |
