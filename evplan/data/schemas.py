"""Pandera validation schemas for D1-D15 (DATA_DICTIONARY.md, IMPLEMENTATION_GUIDELINES §4).

Severity levels:
- `error` rules raise `DataValidationError` and block pipeline execution.
- `warn` rules record issues into the dataset quality report without blocking.
"""

from __future__ import annotations

from typing import Any

import geopandas as gpd
import pandas as pd
from pandera.errors import SchemaError, SchemaErrors
from pandera.pandas import Check, Column, DataFrameSchema

from evplan.exceptions import DataValidationError

PROVENANCE_VALUES = ["OBS", "FCST", "ASSUM", "MODEL", "SYNTH"]
VEHICLE_CATEGORIES = ["2W", "3W", "4W", "BUS", "LCV"]
COMPAT_GROUPS = ["LEV", "LMV", "HD"]
REGION_TYPES = ["urban", "peri_urban", "rural", "village"]


def _provenance_columns() -> dict[str, Column]:
    return {
        "provenance": Column(str, Check.isin(PROVENANCE_VALUES), nullable=False),
        "source": Column(str, Check.str_length(min_value=1), nullable=False),
        "snapshot_date": Column(str, Check.str_length(min_value=8), nullable=False),
    }


D1_EV_REGISTRATIONS_SCHEMA = DataFrameSchema(
    {
        "state_code": Column(str, Check.str_length(min_value=1), nullable=False),
        "region_code": Column(str, Check.str_length(min_value=1), nullable=False),
        "category": Column(str, Check.isin(VEHICLE_CATEGORIES), nullable=False),
        "fuel_class": Column(str, nullable=False),
        "year": Column(int, Check.ge(2014), nullable=False),
        "registrations": Column(int, Check.ge(0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D2_EV_FORECAST_SCHEMA = DataFrameSchema(
    {
        "state_code": Column(str, Check.str_length(min_value=1), nullable=False),
        "category": Column(str, Check.isin(VEHICLE_CATEGORIES), nullable=False),
        "year": Column(int, Check.ge(2020), nullable=False, coerce=True),
        "scenario": Column(str, Check.isin(["low", "base", "high"]), nullable=False),
        "registrations_cumulative": Column(int, Check.ge(0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D3_CHARGING_STATIONS_SCHEMA = DataFrameSchema(
    {
        "station_id": Column(str, Check.str_length(min_value=1), unique=True, nullable=False),
        "lat": Column(float, Check.in_range(-90.0, 90.0), nullable=False, coerce=True),
        "lon": Column(float, Check.in_range(-180.0, 180.0), nullable=False, coerce=True),
        "operator": Column(str, nullable=False),
        "access": Column(str, Check.isin(["public", "semi", "private"]), nullable=False),
        "status": Column(str, Check.isin(["operational", "planned", "unknown"]), nullable=False),
        "uptime": Column(float, Check.in_range(0.0, 1.0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D3_CHARGER_UNITS_SCHEMA = DataFrameSchema(
    {
        "unit_id": Column(str, Check.str_length(min_value=1), unique=True, nullable=False),
        "station_id": Column(str, Check.str_length(min_value=1), nullable=False),
        "charger_type": Column(str, Check.str_length(min_value=1), nullable=False),
        "power_kw": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        "connector": Column(str, nullable=False),
        "count": Column(int, Check.ge(1), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D4_ADMIN_BOUNDARIES_SCHEMA = DataFrameSchema(
    {
        "level": Column(str, Check.isin(["state", "district", "city"]), nullable=False),
        "code": Column(str, Check.str_length(min_value=1), nullable=False),
        "name": Column(str, Check.str_length(min_value=1), nullable=False),
        "parent_code": Column(str, nullable=True),
        "area_km2": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        "region_type": Column(str, Check.isin(REGION_TYPES), nullable=False),
        **_provenance_columns(),
    },
    strict=False,
)

D5_ROAD_EDGES_SCHEMA = DataFrameSchema(
    {
        "u": Column(object, nullable=False),
        "v": Column(object, nullable=False),
        "key": Column(int, Check.ge(0), nullable=False, coerce=True),
        "highway": Column(str, nullable=False),
        "length_m": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        "speed_kph": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        "oneway": Column(bool, nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D5_ROAD_NODES_SCHEMA = DataFrameSchema(
    {
        "node_id": Column(object, nullable=False),
        "lat": Column(float, Check.in_range(-90.0, 90.0), nullable=False, coerce=True),
        "lon": Column(float, Check.in_range(-180.0, 180.0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D6_H3_CELLS_SCHEMA = DataFrameSchema(
    {
        "h3_id": Column(str, Check.str_length(min_value=1), unique=True, nullable=False),
        "region_code": Column(str, Check.str_length(min_value=1), nullable=False),
        "pop": Column(float, Check.ge(0.0), nullable=False, coerce=True),
        "ntl": Column(float, nullable=False, coerce=True),
        "ntl_resid": Column(float, nullable=False, coerce=True),
        "road_len_km": Column(float, Check.ge(0.0), nullable=False, coerce=True),
        "poi_count": Column(int, Check.ge(0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D8_POIS_SCHEMA = DataFrameSchema(
    {
        "poi_id": Column(str, Check.str_length(min_value=1), unique=True, nullable=False),
        "category": Column(str, nullable=False),
        "lat": Column(float, Check.in_range(-90.0, 90.0), nullable=False, coerce=True),
        "lon": Column(float, Check.in_range(-180.0, 180.0), nullable=False, coerce=True),
        "dwell_minutes_prior": Column(float, Check.ge(0.0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D9_GRID_ASSETS_SCHEMA = DataFrameSchema(
    {
        "asset_id": Column(str, Check.str_length(min_value=1), nullable=False),
        "type": Column(str, nullable=False),
        "voltage_kv": Column(float, Check.ge(0.0), nullable=True, coerce=True),
        "capacity_kva": Column(float, Check.ge(0.0), nullable=True, coerce=True),
        "completeness_flag": Column(bool, nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D10_LAND_PARCELS_SCHEMA = DataFrameSchema(
    {
        "site_id": Column(str, Check.str_length(min_value=1), unique=True, nullable=False),
        "lat": Column(float, Check.in_range(-90.0, 90.0), nullable=False, coerce=True),
        "lon": Column(float, Check.in_range(-180.0, 180.0), nullable=False, coerce=True),
        "parcel_type": Column(str, nullable=False),
        "area_m2": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        "bays_max": Column(int, Check.ge(1), nullable=False, coerce=True),
        "road_access": Column(bool, nullable=False, coerce=True),
        "grid_known": Column(bool, nullable=False, coerce=True),
        "p_grid": Column(float, Check.in_range(0.0, 1.0), nullable=False, coerce=True),
        "spare_kw": Column(float, Check.ge(0.0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D11_TRAFFIC_AADT_SCHEMA = DataFrameSchema(
    {
        "segment_id": Column(str, Check.str_length(min_value=1), nullable=False),
        "lat": Column(float, Check.in_range(-90.0, 90.0), nullable=False, coerce=True),
        "lon": Column(float, Check.in_range(-180.0, 180.0), nullable=False, coerce=True),
        "aadt": Column(float, Check.ge(0.0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D12_COST_CATALOG_SCHEMA = DataFrameSchema(
    {
        "charger_type": Column(str, nullable=False),
        "unit_cost_inr": Column(float, Check.ge(0.0), nullable=False, coerce=True),
        "unit_cost_sigma": Column(float, Check.ge(0.0), nullable=False, coerce=True),
        "install_inr": Column(float, Check.ge(0.0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D13_VEHICLE_PARAMS_SCHEMA = DataFrameSchema(
    {
        "category": Column(str, Check.isin(VEHICLE_CATEGORIES), nullable=False),
        "daily_km": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        "kwh_per_km": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        "charge_eff": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        "group": Column(str, Check.isin(COMPAT_GROUPS), nullable=False),
        "session_energy_kwh": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        "home_share_prior": Column(float, Check.in_range(0.0, 1.0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D14_SCENARIOS_SCHEMA = DataFrameSchema(
    {
        "scenario": Column(str, Check.isin(["low", "base", "high"]), nullable=False),
        "fleet_growth_multiplier": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        "cost_multiplier": Column(float, Check.gt(0.0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

D15_URBANISATION_SCHEMA = DataFrameSchema(
    {
        "region_code": Column(str, Check.str_length(min_value=1), nullable=False),
        "urban_share": Column(float, Check.in_range(0.0, 1.0), nullable=False, coerce=True),
        "home_charging_share": Column(float, Check.in_range(0.0, 1.0), nullable=False, coerce=True),
        **_provenance_columns(),
    },
    strict=False,
)

SCHEMA_REGISTRY: dict[str, DataFrameSchema] = {
    "ev_registrations": D1_EV_REGISTRATIONS_SCHEMA,
    "ev_forecast": D2_EV_FORECAST_SCHEMA,
    "charging_stations": D3_CHARGING_STATIONS_SCHEMA,
    "charger_units": D3_CHARGER_UNITS_SCHEMA,
    "admin_boundaries": D4_ADMIN_BOUNDARIES_SCHEMA,
    "road_edges": D5_ROAD_EDGES_SCHEMA,
    "road_nodes": D5_ROAD_NODES_SCHEMA,
    "h3_cells": D6_H3_CELLS_SCHEMA,
    "pois": D8_POIS_SCHEMA,
    "grid_assets": D9_GRID_ASSETS_SCHEMA,
    "land_parcels": D10_LAND_PARCELS_SCHEMA,
    "traffic_aadt": D11_TRAFFIC_AADT_SCHEMA,
    "cost_catalog": D12_COST_CATALOG_SCHEMA,
    "vehicle_params": D13_VEHICLE_PARAMS_SCHEMA,
    "scenarios": D14_SCENARIOS_SCHEMA,
    "urbanisation_housing": D15_URBANISATION_SCHEMA,
}


def validate_table(
    name: str,
    df: pd.DataFrame,
    *,
    expected_crs: str | None = None,
    bbox: tuple[float, float, float, float] | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Validate a dataframe against its Pandera schema, CRS, and optional bbox.

    Raises `DataValidationError` on `error`-severity violations and returns
    `(validated_df, quality_summary)`.
    """
    if name not in SCHEMA_REGISTRY:
        raise DataValidationError(f"Unknown dataset schema: {name}", details={"table": name})
    schema = SCHEMA_REGISTRY[name]

    warnings: list[str] = []
    if isinstance(df, gpd.GeoDataFrame):
        if df.crs is None:
            raise DataValidationError(
                f"{name}: GeoDataFrame is missing CRS",
                details={"table": name},
            )
        if expected_crs is not None and str(df.crs).upper() != expected_crs.upper():
            raise DataValidationError(
                f"{name}: expected CRS {expected_crs}, got {df.crs}",
                details={"table": name, "expected_crs": expected_crs, "actual_crs": str(df.crs)},
            )
        invalid_geom = (~df.geometry.is_valid).sum()
        if invalid_geom > 0:
            raise DataValidationError(
                f"{name}: {invalid_geom} invalid geometries found",
                details={"table": name, "invalid_geometries": int(invalid_geom)},
            )

    if bbox is not None and {"lat", "lon"}.issubset(df.columns):
        min_lon, min_lat, max_lon, max_lat = bbox
        out_mask = (
            (df["lon"] < min_lon)
            | (df["lon"] > max_lon)
            | (df["lat"] < min_lat)
            | (df["lat"] > max_lat)
        )
        if bool(out_mask.any()):
            raise DataValidationError(
                f"{name}: {int(out_mask.sum())} coordinates fall outside bbox {bbox}",
                details={"table": name, "out_of_bbox_count": int(out_mask.sum()), "bbox": bbox},
            )

    try:
        validated = schema.validate(df, lazy=True)
    except (SchemaError, SchemaErrors) as exc:
        raise DataValidationError(
            f"{name}: schema validation failed: {exc}",
            details={"table": name, "error": str(exc)},
        ) from exc

    missing_pct = {
        str(col): round(float(validated[col].isna().mean() * 100.0), 3) for col in validated.columns
    }
    if any(pct > 0.0 for pct in missing_pct.values()):
        non_zero = {k: v for k, v in missing_pct.items() if v > 0.0}
        warnings.append(f"Nullable missing values present: {non_zero}")

    report: dict[str, Any] = {
        "table": name,
        "rows": int(len(validated)),
        "columns": list(map(str, validated.columns)),
        "missing_pct": missing_pct,
        "provenance_counts": (
            validated["provenance"].value_counts().to_dict()
            if "provenance" in validated.columns
            else {}
        ),
        "warnings": warnings,
        "status": "PASS",
    }
    return validated, report
