"""Phase 3 RecSys tests: E2SFCA monotonicity, synthetic corridor/urban gap detection, and 36-state scorecard."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString, Polygon
from sqlalchemy import text

from db.connection import get_engine
from evplan.recsys.access import compute_e2sfca_access, compute_policy_compliance
from evplan.recsys.schemas import load_recsys_policy


def test_e2sfca_monotonicity_adding_station_never_increases_gap_score() -> None:
    policy = load_recsys_policy()
    hex_df = pd.DataFrame(
        [
            {
                "h3_r8": "h1",
                "state_id": "S1",
                "state": "Maharashtra",
                "district_id": "D1",
                "district": "Pune",
                "lat": 18.5204,
                "lon": 73.8567,
                "demand_2w3w": 400.0,
                "demand_4w": 300.0,
                "demand_hw": 100.0,
                "demand_total": 800.0,
            },
            {
                "h3_r8": "h2",
                "state_id": "S1",
                "state": "Maharashtra",
                "district_id": "D1",
                "district": "Pune",
                "lat": 18.5280,
                "lon": 73.8620,
                "demand_2w3w": 350.0,
                "demand_4w": 250.0,
                "demand_hw": 80.0,
                "demand_total": 680.0,
            },
            {
                "h3_r8": "h3",
                "state_id": "S1",
                "state": "Maharashtra",
                "district_id": "D1",
                "district": "Pune",
                "lat": 18.7000,
                "lon": 74.0000,
                "demand_2w3w": 200.0,
                "demand_4w": 150.0,
                "demand_hw": 50.0,
                "demand_total": 400.0,
            },
        ]
    )

    stations_1 = pd.DataFrame(
        [
            {
                "station_id": "ST_1",
                "lat": 18.5210,
                "lon": 73.8570,
                "s_2w_3w_kwh_day": 150.0,
                "s_4w_kwh_day": 400.0,
                "s_highway_kwh_day": 400.0,
            }
        ]
    )
    stations_2 = pd.concat(
        [
            stations_1,
            pd.DataFrame(
                [
                    {
                        "station_id": "ST_2",
                        "lat": 18.5275,
                        "lon": 73.8615,
                        "s_2w_3w_kwh_day": 200.0,
                        "s_4w_kwh_day": 600.0,
                        "s_highway_kwh_day": 600.0,
                    }
                ]
            ),
        ],
        ignore_index=True,
    )

    res_0 = compute_e2sfca_access(hex_df, stations_1.iloc[0:0], policy).sort_values("h3_r8")
    res_1 = compute_e2sfca_access(hex_df, stations_1, policy).sort_values("h3_r8")
    res_2 = compute_e2sfca_access(hex_df, stations_2, policy).sort_values("h3_r8")

    # Adding station 1 and station 2 must NEVER decrease accessibility or increase gap_score
    assert np.all(res_1["accessibility"].to_numpy() >= res_0["accessibility"].to_numpy() - 1e-9)
    assert np.all(res_2["accessibility"].to_numpy() >= res_1["accessibility"].to_numpy() - 1e-9)
    assert np.all(res_1["gap_score"].to_numpy() <= res_0["gap_score"].to_numpy() + 1e-9)
    assert np.all(res_2["gap_score"].to_numpy() <= res_1["gap_score"].to_numpy() + 1e-9)
    # Nearby hex h2 strictly improves after ST_2 is added
    h2_gap_1 = float(res_1[res_1["h3_r8"] == "h2"]["gap_score"].iloc[0])
    h2_gap_2 = float(res_2[res_2["h3_r8"] == "h2"]["gap_score"].iloc[0])
    assert h2_gap_2 < h2_gap_1


def test_synthetic_policy_compliance_detects_known_urban_and_corridor_gaps(tmp_path: Path) -> None:
    policy = load_recsys_policy()

    # Build a synthetic ~135 km West->East trunk corridor across lat=20.0, lon=75.0..76.30
    corr_gdf = gpd.GeoDataFrame(
        {
            "osm_id": ["999"],
            "name": ["Test Express Corridor"],
            "highway": ["trunk"],
            "other_tags": ['"ref"=>"NH_TEST"'],
        },
        geometry=[LineString([(75.00, 20.00), (76.30, 20.00)])],
        crs="EPSG:4326",
    )
    corr_path = tmp_path / "test_corr.gpkg"
    corr_gdf.to_file(corr_path, driver="GPKG", layer="lines")

    states_gdf = gpd.GeoDataFrame(
        {"state_id": ["ST_TEST"], "state": ["TestState"]},
        geometry=[Polygon([(74.5, 19.5), (76.5, 19.5), (76.5, 20.5), (74.5, 20.5)])],
        crs="EPSG:4326",
    )

    # Two populated urban cells separated by ~11 km -> one has a station, one does not
    urban_hex_df = pd.DataFrame(
        [
            {
                "h3_r8": "u1",
                "state_id": "ST_TEST",
                "state": "TestState",
                "lat": 20.00,
                "lon": 75.05,
                "demand_kwh_day": 900.0,
            },
            {
                "h3_r8": "u2",
                "state_id": "ST_TEST",
                "state": "TestState",
                "lat": 20.00,
                "lon": 75.18,
                "demand_kwh_day": 850.0,
            },
        ]
    )
    # Station placed ONLY in u1 and slightly NORTH (left of W->E corridor -> covers left ~0..5km, leaving right & >25km gap!)
    stations_df = pd.DataFrame(
        [
            {
                "station_id": "S_COV",
                "lat": 20.0005,
                "lon": 75.05,
                "is_hdv": False,
            }
        ]
    )

    gaps, scorecard = compute_policy_compliance(
        urban_hex_df=urban_hex_df,
        stations_df=stations_df,
        corridors_path=corr_path,
        states_gdf=states_gdf,
        policy=policy,
    )
    assert len(scorecard) == 1
    sc = scorecard[0]
    assert sc["urban_cells_total"] == 2
    assert sc["urban_cells_covered"] == 1
    assert sc["urban_grid_pct_covered"] == 50.0
    assert sc["urban_gap_count"] == 1
    # ~135 km trunk with 1 non-HDV station on left has >25km highway gaps AND >100km HDV gaps on both carriageways
    assert sc["highway_gap_count"] >= 2
    assert sc["highway_km_non_compliant"] > 100.0
    assert sc["hdv_gap_count"] == 2
    assert sc["hdv_km_non_compliant"] > 200.0


def test_live_phase3_scorecard_and_gap_hex_acceptance() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        exists = conn.execute(text("SELECT to_regclass('core.gap_hex');")).scalar_one()
        if exists is None:
            pytest.skip("core.gap_hex not migrated yet")

        sc_cnt = int(
            conn.execute(
                text("SELECT COUNT(*) FROM core.policy_compliance_scorecard;")
            ).scalar_one()
        )
        gh_cnt = int(conn.execute(text("SELECT COUNT(*) FROM core.gap_hex;")).scalar_one())
        pg_cnt = int(conn.execute(text("SELECT COUNT(*) FROM core.policy_gaps;")).scalar_one())
        if sc_cnt == 0 or gh_cnt == 0:
            pytest.skip("Phase 3 tables empty; run python -m evplan.recsys.access")

        assert sc_cnt == 36
        assert gh_cnt > 100000
        assert pg_cnt > 0

        bad_gap = int(
            conn.execute(
                text(
                    "SELECT COUNT(*) FROM core.gap_hex WHERE gap_score < 0 OR gap_score > 1 OR accessibility < 0 OR rank_in_district < 1;"
                )
            ).scalar_one()
        )
        assert bad_gap == 0

        bad_sc = int(
            conn.execute(
                text(
                    "SELECT COUNT(*) FROM core.policy_compliance_scorecard WHERE urban_grid_pct_covered < 0 OR urban_grid_pct_covered > 100 OR highway_km_non_compliant < 0;"
                )
            ).scalar_one()
        )
        assert bad_sc == 0
