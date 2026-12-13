"""Build cached real-India candidate sites from OSM POIs, Electricity Grid, FASTag Traffic, and Rasters."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import rasterio
from scipy.spatial import cKDTree

from evplan.config.models import RunConfig

METERS_PER_DEG_LAT = 111.32 * 1000.0
SUBSAMPLE_POIS_PER_DISTRICT = 18


def _classify_poi(tags_str: Any) -> str:
    txt = str(tags_str or "").lower()
    if '"amenity"=>"fuel"' in txt or "fuel" in txt:
        return "fuel_pump"
    if '"amenity"=>"parking"' in txt or "parking" in txt:
        return "parking"
    if '"shop"=>"mall"' in txt or "mall" in txt or "supermarket" in txt:
        return "mall"
    return "default"


def _sample_raster_points(
    tif_path: Path, lons: np.ndarray, lats: np.ndarray, default: float
) -> np.ndarray:
    if not tif_path.exists() or len(lons) == 0:
        return np.full(len(lons), default, dtype=float)
    vals = np.full(len(lons), default, dtype=float)
    with rasterio.open(tif_path) as src:
        nodata = src.nodata
        coords = list(zip(lons.tolist(), lats.tolist(), strict=True))
        for idx, sample in enumerate(src.sample(coords)):
            v = float(sample[0])
            if np.isfinite(v) and (nodata is None or v != nodata) and v >= 0.0:
                vals[idx] = v
    return vals


def build_or_load_real_candidates(
    cfg: RunConfig,
    *,
    root_dir: Path,
    force_rebuild: bool = False,
) -> pd.DataFrame:
    """Load cached real-India POI candidates (or build once from workspace GIS/grid/traffic files)."""
    cache_path = root_dir / cfg.data_sources.snapshots_dir / "real_india_candidates.parquet"
    if cache_path.exists() and not force_rebuild:
        return pd.read_parquet(cache_path)

    pois_path = root_dir / cfg.data_sources.pois_gpkg
    dist_path = root_dir / cfg.data_sources.admin_boundaries_dir / "india_districts.geojson"
    states_path = root_dir / cfg.data_sources.admin_boundaries_dir / "india_states.geojson"
    elec_path = root_dir / cfg.data_sources.electricity_points_csv
    traf_path = root_dir / cfg.data_sources.traffic_csv
    pop_tif = root_dir / cfg.data_sources.population_tif
    ntl_tif = root_dir / cfg.data_sources.nightlights_tif

    states_gdf = gpd.read_file(states_path)[["shapeID", "shapeName", "geometry"]].rename(
        columns={"shapeID": "state_code", "shapeName": "state_name"}
    )
    dists_gdf = gpd.read_file(dist_path)[["shapeID", "shapeName", "geometry"]].rename(
        columns={"shapeID": "district_code", "shapeName": "district_name"}
    )
    # Attach parent state_code to each district using representative point spatial join
    dist_pts = dists_gdf.copy()
    dist_pts["geometry"] = dist_pts.geometry.representative_point()
    dist_with_state = gpd.sjoin(
        dist_pts,
        states_gdf[["state_code", "state_name", "geometry"]],
        how="left",
        predicate="within",
    )
    dists_gdf["state_code"] = dist_with_state["state_code"].fillna("").values
    dists_gdf["state_name"] = dist_with_state["state_name"].fillna("").values
    # Nearest fallback for any coastal border district
    missing_st = dists_gdf["state_code"] == ""
    if bool(missing_st.any()):
        nj = gpd.sjoin_nearest(
            dist_pts.loc[missing_st, ["district_code", "geometry"]].to_crs(epsg=3857),
            states_gdf[["state_code", "state_name", "geometry"]].to_crs(epsg=3857),
            how="left",
        )
        dists_gdf.loc[missing_st, "state_code"] = nj["state_code"].values
        dists_gdf.loc[missing_st, "state_name"] = nj["state_name"].values

    # Fast SQLite C-level WHERE query extracting real fuel pumps, parking, malls & charging hubs
    where_sql = (
        'other_tags LIKE \'%"amenity"=>"fuel"%\' '
        'OR other_tags LIKE \'%"amenity"=>"parking"%\' '
        'OR other_tags LIKE \'%"shop"=>"mall"%\' '
        'OR other_tags LIKE \'%"amenity"=>"bus_station"%\''
    )
    pois_gdf = pyogrio.read_dataframe(pois_path, where=where_sql)
    if pois_gdf.empty:
        pois_gdf = pyogrio.read_dataframe(pois_path, max_features=8000)

    pois_gdf["parcel_type"] = pois_gdf["other_tags"].map(_classify_poi)
    pois_gdf["site_name"] = (
        pois_gdf["name"]
        .fillna(pois_gdf["parcel_type"].str.replace("_", " ").str.title())
        .astype(str)
        .str.slice(0, 60)
    )
    pois_gdf["lon"] = pois_gdf.geometry.x.astype(float)
    pois_gdf["lat"] = pois_gdf.geometry.y.astype(float)

    joined = gpd.sjoin(
        pois_gdf[["osm_id", "site_name", "parcel_type", "lat", "lon", "geometry"]],
        dists_gdf[["district_code", "district_name", "state_code", "state_name", "geometry"]],
        how="inner",
        predicate="within",
    )

    # Cap per district cleanly keeping prioritized parcel types first, plus add district centroid fallback for any POI-empty districts
    priority_rank = {"fuel_pump": 0, "parking": 1, "mall": 2, "default": 3}
    joined["prio"] = joined["parcel_type"].map(priority_rank).fillna(3)
    joined = (
        joined.sort_values(["district_code", "prio", "site_name"])
        .groupby("district_code", as_index=False)
        .head(SUBSAMPLE_POIS_PER_DISTRICT)
        .reset_index(drop=True)
    )

    present_dists = set(joined["district_code"].astype(str))
    missing_dists = dists_gdf[~dists_gdf["district_code"].astype(str).isin(present_dists)]
    if not missing_dists.empty:
        rep = missing_dists.geometry.representative_point()
        fb_rows = pd.DataFrame(
            {
                "osm_id": [f"CENT_{d}" for d in missing_dists["district_code"]],
                "site_name": [f"{n} Town Hub" for n in missing_dists["district_name"]],
                "parcel_type": "default",
                "lat": rep.y.to_numpy(dtype=float),
                "lon": rep.x.to_numpy(dtype=float),
                "district_code": missing_dists["district_code"].astype(str).to_numpy(),
                "district_name": missing_dists["district_name"].astype(str).to_numpy(),
                "state_code": missing_dists["state_code"].astype(str).to_numpy(),
                "state_name": missing_dists["state_name"].astype(str).to_numpy(),
            }
        )
        cands = pd.concat(
            [
                joined[
                    [
                        "osm_id",
                        "site_name",
                        "parcel_type",
                        "lat",
                        "lon",
                        "district_code",
                        "district_name",
                        "state_code",
                        "state_name",
                    ]
                ],
                fb_rows,
            ],
            ignore_index=True,
        )
    else:
        cands = joined[
            [
                "osm_id",
                "site_name",
                "parcel_type",
                "lat",
                "lon",
                "district_code",
                "district_name",
                "state_code",
                "state_name",
            ]
        ].copy()

    lats = cands["lat"].to_numpy(dtype=float)
    lons = cands["lon"].to_numpy(dtype=float)
    mid_cos = np.cos(np.radians(22.0))
    cand_xy = np.column_stack([lats * METERS_PER_DEG_LAT, lons * METERS_PER_DEG_LAT * mid_cos])

    # Real Substation/Transformer Grid Distance via Electricity-Data cKDTree
    if elec_path.exists():
        elec_df = pd.read_csv(
            elec_path, usecols=["type", "latitude", "longitude"], low_memory=False
        ).dropna(subset=["latitude", "longitude"])
        sub_mask = elec_df["type"].astype(str).isin(["substation", "transformer", "plant"])
        if bool(sub_mask.any()):
            elec_df = elec_df[sub_mask]
        ex_xy = np.column_stack(
            [
                elec_df["latitude"].to_numpy(dtype=float) * METERS_PER_DEG_LAT,
                elec_df["longitude"].to_numpy(dtype=float) * METERS_PER_DEG_LAT * mid_cos,
            ]
        )
        tree_e = cKDTree(ex_xy)
        dist_m, _ = tree_e.query(cand_xy, k=1)
        cands["grid_dist_m"] = np.clip(dist_m, 25.0, 12.0 * 1000.0)
        cands["grid_known"] = True
    else:
        cands["grid_dist_m"] = 600.0
        cands["grid_known"] = False

    # Real Highway FASTag Traffic via IHMCL Toll Plazas cKDTree
    if traf_path.exists():
        t_df = pd.read_csv(traf_path).dropna(subset=["latitude", "longitude", "total_cnt"])
        txy = np.column_stack(
            [
                t_df["latitude"].to_numpy(dtype=float) * METERS_PER_DEG_LAT,
                t_df["longitude"].to_numpy(dtype=float) * METERS_PER_DEG_LAT * mid_cos,
            ]
        )
        tree_t = cKDTree(txy)
        tdist_m, tidx = tree_t.query(cand_xy, k=1)
        t_cnt = t_df["total_cnt"].to_numpy(dtype=float)[tidx]
        cands["nearest_toll_km"] = np.round(tdist_m / 1000.0, 2)
        cands["nearest_toll_daily_pcu"] = np.round(t_cnt / 30.0, 1)
        cands["traffic_proxy"] = np.where(tdist_m < 35.0 * 1000.0, t_cnt / 30.0, 0.0)
    else:
        cands["nearest_toll_km"] = 25.0
        cands["nearest_toll_daily_pcu"] = 0.0
        cands["traffic_proxy"] = 0.0

    # Sample real WorldPop 1km population density & VIIRS nightlights radiance
    cands["pop_density_km2"] = np.round(_sample_raster_points(pop_tif, lons, lats, 300.0), 1)
    cands["ntl_radiance"] = np.round(_sample_raster_points(ntl_tif, lons, lats, 5.0), 2)

    cands["spare_kw"] = np.where(
        cands["grid_dist_m"] <= 500.0, 120.0, np.where(cands["grid_dist_m"] <= 2000.0, 80.0, 45.0)
    )
    cands["bays_max"] = np.where(cands["parcel_type"].isin(["fuel_pump", "parking", "mall"]), 12, 8)
    cands["region_multiplier"] = np.clip(
        0.85 + 0.15 * np.log1p(cands["ntl_radiance"]) / 3.0, 0.85, 1.35
    )

    # Clean safe string IDs
    cands["site_id"] = [
        f"{re.sub(r'[^A-Za-z0-9]', '', str(dc))[-8:]}_{idx:05d}"
        for idx, dc in enumerate(cands["district_code"])
    ]
    cands["provenance"] = "OBS"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cands.to_parquet(cache_path, index=False)
    return cands
