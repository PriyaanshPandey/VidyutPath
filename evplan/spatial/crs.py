"""Coordinate reference system utilities (DATA_DICTIONARY, METHODOLOGY §5)."""

from __future__ import annotations

import geopandas as gpd
from shapely.geometry.base import BaseGeometry

STORAGE_CRS = "EPSG:4326"
INDIA_LCC_CRS = "EPSG:7755"


def utm_crs_for_point(lat: float, lon: float) -> str:
    """Return the local WGS84 UTM EPSG string for a (lat, lon) coordinate."""
    zone = int((lon + 180.0) // 6.0) + 1
    hemi = "326" if lat >= 0.0 else "327"
    return f"EPSG:{hemi}{zone:02d}"


def utm_crs_for_geometry(geom: BaseGeometry) -> str:
    """Return the local WGS84 UTM EPSG string at the geometry's representative point."""
    pt = geom.representative_point()
    return utm_crs_for_point(float(pt.y), float(pt.x))


def to_metric(gdf: gpd.GeoDataFrame, *, metric_crs: str | None = None) -> gpd.GeoDataFrame:
    """Project a GeoDataFrame to a metric CRS (local UTM by default, else supplied CRS)."""
    if gdf.empty:
        return gdf.to_crs(metric_crs or INDIA_LCC_CRS)
    if metric_crs is not None:
        return gdf.to_crs(metric_crs)
    union_geom = gdf.geometry.union_all()
    return gdf.to_crs(utm_crs_for_geometry(union_geom))


def to_storage(gdf: gpd.GeoDataFrame, *, storage_crs: str = STORAGE_CRS) -> gpd.GeoDataFrame:
    """Reproject a GeoDataFrame back to EPSG:4326 storage CRS."""
    return gdf.to_crs(storage_crs)
