"""H3 spatial cell builder, raster covariate aggregation, and demand downscaling (METHODOLOGY §3.4, §5)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import rasterio
from scipy.spatial import cKDTree
from shapely.geometry import MultiPolygon, Polygon
from sklearn.ensemble import GradientBoostingRegressor

from evplan.data.schemas import validate_table

DownscaleModel = Literal["pop_proportional", "log_linear", "gbm"]


def _polygon_to_h3(geom: Polygon | MultiPolygon, resolution: int) -> set[str]:
    cells: set[str] = set()
    polys = [geom] if isinstance(geom, Polygon) else list(geom.geoms)
    for poly in polys:
        if poly.is_empty:
            continue
        outer = [(float(y), float(x)) for x, y in poly.exterior.coords]
        holes = [[(float(y), float(x)) for x, y in ring.coords] for ring in poly.interiors]
        try:
            h3_poly = h3.LatLngPoly(outer, *holes) if holes else h3.LatLngPoly(outer)
            cells.update(h3.polygon_to_cells(h3_poly, resolution))
        except Exception:
            pass
    if not cells and not geom.is_empty:
        pt = geom.representative_point()
        cells.add(h3.latlng_to_cell(float(pt.y), float(pt.x), resolution))
    return cells


def _sample_raster_at_points(
    raster_path: Path | str,
    lats: np.ndarray,
    lons: np.ndarray,
) -> np.ndarray:
    if len(lats) == 0:
        return np.zeros(0, dtype=float)
    coords = list(zip(lons.tolist(), lats.tolist(), strict=False))
    with rasterio.open(raster_path) as src:
        nodata = src.nodata
        vals = np.array([float(v[0]) for v in src.sample(coords)], dtype=float)
    if nodata is not None:
        vals = np.where(np.isclose(vals, float(nodata)), 0.0, vals)
    vals = np.where(np.isfinite(vals) & (vals > 0.0), vals, 0.0)
    return vals


def build_cells(
    regions_gdf: gpd.GeoDataFrame,
    *,
    resolution: int = 8,
    pop_raster_path: Path | str | None = None,
    ntl_raster_path: Path | str | None = None,
    roads_gdf: gpd.GeoDataFrame | None = None,
    pois_gdf: gpd.GeoDataFrame | None = None,
    road_nodes_df: pd.DataFrame | None = None,
    provenance: str = "OBS",
    source: str = "evplan.spatial.build_cells",
    snapshot_date: str = "2026-12-12",
) -> pd.DataFrame:
    """Build H3 cells inside region polygons with population, NTL residual, road length, and POIs."""
    region_col = "code" if "code" in regions_gdf.columns else "region_code"
    rows: list[dict[str, Any]] = []
    seen_cells: set[str] = set()

    for _, reg in regions_gdf.iterrows():
        r_code = str(reg[region_col])
        geom = reg.geometry
        if geom is None or geom.is_empty:
            continue
        cell_ids = _polygon_to_h3(geom, resolution)
        for cid in sorted(cell_ids):
            if cid in seen_cells:
                continue
            seen_cells.add(cid)
            clat, clon = h3.cell_to_latlng(cid)
            rows.append(
                {
                    "h3_id": cid,
                    "region_code": r_code,
                    "lat": float(clat),
                    "lon": float(clon),
                    "pop": 0.0,
                    "ntl": 0.0,
                    "ntl_resid": 0.0,
                    "road_len_km": 0.0,
                    "poi_count": 0,
                    "centroid_node": None,
                    "provenance": provenance,
                    "source": source,
                    "snapshot_date": snapshot_date,
                }
            )

    cells_df = pd.DataFrame(rows)
    if cells_df.empty:
        return cells_df

    lats = cells_df["lat"].to_numpy(dtype=float)
    lons = cells_df["lon"].to_numpy(dtype=float)

    if pop_raster_path is not None and Path(pop_raster_path).exists():
        # WorldPop density is ppl/km2; scale by H3 cell area
        dens = _sample_raster_at_points(pop_raster_path, lats, lons)
        areas_km2 = np.array(
            [h3.cell_area(cid, unit="km^2") for cid in cells_df["h3_id"]], dtype=float
        )
        cells_df["pop"] = dens * areas_km2

    if ntl_raster_path is not None and Path(ntl_raster_path).exists():
        cells_df["ntl"] = _sample_raster_at_points(ntl_raster_path, lats, lons)

    # NTL residual after population: ntl ~ a + b * log1p(pop) (METHODOLOGY §3.4)
    pop_x = np.log1p(cells_df["pop"].to_numpy(dtype=float))
    ntl_y = cells_df["ntl"].to_numpy(dtype=float)
    if len(cells_df) >= 3 and float(np.std(pop_x)) > 1e-9:
        slope, intercept = np.polyfit(pop_x, ntl_y, 1)
        cells_df["ntl_resid"] = ntl_y - (intercept + slope * pop_x)
    else:
        cells_df["ntl_resid"] = ntl_y - float(np.mean(ntl_y))

    # Aggregate road length per H3 cell via segment midpoint + metric length
    if roads_gdf is not None and not roads_gdf.empty:
        roads_metric = roads_gdf.to_crs("EPSG:7755")
        lengths_km = roads_metric.geometry.length.to_numpy(dtype=float) / 1000.0
        mids = roads_gdf.to_crs("EPSG:4326").geometry.representative_point()
        road_h3 = [h3.latlng_to_cell(float(pt.y), float(pt.x), resolution) for pt in mids]
        road_agg = (
            pd.DataFrame({"h3_id": road_h3, "road_len_km": lengths_km})
            .groupby("h3_id")["road_len_km"]
            .sum()
        )
        cells_df["road_len_km"] = cells_df["h3_id"].map(road_agg).fillna(0.0).astype(float)

    # Aggregate POI count per H3 cell
    if pois_gdf is not None and not pois_gdf.empty:
        pois_4326 = (
            pois_gdf.to_crs("EPSG:4326")
            if isinstance(pois_gdf, gpd.GeoDataFrame) and pois_gdf.crs is not None
            else pois_gdf
        )
        if isinstance(pois_4326, gpd.GeoDataFrame):
            pts = pois_4326.geometry.representative_point()
            poi_h3 = [h3.latlng_to_cell(float(pt.y), float(pt.x), resolution) for pt in pts]
        else:
            poi_h3 = [
                h3.latlng_to_cell(float(la), float(lo), resolution)
                for la, lo in zip(pois_4326["lat"], pois_4326["lon"], strict=False)
            ]
        poi_agg = pd.Series(poi_h3).value_counts()
        cells_df["poi_count"] = cells_df["h3_id"].map(poi_agg).fillna(0).astype(int)

    # Snap cell centroids to nearest road node
    if road_nodes_df is not None and not road_nodes_df.empty:
        cells_df["centroid_node"] = snap_points_to_nodes(lats, lons, road_nodes_df)

    validated, _ = validate_table("h3_cells", cells_df)
    return validated


def snap_points_to_nodes(
    lats: np.ndarray,
    lons: np.ndarray,
    nodes_df: pd.DataFrame,
) -> list[Any]:
    """Snap (lat, lon) coordinates to nearest road node IDs via ECEF/cos-scaled KD-tree."""
    mean_lat = float(np.mean(lats)) if len(lats) else 20.0
    cos_lat = np.cos(np.radians(mean_lat))
    node_xy = np.column_stack(
        [
            nodes_df["lat"].to_numpy(dtype=float),
            nodes_df["lon"].to_numpy(dtype=float) * cos_lat,
        ]
    )
    query_xy = np.column_stack([lats, lons * cos_lat])
    tree = cKDTree(node_xy)
    _, idxs = tree.query(query_xy, k=1)
    node_ids = nodes_df["node_id"].tolist()
    return [node_ids[int(i)] for i in idxs]


def fit_downscale_weights(
    cells_df: pd.DataFrame,
    target_demand: np.ndarray,
    *,
    model: DownscaleModel = "log_linear",
    seed: int | None = None,
) -> tuple[np.ndarray, dict[str, float]]:
    """Fit cell downscaling weights against known cell demand (used in NB05 planted truth)."""
    pop = np.maximum(cells_df["pop"].to_numpy(dtype=float), 0.0)
    ntl_pos = np.maximum(cells_df["ntl_resid"].to_numpy(dtype=float), 0.0)
    road = np.maximum(cells_df["road_len_km"].to_numpy(dtype=float), 0.0)
    poi = np.maximum(cells_df["poi_count"].to_numpy(dtype=float), 0.0)
    feats = np.column_stack([np.log1p(pop), np.log1p(ntl_pos), np.log1p(road), np.log1p(poi)])

    if model == "pop_proportional":
        raw = pop.copy()
        info: dict[str, float] = {"gamma_pop": 1.0}
    elif model == "log_linear":
        y_log = np.log1p(np.maximum(target_demand, 0.0))
        x_mat = np.column_stack([np.ones(len(cells_df)), feats])
        beta, *_ = np.linalg.lstsq(x_mat, y_log, rcond=None)
        raw = np.expm1(np.clip(x_mat @ beta, 0.0, 20.0))
        info = {
            "intercept": float(beta[0]),
            "gamma_pop": float(beta[1]),
            "gamma_ntl_resid": float(beta[2]),
            "gamma_road": float(beta[3]),
            "gamma_poi": float(beta[4]),
        }
    elif model == "gbm":
        gbm = GradientBoostingRegressor(n_estimators=60, max_depth=3, random_state=seed)
        gbm.fit(feats, np.maximum(target_demand, 0.0))
        raw = np.maximum(gbm.predict(feats), 0.0)
        info = {"r2_train": float(gbm.score(feats, np.maximum(target_demand, 0.0)))}
    else:
        raise ValueError(f"Unsupported downscale model: {model}")

    total = float(np.sum(raw))
    weights = raw / total if total > 0.0 else np.full(len(cells_df), 1.0 / max(1, len(cells_df)))
    return weights, info


def assign_cell_demand(
    cells_df: pd.DataFrame,
    region_demand_by_group: pd.DataFrame,
    *,
    model: DownscaleModel = "pop_proportional",
    gammas: dict[str, float] | None = None,
    dirichlet_xi: float | None = None,
    seed: int | None = None,
) -> pd.DataFrame:
    """Allocate regional group demand D_{c,g} across H3 cells preserving invariant I5 exactly.

    `region_demand_by_group` requires columns: `region_code`, `group`, `demand_kwh_day`.
    """
    if cells_df.empty:
        return pd.DataFrame(columns=["h3_id", "region_code", "group", "demand_kwh_day", "weight"])

    rng = np.random.default_rng(seed) if dirichlet_xi is not None else None
    g_map = gammas or {
        "pop": 1.0,
        "ntl_resid": 0.2,
        "road_len_km": 0.25,
        "poi_count": 0.25,
    }

    records: list[dict[str, Any]] = []
    for r_code, grp_cells in cells_df.groupby("region_code", sort=False):
        r_dem = region_demand_by_group[region_demand_by_group["region_code"] == r_code]
        if r_dem.empty:
            continue

        if model == "pop_proportional":
            score = np.maximum(grp_cells["pop"].to_numpy(dtype=float), 0.0)
        elif model in ("log_linear", "gbm"):
            score = (
                np.power(
                    1.0 + np.maximum(grp_cells["pop"].to_numpy(dtype=float), 0.0),
                    g_map.get("pop", 1.0),
                )
                * np.power(
                    1.0 + np.maximum(grp_cells["ntl_resid"].to_numpy(dtype=float), 0.0),
                    g_map.get("ntl_resid", 0.2),
                )
                * np.power(
                    1.0 + np.maximum(grp_cells["road_len_km"].to_numpy(dtype=float), 0.0),
                    g_map.get("road_len_km", 0.25),
                )
                * np.power(
                    1.0 + np.maximum(grp_cells["poi_count"].to_numpy(dtype=float), 0.0),
                    g_map.get("poi_count", 0.25),
                )
            )
        else:
            raise ValueError(f"Unsupported downscale model: {model}")

        s_sum = float(np.sum(score))
        base_w = score / s_sum if s_sum > 0.0 else np.full(len(grp_cells), 1.0 / len(grp_cells))

        cell_ids = grp_cells["h3_id"].tolist()
        for _, drow in r_dem.iterrows():
            grp_name = str(drow["group"])
            d_total = float(drow["demand_kwh_day"])
            w = base_w.copy()
            if rng is not None and dirichlet_xi is not None and len(w) > 1:
                alpha = np.maximum(w * float(dirichlet_xi), 1e-4)
                w = rng.dirichlet(alpha)
            alloc = d_total * w
            for cid, wi, di in zip(cell_ids, w.tolist(), alloc.tolist(), strict=False):
                records.append(
                    {
                        "h3_id": cid,
                        "region_code": r_code,
                        "group": grp_name,
                        "weight": float(wi),
                        "demand_kwh_day": float(di),
                    }
                )

    return pd.DataFrame(records)
