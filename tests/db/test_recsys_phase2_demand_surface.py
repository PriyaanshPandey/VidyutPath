"""Phase 2 RecSys tests: dasymetric hex conservation, corridor segments, get_demand(), and map exports."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import text

from db.connection import get_engine
from evplan.recsys.demand_surface import compute_dasymetric_hex_weights, get_demand
from evplan.recsys.schemas import load_demand_weights

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_dasymetric_hex_weights_conserve_unity_and_handle_zero_district() -> None:
    w_cfg = load_demand_weights()
    df = pd.DataFrame(
        [
            {
                "h3_r8": "h1",
                "district_id": "D1",
                "pop_density": 100.0,
                "nightlights": 1.0,
                "road_km": 1.0,
                "poi_count": 0.0,
            },
            {
                "h3_r8": "h2",
                "district_id": "D1",
                "pop_density": 5000.0,
                "nightlights": 20.0,
                "road_km": 10.0,
                "poi_count": 15.0,
            },
            {
                "h3_r8": "h3",
                "district_id": "D2",
                "pop_density": 0.0,
                "nightlights": 0.0,
                "road_km": 0.0,
                "poi_count": 0.0,
            },
            {
                "h3_r8": "h4",
                "district_id": "D2",
                "pop_density": 0.0,
                "nightlights": 0.0,
                "road_km": 0.0,
                "poi_count": 0.0,
            },
        ]
    )
    out = compute_dasymetric_hex_weights(df, w_cfg)
    d1 = out[out["district_id"] == "D1"]
    d2 = out[out["district_id"] == "D2"]
    assert math.isclose(float(d1["weight_share"].sum()), 1.0, abs_tol=1e-9)
    assert math.isclose(float(d2["weight_share"].sum()), 1.0, abs_tol=1e-9)
    assert float(d1[d1["h3_r8"] == "h2"]["weight_share"].iloc[0]) > float(
        d1[d1["h3_r8"] == "h1"]["weight_share"].iloc[0]
    )
    assert math.isclose(float(d2["weight_share"].iloc[0]), 0.5, abs_tol=1e-9)


def test_demand_surface_conservation_and_get_demand_api() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        exists = conn.execute(text("SELECT to_regclass('core.demand_hex');")).scalar_one()
        if exists is None:
            pytest.skip("core.demand_hex not migrated yet")

        total_hex = int(conn.execute(text("SELECT COUNT(*) FROM core.demand_hex;")).scalar_one())
        total_corr = int(
            conn.execute(text("SELECT COUNT(*) FROM core.demand_corridor_seg;")).scalar_one()
        )
        if total_hex == 0 or total_corr == 0:
            pytest.skip("Demand surface tables empty; run python -m evplan.recsys.demand_surface")

        # 1. Uncertainty monotonicity & non-negativity across ALL rows
        bad_hex = int(
            conn.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM core.demand_hex
                    WHERE demand_kwh_day < 0
                       OR uncertainty_low < 0
                       OR uncertainty_low > demand_kwh_day + 1e-6
                       OR demand_kwh_day > uncertainty_high + 1e-6;
                    """
                )
            ).scalar_one()
        )
        assert bad_hex == 0

        bad_corr = int(
            conn.execute(
                text(
                    """
                    SELECT COUNT(*)
                    FROM core.demand_corridor_seg
                    WHERE pcu <= 0
                       OR kwh_day < 0
                       OR uncertainty_low > kwh_day + 1e-6
                       OR kwh_day > uncertainty_high + 1e-6;
                    """
                )
            ).scalar_one()
        )
        assert bad_corr == 0

        # 2. Exact weight_share conservation per district (< 0.1% tolerance across all 735 districts)
        bad_weight_dists = int(
            conn.execute(
                text(
                    """
                    SELECT COUNT(*) FROM (
                        SELECT district_id, SUM(weight_share) AS wsum
                        FROM core.demand_hex
                        WHERE horizon_year = 2026
                        GROUP BY district_id
                        HAVING ABS(SUM(weight_share) - 1.0) > 0.001
                    ) t;
                    """
                )
            ).scalar_one()
        )
        assert bad_weight_dists == 0

        # 3. 2026 exact EV count conservation against VAHAN core.v_ev_by_district (< 0.1%)
        bad_ev_cons = int(
            conn.execute(
                text(
                    """
                    WITH vahan AS (
                        SELECT district_id, SUM(ev_count)::double precision AS v_total
                        FROM core.v_ev_by_district
                        WHERE is_unmapped = false AND district_id IS NOT NULL
                        GROUP BY district_id
                    ),
                    hex AS (
                        SELECT district_id,
                               SUM(ev_demand_2w + ev_demand_3w + ev_demand_4w + ev_demand_bus_truck) AS h_total
                        FROM core.demand_hex
                        WHERE horizon_year = 2026
                        GROUP BY district_id
                    )
                    SELECT COUNT(*)
                    FROM vahan v
                    JOIN hex h ON h.district_id = v.district_id
                    WHERE v.v_total > 0
                      AND ABS(h.h_total - v.v_total) / v.v_total > 0.001;
                    """
                )
            ).scalar_one()
        )
        assert bad_ev_cons == 0

    # 4. get_demand() function across 2027 & 2030 and scenarios
    d27_base = get_demand("Maharashtra", "Pune", 2027, "base", engine=eng)
    d30_cons = get_demand("Maharashtra", "Pune", 2030, "conservative", engine=eng)
    d30_base = get_demand("Maharashtra", "Pune", 2030, "base", engine=eng)
    d30_opt = get_demand("Maharashtra", "Pune", 2030, "optimistic", engine=eng)
    assert d27_base["urban_kwh_day"] > 0
    assert d27_base["corridor_kwh_day"] > 0
    assert d30_cons["total_kwh_day"] <= d30_base["total_kwh_day"] <= d30_opt["total_kwh_day"]
    assert d30_base["total_evs"] > d27_base["total_evs"]

    # 5. Metro & Rural GeoJSON exports exist and contain valid Features
    for rel in (
        "data/quality/demand_map_metro_bangalore_2030.geojson",
        "data/quality/demand_map_rural_barmer_2030.geojson",
    ):
        gj_path = REPO_ROOT / rel
        if not gj_path.exists():
            pytest.skip(f"{rel} not exported yet; run with --export-maps")
        gj = json.loads(gj_path.read_text(encoding="utf-8"))
        assert gj["type"] == "FeatureCollection"
        layers = {f["properties"]["layer"] for f in gj["features"]}
        assert "demand_hex" in layers
        assert "demand_corridor_seg" in layers
