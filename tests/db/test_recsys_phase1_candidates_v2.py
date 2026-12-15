"""Phase 1 RecSys tests: schema, 3-sample-district audit, dedupe priority, corridor side, and nationwide acceptance."""

from __future__ import annotations

import pandas as pd
import pytest
from sqlalchemy import text

from db.connection import get_engine
from evplan.recsys.candidates_v2 import deduplicate_candidates_v2, stable_candidate_id_v2
from evplan.recsys.schemas import load_recsys_policy


def test_dedupe_priority_keeps_fuel_over_parking_and_merges_sources() -> None:
    policy = load_recsys_policy()
    df = pd.DataFrame(
        [
            {
                "lat": 18.52040,
                "lon": 73.85670,
                "poi_type": "parking",
                "poi_name": "Civic Parking",
                "source": "osm_parking",
                "state_id": "S1",
                "state": "Maharashtra",
                "district_id": "D1",
                "district": "Pune",
                "needs_manual_check": False,
                "other_tags": "",
            },
            {
                "lat": 18.52065,  # ~28 m away (< 75 m)
                "lon": 73.85680,
                "poi_type": "fuel_pump",
                "poi_name": "HPCL Pump",
                "source": "india_fuel_pumps",
                "state_id": "S1",
                "state": "Maharashtra",
                "district_id": "D1",
                "district": "Pune",
                "needs_manual_check": False,
                "other_tags": "",
            },
            {
                "lat": 18.52500,  # ~500 m away (> 75 m)
                "lon": 73.86000,
                "poi_type": "mall",
                "poi_name": "City Mall",
                "source": "osm_mall",
                "state_id": "S1",
                "state": "Maharashtra",
                "district_id": "D1",
                "district": "Pune",
                "needs_manual_check": False,
                "other_tags": "",
            },
        ]
    )
    out = deduplicate_candidates_v2(
        df,
        radius_m=policy.candidate_v2.cluster_dedupe_radius_m,
        priority_map=policy.candidate_v2.poi_type_priority,
    )
    assert len(out) == 2
    fuel_row = out[out["poi_type"] == "fuel_pump"].iloc[0]
    assert set(fuel_row["sources"]) == {"india_fuel_pumps", "osm_parking"}
    assert stable_candidate_id_v2(18.52065, 73.85680, "india_fuel_pumps") == stable_candidate_id_v2(
        18.520654, 73.856804, "INDIA_FUEL_PUMPS"
    )


def test_candidate_sites_v2_nationwide_acceptance_and_three_sample_districts() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        exists = conn.execute(text("SELECT to_regclass('core.candidate_sites_v2');")).scalar_one()
        if exists is None:
            pytest.skip("core.candidate_sites_v2 not migrated yet")

        total = int(
            conn.execute(text("SELECT COUNT(*) FROM core.candidate_sites_v2;")).scalar_one()
        )
        if total == 0:
            pytest.skip(
                "core.candidate_sites_v2 is empty; run python -m evplan.recsys.candidates_v2"
            )

        # 1. Legacy core.candidate_sites must remain untouched (7,278 rows)
        legacy_cnt = int(
            conn.execute(text("SELECT COUNT(*) FROM core.candidate_sites;")).scalar_one()
        )
        assert legacy_cnt == 7278

        # 2. Nationwide scale >= 50,000 and all 36 states/UTs represented
        assert total >= 50000, f"Expected >= 50,000 candidates, got {total}"
        states_cnt = int(
            conn.execute(
                text("SELECT COUNT(DISTINCT state_id) FROM core.candidate_sites_v2;")
            ).scalar_one()
        )
        assert states_cnt == 36, f"Expected all 36 states, got {states_cnt}"

        # 3. Zero candidates outside India
        bad_india = int(
            conn.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM core.candidate_sites_v2
                    WHERE NOT is_in_india
                       OR lat < 6.0 OR lat > 37.5 OR lon < 68.0 OR lon > 97.6;
                    """
                )
            ).scalar_one()
        )
        assert bad_india == 0

        # 4. Enrichment null rates < 5% for key features
        key_cols = [
            "state_id",
            "district_id",
            "grid_dist_m",
            "spare_kw",
            "nearest_toll_km",
            "traffic_proxy",
            "pop_density",
            "nightlights",
            "road_class",
            "dist_to_road_m",
            "dist_to_existing_station_m",
        ]
        for col in key_cols:
            null_cnt = int(
                conn.execute(
                    text(f"SELECT COUNT(*) FROM core.candidate_sites_v2 WHERE {col} IS NULL;")
                ).scalar_one()
            )
            null_pct = (100.0 * null_cnt) / total
            assert null_pct < 5.0, f"Column {col} null rate {null_pct:.2f}% >= 5%"

        # 5. Three sample districts (diverse urban, metro, semi-urban corridor districts)
        sample_districts = ["Pune", "Bangalore", "Varanasi"]
        rows = (
            conn.execute(
                text(
                    """
                    SELECT
                        district,
                        COUNT(*) AS total,
                        COUNT(*) FILTER (WHERE poi_type = 'fuel_pump') AS fuel_cnt,
                        COUNT(*) FILTER (WHERE is_near_road) AS near_road_cnt,
                        COUNT(*) FILTER (WHERE grid_reachable) AS grid_ok_cnt,
                        COUNT(*) FILTER (WHERE road_side IN ('left', 'right', 'center')) AS side_tagged_cnt,
                        COUNT(*) FILTER (WHERE chainage_km IS NOT NULL) AS chainage_cnt,
                        COUNT(*) FILTER (WHERE is_not_duplicate_of_station) AS non_dup_sta_cnt
                    FROM core.candidate_sites_v2
                    WHERE district = ANY(:dnames)
                    GROUP BY district
                    ORDER BY district;
                    """
                ),
                {"dnames": sample_districts},
            )
            .mappings()
            .fetchall()
        )
        assert len(rows) == 3, f"Expected 3 sample districts, got {rows}"
        for r in rows:
            assert int(r["total"]) >= 50, (
                f"Too few candidates in sample district {r['district']}: {r}"
            )
            assert int(r["fuel_cnt"]) > 0
            assert int(r["near_road_cnt"]) > 0
            assert int(r["grid_ok_cnt"]) > 0
            assert int(r["side_tagged_cnt"]) > 0
            assert int(r["chainage_cnt"]) > 0
            assert int(r["non_dup_sta_cnt"]) > 0
