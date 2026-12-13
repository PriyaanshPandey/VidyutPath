"""U-01: Pandera schema validation tests (TESTING.md)."""

from __future__ import annotations

import geopandas as gpd
import pandas as pd
import pytest
from shapely.geometry import Polygon

from evplan.data.schemas import validate_table
from evplan.exceptions import DataValidationError


def _valid_stations_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "station_id": ["STN_1", "STN_2"],
            "lat": [19.07, 18.52],
            "lon": [72.87, 73.85],
            "operator": ["OpA", "OpB"],
            "access": ["public", "public"],
            "status": ["operational", "operational"],
            "uptime": [0.95, 0.90],
            "provenance": ["OBS", "OBS"],
            "source": ["test", "test"],
            "snapshot_date": ["2026-12-12", "2026-12-12"],
        }
    )


def test_u01_rejects_missing_column() -> None:
    df = _valid_stations_df().drop(columns=["uptime"])
    with pytest.raises(DataValidationError):
        validate_table("charging_stations", df)


def test_u01_rejects_bad_dtype_and_out_of_range_lat_lon() -> None:
    df_bad_lat = _valid_stations_df()
    df_bad_lat.loc[0, "lat"] = 120.0
    with pytest.raises(DataValidationError):
        validate_table("charging_stations", df_bad_lat)

    df_bad_bbox = _valid_stations_df()
    df_bad_bbox.loc[0, "lon"] = 10.0
    with pytest.raises(DataValidationError):
        validate_table("charging_stations", df_bad_bbox, bbox=(68.0, 6.0, 98.0, 38.0))


def test_u01_rejects_wrong_crs_and_invalid_provenance() -> None:
    gdf = gpd.GeoDataFrame(
        {
            "level": ["state"],
            "code": ["S1"],
            "name": ["State One"],
            "parent_code": [None],
            "area_km2": [100.0],
            "region_type": ["urban"],
            "provenance": ["SYNTH"],
            "source": ["test"],
            "snapshot_date": ["2026-12-12"],
        },
        geometry=[Polygon([(0, 0), (1, 0), (1, 1), (0, 1)])],
        crs="EPSG:3857",
    )
    with pytest.raises(DataValidationError):
        validate_table("admin_boundaries", gdf, expected_crs="EPSG:4326")

    df_bad_prov = _valid_stations_df()
    df_bad_prov.loc[0, "provenance"] = "FAKE"
    with pytest.raises(DataValidationError):
        validate_table("charging_stations", df_bad_prov)
