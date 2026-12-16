# Candidate Universe v2 Quality Report (`core.candidate_sites_v2`)

- **Runtime:** `184.73 s`
- **Raw extracted candidates:** `305,179`
- **Quarantined outside India (`staging.quarantine`):** `166`
- **Corridor virtual points added (no POI within 500 m):** `57,938`
- **Urban fill POIs added (unserved H3 res-8 demand hexes):** `13,375`
- **Final deduplicated `core.candidate_sites_v2` rows:** `245,051`
- **Coverage:** `36` States/UTs | `735` Districts

## 1. Counts by Source & POI Type

| Primary Source | Rows |
|---|---:|
| `india_fuel_pumps` | 99,828 |
| `osm_corridors_5km` | 56,378 |
| `osm_hospital` | 37,292 |
| `osm_rest_food` | 24,323 |
| `osm_urban_fill` | 13,228 |
| `osm_mall` | 6,561 |
| `osm_bus_depot` | 3,118 |
| `osm_parking` | 1,910 |
| `osm_fuel` | 1,858 |
| `osm_transit` | 555 |

| POI Type | Rows |
|---|---:|
| `fuel_pump` | 101,686 |
| `corridor_virtual` | 56,378 |
| `hospital` | 37,292 |
| `rest_area_food` | 24,323 |
| `urban_fill_poi` | 13,228 |
| `mall` | 6,561 |
| `bus_depot` | 3,118 |
| `parking` | 1,910 |
| `transit_station` | 555 |

## 2. Hard-Filter Flag Counts (All Rows Preserved)

| Flag | True Count | False Count |
|---|---:|---:|
| `is_in_india` | 245,051 | 0 |
| `is_near_road` | 205,150 | 39,901 |
| `is_not_duplicate_of_station` | 215,173 | 29,878 |
| `grid_reachable` | 48,095 | 196,956 |
| `land_type_ok` | 188,563 | 56,488 |

## 3. Enrichment Null Rates

| Column | Null Rate (%) |
|---|---:|
| `state_id` | 0.000% |
| `district_id` | 0.000% |
| `grid_dist_m` | 0.000% |
| `spare_kw` | 0.000% |
| `nearest_toll_km` | 0.000% |
| `traffic_proxy` | 0.000% |
| `pop_density` | 0.000% |
| `nightlights` | 0.000% |
| `road_class` | 0.000% |
| `dist_to_road_m` | 0.000% |
| `dist_to_existing_station_m` | 0.000% |

## 4. State-Wise Candidate Counts

| State/UT | Candidates |
|---|---:|
| Maharashtra | 26,303 |
| Uttar Pradesh | 22,442 |
| Tamil Nadu | 20,984 |
| Kerala | 19,727 |
| Karnataka | 19,209 |
| Rajasthan | 17,404 |
| Madhya Pradesh | 16,879 |
| Gujarat | 14,680 |
| Andhra Pradesh | 12,681 |
| Telangana | 10,139 |
| Punjab | 8,416 |
| Haryana | 7,334 |
| West Bengal | 7,181 |
| Bihar | 6,876 |
| Odisha | 5,954 |
| Jharkhand | 4,390 |
| Chhattisgarh | 4,191 |
| Assam | 4,120 |
| Uttarakhand | 2,532 |
| Himachal Pradesh | 2,453 |
| Delhi | 2,176 |
| Jammu & Kashmir | 1,745 |
| Goa | 1,744 |
| Arunachal Pradesh | 844 |
| Manipur | 727 |
| Meghalaya | 713 |
| Nagaland | 587 |
| Ladakh | 526 |
| Mizoram | 453 |
| Puducherry | 430 |
| Tripura | 371 |
| Sikkim | 263 |
| Chandigarh | 219 |
| Andaman & Nicobar | 198 |
| Dadra and Nagar Haveli and Daman and Diu | 135 |
| Lakshadweep | 25 |
