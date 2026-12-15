"""Build, deduplicate, enrich, and hard-filter `core.candidate_sites_v2` (Phase 1 RecSys)."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import pyogrio
import rasterio
import shapely
from pyproj import Transformer
from scipy.spatial import cKDTree
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from evplan.recsys.schemas import PolicyRecsysConfig, load_recsys_policy

REPO_ROOT = Path(__file__).resolve().parents[2]
INDIA_LAT_MIN, INDIA_LAT_MAX = 6.0, 37.5
INDIA_LON_MIN, INDIA_LON_MAX = 68.0, 97.6
WGS84_TO_LCC = Transformer.from_crs("EPSG:4326", "EPSG:7755", always_xy=True)


@dataclass(frozen=True)
class CandidateV2BuildSummary:
    total_raw_extracted: int
    quarantined_outside_india: int
    candidates_before_dedupe: int
    corridor_virtual_added: int
    urban_fill_added: int
    candidates_after_dedupe: int
    states_covered: int
    districts_covered: int
    flagged_counts: dict[str, int]
    null_rates_pct: dict[str, float]
    by_source: dict[str, int]
    by_poi_type: dict[str, int]
    runtime_seconds: float
    report_path: str


def stable_candidate_id_v2(lat: float, lon: float, source: str) -> str:
    """Deterministic candidate_id from 5-decimal rounded lat/lon + primary source."""
    key = f"{round(float(lat), 5):.5f}|{round(float(lon), 5):.5f}|{source.strip().lower()}"
    return "CV2_" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def _classify_osm_pois(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Split OSM `india_pois.gpkg` into eligible POIs (source b) and remaining fallback POIs."""
    tags = df["other_tags"].fillna("").astype(str).str.lower()
    hw = df["highway"].fillna("").astype(str).str.lower()

    is_fuel = tags.str.contains('"amenity"=>"fuel"', regex=False)
    is_parking = tags.str.contains('"amenity"=>"parking"', regex=False)
    is_mall = tags.str.contains('"shop"=>"mall"', regex=False) | tags.str.contains(
        '"shop"=>"supermarket"', regex=False
    )
    is_bus = tags.str.contains('"amenity"=>"bus_station"', regex=False)
    is_transit = tags.str.contains('"public_transport"=>"station"', regex=False) | (
        tags.str.contains('"railway"=>', regex=False)
        & tags.str.contains('"station"|"halt"|"subway"', regex=True)
    )
    is_rest = (
        hw.isin(["rest_area", "services"])
        | tags.str.contains('"highway"=>"rest_area"', regex=False)
        | tags.str.contains('"highway"=>"services"', regex=False)
        | tags.str.contains(
            '"amenity"=>"food_court"|"amenity"=>"fast_food"|"amenity"=>"restaurant"|"amenity"=>"cafe"',
            regex=True,
        )
    )
    is_hospital = tags.str.contains('"amenity"=>"hospital"', regex=False)

    poi_type = np.full(len(df), "", dtype=object)
    source = np.full(len(df), "", dtype=object)

    # Apply in ascending priority order so higher-priority types win on multi-tagged nodes
    layers = [
        (is_hospital, "hospital", "osm_hospital"),
        (is_rest, "rest_area_food", "osm_rest_food"),
        (is_transit, "transit_station", "osm_transit"),
        (is_bus, "bus_depot", "osm_bus_depot"),
        (is_mall, "mall", "osm_mall"),
        (is_parking, "parking", "osm_parking"),
        (is_fuel, "fuel_pump", "osm_fuel"),
    ]
    for mask, ptype, src in layers:
        m = mask.to_numpy()
        poi_type[m] = ptype
        source[m] = src

    eligible_mask = poi_type != ""
    eligible = df.loc[eligible_mask, ["lat", "lon", "name", "other_tags"]].copy()
    eligible["poi_type"] = poi_type[eligible_mask]
    eligible["source"] = source[eligible_mask]
    eligible["poi_name"] = eligible["name"].fillna("").astype(str).str.strip()
    eligible.loc[eligible["poi_name"] == "", "poi_name"] = (
        eligible.loc[eligible["poi_name"] == "", "poi_type"]
        .str.replace("_", " ", regex=False)
        .str.title()
    )
    eligible["needs_manual_check"] = False

    # Fallback pool: named / tagged POIs not already matched above (used only if an H3-8 demand hex lacks candidates)
    fallback_mask = (~eligible_mask) & (
        df["name"].fillna("").astype(str).str.strip().ne("")
        | tags.str.contains('"amenity"=>|"shop"=>|"tourism"=>|"office"=>', regex=True)
    )
    fallback = df.loc[fallback_mask, ["lat", "lon", "name", "other_tags"]].copy()
    fallback["poi_name"] = fallback["name"].fillna("").astype(str).str.strip()
    fallback.loc[fallback["poi_name"] == "", "poi_name"] = "Urban Commercial POI"
    return (
        eligible[
            ["lat", "lon", "poi_type", "poi_name", "source", "needs_manual_check", "other_tags"]
        ],
        fallback[["lat", "lon", "poi_name", "other_tags"]],
    )


def _sample_raster_fast(
    tif_path: Path, lons: np.ndarray, lats: np.ndarray, default: float = 0.0
) -> np.ndarray:
    """Vectorized GeoTIFF band lookup returning array aligned with `(lons, lats)`."""
    if not tif_path.exists() or len(lons) == 0:
        return np.full(len(lons), default, dtype=np.float64)
    out = np.full(len(lons), default, dtype=np.float64)
    with rasterio.open(tif_path) as src:
        band = src.read(1)
        nodata = src.nodata
        rows, cols = rasterio.transform.rowcol(src.transform, lons, lats)
        rows_arr = np.asarray(rows, dtype=np.int64)
        cols_arr = np.asarray(cols, dtype=np.int64)
        valid = (
            (rows_arr >= 0)
            & (rows_arr < band.shape[0])
            & (cols_arr >= 0)
            & (cols_arr < band.shape[1])
        )
        sampled = np.full(len(lons), default, dtype=np.float64)
        sampled[valid] = band[rows_arr[valid], cols_arr[valid]].astype(np.float64)
        ok = np.isfinite(sampled) & (sampled >= 0.0)
        if nodata is not None and np.isfinite(nodata):
            ok &= sampled != float(nodata)
        out[ok] = sampled[ok]
    return out


def _build_corridor_points_and_samples(
    corridors_path: Path,
    policy: PolicyRecsysConfig,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Build (1) 5 km corridor sample points with chainage & tangent, (2) ~250 m dense corridor reference points."""
    classes = tuple(policy.candidate_v2.corridor_highway_classes)
    where_sql = "highway IN (" + ",".join(f"'{c}'" for c in classes) + ")"
    corr = pyogrio.read_dataframe(
        corridors_path,
        where=where_sql,
        columns=["osm_id", "name", "highway", "other_tags"],
    )
    if corr.empty:
        empty = pd.DataFrame(
            columns=[
                "x",
                "y",
                "lon",
                "lat",
                "tx",
                "ty",
                "chainage_km",
                "corridor_ref",
                "road_class",
            ]
        )
        return empty, empty.copy()

    # Extract ref cleanly from OSM hstore other_tags; fallback to highway name
    refs = corr["other_tags"].fillna("").str.extract(r'"ref"=>"([^"]+)"', expand=False)
    names = corr["name"].fillna("").astype(str).str.strip()
    corr_key = refs.fillna("").astype(str).str.strip()
    corr_key = corr_key.where(corr_key != "", names)
    corr["corridor_ref"] = corr_key.where(corr_key != "", corr["highway"].astype(str))
    corr["has_named_ref"] = corr_key.ne("")

    # Dense ~250 m reference vertices across ALL driving corridors for fast dist_to_road_m & road_side
    corr_proj = corr.to_crs("EPSG:7755")
    dense_geoms = shapely.segmentize(corr_proj.geometry.to_numpy(), max_segment_length=250.0)
    coords_xy, geom_idx = shapely.get_coordinates(dense_geoms, return_index=True)
    # Vectorized segment tangents along each original geometry
    shifted_prev = np.roll(geom_idx, 1)
    same_prev = (geom_idx == shifted_prev) & (np.arange(len(geom_idx)) > 0)
    shifted_next = np.roll(geom_idx, -1)
    same_next = (geom_idx == shifted_next) & (np.arange(len(geom_idx)) < len(geom_idx) - 1)

    tx = np.zeros(len(coords_xy), dtype=np.float64)
    ty = np.zeros(len(coords_xy), dtype=np.float64)
    # Forward diff where next vertex is same line; backward where at end vertex
    tx[same_next] = coords_xy[np.where(same_next)[0] + 1, 0] - coords_xy[same_next, 0]
    ty[same_next] = coords_xy[np.where(same_next)[0] + 1, 1] - coords_xy[same_next, 1]
    end_only = (~same_next) & same_prev
    tx[end_only] = coords_xy[end_only, 0] - coords_xy[np.where(end_only)[0] - 1, 0]
    ty[end_only] = coords_xy[end_only, 1] - coords_xy[np.where(end_only)[0] - 1, 1]
    t_norm = np.hypot(tx, ty)
    nz = t_norm > 1e-6
    tx[nz] /= t_norm[nz]
    ty[nz] /= t_norm[nz]

    # Segment-local cumulative chainage
    seg_dx = np.where(same_prev, coords_xy[:, 0] - np.roll(coords_xy[:, 0], 1), 0.0)
    seg_dy = np.where(same_prev, coords_xy[:, 1] - np.roll(coords_xy[:, 1], 1), 0.0)
    seg_step = np.hypot(seg_dx, seg_dy)
    # Group cumulative sum per geometry
    grp_start = np.flatnonzero(~same_prev)
    cum_len = np.cumsum(seg_step)
    base_offset = np.zeros_like(cum_len)
    for gi_pos, start_idx in enumerate(grp_start):
        end_idx = grp_start[gi_pos + 1] if gi_pos + 1 < len(grp_start) else len(cum_len)
        base_offset[start_idx:end_idx] = cum_len[start_idx] - seg_step[start_idx]
    local_chain_km = (cum_len - base_offset) / 1000.0

    # Offset per-corridor ref roughly by cumulative segment lengths
    ref_arr = corr["corridor_ref"].to_numpy()[geom_idx]
    hw_arr = corr["highway"].to_numpy()[geom_idx]

    inv_tf = Transformer.from_crs("EPSG:7755", "EPSG:4326", always_xy=True)
    dense_lons, dense_lats = inv_tf.transform(coords_xy[:, 0], coords_xy[:, 1])
    dense_df = pd.DataFrame(
        {
            "x": coords_xy[:, 0],
            "y": coords_xy[:, 1],
            "lon": dense_lons,
            "lat": dense_lats,
            "tx": tx,
            "ty": ty,
            "chainage_km": local_chain_km,
            "corridor_ref": ref_arr,
            "road_class": hw_arr,
        }
    )

    # Sample 5 km corridor points cleanly per named corridor chain (line_merge on ref/name)
    step_m = float(policy.candidate_v2.corridor_step_km) * 1000.0
    named = corr_proj[corr["has_named_ref"]].copy()
    sample_rows: list[dict[str, Any]] = []
    for cname, grp in named.groupby("corridor_ref", sort=False):
        merged = shapely.line_merge(shapely.GeometryCollection(grp.geometry.tolist()))
        lines = (
            list(merged.geoms)
            if hasattr(merged, "geoms")
            else ([merged] if merged.geom_type == "LineString" else [])
        )
        cum_chain = 0.0
        hw_mode = str(grp["highway"].mode().iloc[0])
        for ln in lines:
            length_m = float(ln.length)
            if length_m < 1000.0:
                cum_chain += length_m / 1000.0
                continue
            dists = np.arange(0.0, length_m, step_m)
            for d in dists:
                pt = ln.interpolate(float(d))
                pt2 = ln.interpolate(min(length_m, float(d) + 50.0))
                pt1 = ln.interpolate(max(0.0, float(d) - 50.0))
                vx = float(pt2.x - pt1.x)
                vy = float(pt2.y - pt1.y)
                vn = float(np.hypot(vx, vy))
                utx, uty = (vx / vn, vy / vn) if vn > 1e-6 else (1.0, 0.0)
                sample_rows.append(
                    {
                        "x": float(pt.x),
                        "y": float(pt.y),
                        "tx": utx,
                        "ty": uty,
                        "chainage_km": round(cum_chain + float(d) / 1000.0, 3),
                        "corridor_ref": str(cname),
                        "road_class": hw_mode,
                    }
                )
            cum_chain += length_m / 1000.0

    if sample_rows:
        samp_df = pd.DataFrame(sample_rows)
        slons, slats = inv_tf.transform(samp_df["x"].to_numpy(), samp_df["y"].to_numpy())
        samp_df["lon"] = slons
        samp_df["lat"] = slats
    else:
        samp_df = dense_df.iloc[0:0].copy()

    return samp_df, dense_df


def _assign_india_admin_and_quarantine(
    df: pd.DataFrame,
    states_gdf: gpd.GeoDataFrame,
    districts_gdf: gpd.GeoDataFrame,
    coastal_tolerance_m: float = 2000.0,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Assign canonical state/district via polygons (+ 2 km island buffer), returning `(valid_in_india, quarantined)`."""
    if df.empty:
        return df.copy(), df.iloc[0:0].copy()

    in_bbox = df["lat"].between(INDIA_LAT_MIN, INDIA_LAT_MAX) & df["lon"].between(
        INDIA_LON_MIN, INDIA_LON_MAX
    )
    bad_bbox = df[~in_bbox].copy()
    bad_bbox["reason_code"] = "COORDS_OUTSIDE_INDIA_BBOX"

    cand = df[in_bbox].copy().reset_index(drop=True)
    pts_gdf = gpd.GeoDataFrame(
        cand,
        geometry=gpd.points_from_xy(cand["lon"], cand["lat"]),
        crs="EPSG:4326",
    )

    st_joined = gpd.sjoin(
        pts_gdf[["geometry"]],
        states_gdf[["state_id", "state", "geometry"]],
        how="left",
        predicate="within",
    )
    st_joined = st_joined[~st_joined.index.duplicated(keep="first")]

    # Island/coastal points within 2 km of shoreline get nearest state via projected sjoin_nearest
    missing_idx = st_joined.index[st_joined["state_id"].isna()]
    if len(missing_idx) > 0:
        pts_m = pts_gdf.loc[missing_idx, ["geometry"]].to_crs("EPSG:7755")
        st_m = states_gdf[["state_id", "state", "geometry"]].to_crs("EPSG:7755")
        near = gpd.sjoin_nearest(
            pts_m,
            st_m,
            how="left",
            max_distance=coastal_tolerance_m,
            distance_col="_coast_dist_m",
        )
        near = near[~near.index.duplicated(keep="first")]
        st_joined.loc[missing_idx, "state_id"] = near["state_id"]
        st_joined.loc[missing_idx, "state"] = near["state"]

    in_india = st_joined["state_id"].notna().to_numpy()
    outside_poly = cand[~in_india].copy()
    outside_poly["reason_code"] = "COORDS_OUTSIDE_INDIA_POLYGON"

    valid = cand[in_india].copy().reset_index(drop=True)
    valid["state_id"] = st_joined.loc[in_india, "state_id"].to_numpy()
    valid["state"] = st_joined.loc[in_india, "state"].to_numpy()

    v_pts = gpd.GeoDataFrame(
        valid[["state_id"]],
        geometry=gpd.points_from_xy(valid["lon"], valid["lat"]),
        crs="EPSG:4326",
    )
    dt_joined = gpd.sjoin(
        v_pts[["geometry"]],
        districts_gdf[["district_id", "district", "geometry"]],
        how="left",
        predicate="within",
    )
    dt_joined = dt_joined[~dt_joined.index.duplicated(keep="first")]
    miss_d = dt_joined.index[dt_joined["district_id"].isna()]
    if len(miss_d) > 0:
        dt_m = districts_gdf[["district_id", "district", "geometry"]].to_crs("EPSG:7755")
        v_m = v_pts.loc[miss_d, ["geometry"]].to_crs("EPSG:7755")
        near_d = gpd.sjoin_nearest(v_m, dt_m, how="left", max_distance=15000.0)
        near_d = near_d[~near_d.index.duplicated(keep="first")]
        dt_joined.loc[miss_d, "district_id"] = near_d["district_id"]
        dt_joined.loc[miss_d, "district"] = near_d["district"]

    valid["district_id"] = dt_joined["district_id"].to_numpy()
    valid["district"] = dt_joined["district"].to_numpy()

    quarantined = pd.concat([bad_bbox, outside_poly], ignore_index=True)
    return valid, quarantined


def deduplicate_candidates_v2(
    df: pd.DataFrame,
    *,
    radius_m: float,
    priority_map: dict[str, int],
) -> pd.DataFrame:
    """Cluster candidates within `radius_m` via cKDTree + Union-Find, keeping highest-priority poi_type & full source list."""
    if df.empty:
        out = df.copy()
        out["sources"] = []
        return out

    n = len(df)
    xs, ys = WGS84_TO_LCC.transform(df["lon"].to_numpy(), df["lat"].to_numpy())
    coords = np.column_stack([xs, ys])
    tree = cKDTree(coords)
    pairs = tree.query_pairs(r=float(radius_m), output_type="ndarray")

    parent = np.arange(n, dtype=np.int64)

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = int(parent[x])
        return x

    for u_raw, v_raw in pairs:
        ru = _find(int(u_raw))
        rv = _find(int(v_raw))
        if ru != rv:
            if ru < rv:
                parent[rv] = ru
            else:
                parent[ru] = rv

    # Path compress all
    roots = np.array([_find(i) for i in range(n)], dtype=np.int64)

    work = df.copy().reset_index(drop=True)
    work["_root"] = roots
    work["_prio"] = work["poi_type"].map(lambda t: int(priority_map.get(str(t), 99)))
    work["_has_name"] = work["poi_name"].fillna("").astype(str).str.strip().eq("").astype(int)
    work = work.sort_values(
        ["_root", "_prio", "_has_name", "source", "lat", "lon"], kind="mergesort"
    )

    # Aggregate unique source list per cluster, keep first (highest-priority) representative
    srcs_by_root = (
        work.groupby("_root", sort=False)["source"]
        .agg(lambda s: sorted({str(v) for v in s if pd.notna(v)}))
        .to_dict()
    )
    reps = work.drop_duplicates(subset=["_root"], keep="first").copy()
    reps["sources"] = reps["_root"].map(srcs_by_root)
    reps = reps.drop(columns=["_root", "_prio", "_has_name"]).reset_index(drop=True)
    return reps


def _build_full_road_kdtree(
    corridor_dense_df: pd.DataFrame,
    highways_path: Path,
) -> tuple[cKDTree, np.ndarray, np.ndarray]:
    """Build combined metric KDTree over corridors + all highway roads for exact `dist_to_road_m` and `road_class`."""
    frames: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    if not corridor_dense_df.empty:
        frames.append(
            (
                corridor_dense_df["x"].to_numpy(),
                corridor_dense_df["y"].to_numpy(),
                corridor_dense_df["road_class"].astype(str).to_numpy(),
            )
        )
    if highways_path.exists():
        hw_df = pyogrio.read_dataframe(
            highways_path,
            where="highway IS NOT NULL",
            columns=["highway"],
        )
        if not hw_df.empty:
            hw_proj = hw_df.to_crs("EPSG:7755")
            seg_geoms = shapely.segmentize(hw_proj.geometry.to_numpy(), max_segment_length=250.0)
            cxy, gidx = shapely.get_coordinates(seg_geoms, return_index=True)
            frames.append((cxy[:, 0], cxy[:, 1], hw_df["highway"].astype(str).to_numpy()[gidx]))

    all_x = np.concatenate([f[0] for f in frames])
    all_y = np.concatenate([f[1] for f in frames])
    all_rc = np.concatenate([f[2] for f in frames])
    return cKDTree(np.column_stack([all_x, all_y])), all_x, all_rc


def _load_admin_geoms(engine: Engine) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Load canonical states/districts polygons (full-res reference polygons keyed to `core.*` IDs)."""
    with engine.connect() as conn:
        st_rows = conn.execute(text("SELECT state_id, name FROM core.states;")).fetchall()
        dt_rows = conn.execute(
            text("SELECT district_id, name, state_id FROM core.districts;")
        ).fetchall()

    st_map = {str(r[0]): str(r[1]) for r in st_rows}
    dt_map = {str(r[0]): str(r[1]) for r in dt_rows}

    st_path = REPO_ROOT / "data_lake" / "reference" / "india_states.geojson"
    dt_path = REPO_ROOT / "data_lake" / "reference" / "india_districts.geojson"

    st_gdf = gpd.read_file(st_path)[["shapeID", "geometry"]].rename(columns={"shapeID": "state_id"})
    st_gdf["state"] = st_gdf["state_id"].map(st_map)
    st_gdf = st_gdf[st_gdf["state"].notna()].copy()

    dt_gdf = gpd.read_file(dt_path)[["shapeID", "geometry"]].rename(
        columns={"shapeID": "district_id"}
    )
    dt_gdf["district"] = dt_gdf["district_id"].map(dt_map)
    dt_gdf = dt_gdf[dt_gdf["district"].notna()].copy()
    return st_gdf, dt_gdf


def _quarantine_outside_india_rows(
    conn: Any, quarantined: pd.DataFrame, *, batch_id: uuid.UUID
) -> int:
    """Replace `candidate_sites_v2` rows in `staging.quarantine` idempotently."""
    conn.execute(text("DELETE FROM staging.quarantine WHERE source_name = 'candidate_sites_v2';"))
    if quarantined.empty:
        return 0
    conn.execute(
        text(
            """
            INSERT INTO raw.ingest_batches
                (batch_id, source_name, file_name, file_hash, row_count, finished_at, status)
            VALUES
                (CAST(:bid AS uuid), 'candidate_sites_v2', 'fuel_pumps+osm_pois+corridors', :fhash, :cnt, now(), 'completed');
            """
        ),
        {"bid": str(batch_id), "fhash": str(batch_id), "cnt": int(len(quarantined))},
    )
    recs = []
    for idx, row in enumerate(quarantined.itertuples(index=False), start=1):
        recs.append(
            {
                "source_name": "candidate_sites_v2",
                "batch_id": str(batch_id),
                "row_number": idx,
                "reason_code": str(row.reason_code),
                "reason_detail": f"Coordinate outside India boundary for {row.source}: ({row.lat}, {row.lon})",
                "payload": json.dumps(
                    {
                        "source": str(row.source),
                        "poi_type": str(row.poi_type),
                        "poi_name": str(row.poi_name),
                        "lat": float(row.lat) if pd.notna(row.lat) else None,
                        "lon": float(row.lon) if pd.notna(row.lon) else None,
                    }
                ),
            }
        )
    conn.execute(
        text(
            """
            INSERT INTO staging.quarantine
                (source_name, batch_id, row_number, reason_code, reason_detail, payload)
            VALUES
                (:source_name, CAST(:batch_id AS uuid), :row_number, :reason_code, :reason_detail, CAST(:payload AS jsonb));
            """
        ),
        recs,
    )
    return len(recs)


def _write_quality_report(
    summary: CandidateV2BuildSummary,
    *,
    by_state_rows: list[tuple[str, int]],
    report_path: Path,
) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Candidate Universe v2 Quality Report (`core.candidate_sites_v2`)",
        "",
        f"- **Runtime:** `{summary.runtime_seconds:.2f} s`",
        f"- **Raw extracted candidates:** `{summary.total_raw_extracted:,}`",
        f"- **Quarantined outside India (`staging.quarantine`):** `{summary.quarantined_outside_india:,}`",
        f"- **Corridor virtual points added (no POI within 500 m):** `{summary.corridor_virtual_added:,}`",
        f"- **Urban fill POIs added (unserved H3 res-8 demand hexes):** `{summary.urban_fill_added:,}`",
        f"- **Final deduplicated `core.candidate_sites_v2` rows:** `{summary.candidates_after_dedupe:,}`",
        f"- **Coverage:** `{summary.states_covered}` States/UTs | `{summary.districts_covered}` Districts",
        "",
        "## 1. Counts by Source & POI Type",
        "",
        "| Primary Source | Rows |",
        "|---|---:|",
        *[f"| `{k}` | {v:,} |" for k, v in sorted(summary.by_source.items(), key=lambda x: -x[1])],
        "",
        "| POI Type | Rows |",
        "|---|---:|",
        *[
            f"| `{k}` | {v:,} |"
            for k, v in sorted(summary.by_poi_type.items(), key=lambda x: -x[1])
        ],
        "",
        "## 2. Hard-Filter Flag Counts (All Rows Preserved)",
        "",
        "| Flag | True Count | False Count |",
        "|---|---:|---:|",
        *[
            f"| `{k}` | {v:,} | {summary.candidates_after_dedupe - v:,} |"
            for k, v in summary.flagged_counts.items()
        ],
        "",
        "## 3. Enrichment Null Rates",
        "",
        "| Column | Null Rate (%) |",
        "|---|---:|",
        *[f"| `{k}` | {v:.3f}% |" for k, v in summary.null_rates_pct.items()],
        "",
        "## 4. State-Wise Candidate Counts",
        "",
        "| State/UT | Candidates |",
        "|---|---:|",
        *[f"| {st} | {cnt:,} |" for st, cnt in by_state_rows],
        "",
    ]
    report_path.write_text("\n".join(lines), encoding="utf-8")


def build_candidate_sites_v2(
    *,
    engine: Engine | None = None,
    policy: PolicyRecsysConfig | None = None,
    report_path: Path | None = None,
    batch_size: int = 20000,
) -> CandidateV2BuildSummary:
    """Build, dedupe, enrich, and load full India `core.candidate_sites_v2` idempotently."""
    t0 = time.perf_counter()
    eng = engine or get_engine()
    pol = policy or load_recsys_policy()
    cv2 = pol.candidate_v2
    out_report = report_path or (REPO_ROOT / "docs" / "recsys_candidates_v2_report.md")

    # 1. Source (a): Fuel pumps
    fp_path = REPO_ROOT / "Electricity-Data" / "fuel-pumps" / "india_fuel_pumps.csv"
    fp_raw = pd.read_csv(fp_path, usecols=["brand", "name", "lat", "lng"], low_memory=False)
    fp_raw["lat"] = pd.to_numeric(fp_raw["lat"], errors="coerce")
    fp_raw["lng"] = pd.to_numeric(fp_raw["lng"], errors="coerce")
    fp_bad_num = fp_raw[fp_raw["lat"].isna() | fp_raw["lng"].isna()].copy()
    fp_raw = fp_raw.dropna(subset=["lat", "lng"]).copy()
    fp_name = (
        fp_raw["brand"].fillna("").astype(str).str.strip()
        + " "
        + fp_raw["name"].fillna("").astype(str).str.strip()
    ).str.strip()
    fp_df = pd.DataFrame(
        {
            "lat": fp_raw["lat"].astype(float),
            "lon": fp_raw["lng"].astype(float),
            "poi_type": "fuel_pump",
            "poi_name": fp_name.where(fp_name != "", "Fuel Pump"),
            "source": "india_fuel_pumps",
            "needs_manual_check": False,
            "other_tags": "",
        }
    )

    # 2. Source (b): Eligible OSM POIs (NO per-district cap) + urban fill pool
    pois_path = REPO_ROOT / "EV-Roads" / "india_pois.gpkg"
    pois_gdf = pyogrio.read_dataframe(pois_path, columns=["name", "highway", "other_tags"])
    pois_gdf["lat"] = pois_gdf.geometry.y.astype(float)
    pois_gdf["lon"] = pois_gdf.geometry.x.astype(float)
    osm_elig_df, osm_fill_pool_df = _classify_osm_pois(pois_gdf.drop(columns=["geometry"]))

    # Spatial India boundary & state/district assignment BEFORE corridor snap / urban fill
    states_gdf, districts_gdf = _load_admin_geoms(eng)
    base_raw = pd.concat([fp_df, osm_elig_df], ignore_index=True)
    if not fp_bad_num.empty:
        fp_bad_df = pd.DataFrame(
            {
                "lat": np.nan,
                "lon": np.nan,
                "poi_type": "fuel_pump",
                "poi_name": fp_bad_num["name"].fillna("Fuel Pump").astype(str),
                "source": "india_fuel_pumps",
                "reason_code": "COORDS_NON_NUMERIC",
            }
        )
    else:
        fp_bad_df = pd.DataFrame(
            columns=["lat", "lon", "poi_type", "poi_name", "source", "reason_code"]
        )

    valid_ab, quar_ab = _assign_india_admin_and_quarantine(base_raw, states_gdf, districts_gdf)
    all_quarantined = pd.concat([fp_bad_df, quar_ab], ignore_index=True)

    # 3. Source (c): Highway corridor points every 5 km, snap within 500 m or create corridor_virtual
    corr_path = REPO_ROOT / "EV-Roads" / "india_corridors.gpkg"
    corr_samples_df, corr_dense_df = _build_corridor_points_and_samples(corr_path, pol)

    valid_xy = np.column_stack(
        WGS84_TO_LCC.transform(valid_ab["lon"].to_numpy(), valid_ab["lat"].to_numpy())
    )
    ab_tree = cKDTree(valid_xy)
    virtual_added = 0
    if not corr_samples_df.empty:
        s_xy = np.column_stack([corr_samples_df["x"].to_numpy(), corr_samples_df["y"].to_numpy()])
        dists_snap, _ = ab_tree.query(s_xy, distance_upper_bound=float(cv2.corridor_snap_poi_m))
        unsnapped = corr_samples_df[np.isinf(dists_snap)].copy()
        if not unsnapped.empty:
            virt_raw = pd.DataFrame(
                {
                    "lat": unsnapped["lat"].astype(float),
                    "lon": unsnapped["lon"].astype(float),
                    "poi_type": "corridor_virtual",
                    "poi_name": (
                        unsnapped["corridor_ref"].astype(str)
                        + " Corridor KM "
                        + unsnapped["chainage_km"].round(0).astype(int).astype(str)
                    ),
                    "source": "osm_corridors_5km",
                    "needs_manual_check": True,
                    "other_tags": "",
                }
            )
            virt_valid, virt_quar = _assign_india_admin_and_quarantine(
                virt_raw, states_gdf, districts_gdf
            )
            if not virt_quar.empty:
                all_quarantined = pd.concat([all_quarantined, virt_quar], ignore_index=True)
            virtual_added = len(virt_valid)
            valid_abc = pd.concat([valid_ab, virt_valid], ignore_index=True)
        else:
            valid_abc = valid_ab
    else:
        valid_abc = valid_ab

    # 4. Source (d): Urban fill points for high-demand H3 res-8 hexes with zero candidates inside
    hex_res = int(pol.spacing_rules.hex_resolution)
    covered_hexes = {
        h3.latlng_to_cell(float(la), float(lo), hex_res)
        for la, lo in zip(valid_abc["lat"], valid_abc["lon"], strict=True)
    }

    pop_tif = REPO_ROOT / "EV-Population" / "data" / "ind_pd_2020_1km.tif"
    fill_valid, _ = _assign_india_admin_and_quarantine(
        osm_fill_pool_df.assign(
            poi_type="urban_fill_poi", source="osm_urban_fill", needs_manual_check=False
        ),
        states_gdf,
        districts_gdf,
    )
    fill_added_df = fill_valid.iloc[0:0].copy()
    if not fill_valid.empty:
        fill_pop = _sample_raster_fast(
            pop_tif, fill_valid["lon"].to_numpy(), fill_valid["lat"].to_numpy(), default=0.0
        )
        fill_valid["_pop"] = fill_pop
        fill_valid["_h3"] = [
            h3.latlng_to_cell(float(la), float(lo), hex_res)
            for la, lo in zip(fill_valid["lat"], fill_valid["lon"], strict=True)
        ]
        # Candidate demand hexes: populated >= threshold (and districts with demand) lacking any candidate
        demand_cand = fill_valid[
            (fill_valid["_pop"] >= float(cv2.urban_fill_min_pop_km2))
            & (~fill_valid["_h3"].isin(covered_hexes))
        ].copy()
        if not demand_cand.empty:
            # Prefer named POIs & higher population density; 1 best POI per unserved hex
            demand_cand["_named"] = demand_cand["poi_name"].ne("Urban Commercial POI").astype(int)
            demand_cand = demand_cand.sort_values(
                ["_h3", "_named", "_pop"], ascending=[True, False, False]
            )
            fill_added_df = demand_cand.drop_duplicates(subset=["_h3"], keep="first").drop(
                columns=["_pop", "_h3", "_named"]
            )

    urban_fill_added = len(fill_added_df)
    all_valid = pd.concat([valid_abc, fill_added_df], ignore_index=True)
    total_raw_extracted = len(base_raw) + len(fp_bad_df) + virtual_added + urban_fill_added
    before_dedupe = len(all_valid)

    # 5. Deduplicate within 75 m keeping highest-priority type & merged sources list
    deduped = deduplicate_candidates_v2(
        all_valid,
        radius_m=float(cv2.cluster_dedupe_radius_m),
        priority_map=cv2.poi_type_priority,
    )
    after_dedupe = len(deduped)

    # Assign stable candidate_id & h3_r8
    deduped["candidate_id"] = [
        stable_candidate_id_v2(la, lo, src)
        for la, lo, src in zip(deduped["lat"], deduped["lon"], deduped["source"], strict=True)
    ]
    # Guard against unlikely hash collisions across merged reps
    if deduped["candidate_id"].duplicated().any():
        deduped = deduped.drop_duplicates(subset=["candidate_id"], keep="first").reset_index(
            drop=True
        )
        after_dedupe = len(deduped)

    deduped["h3_r8"] = [
        h3.latlng_to_cell(float(la), float(lo), hex_res)
        for la, lo in zip(deduped["lat"], deduped["lon"], strict=True)
    ]

    # 6. Corridor carriageway road_side + chainage_km + dist_to_road_m + road_class
    cand_x, cand_y = WGS84_TO_LCC.transform(deduped["lon"].to_numpy(), deduped["lat"].to_numpy())
    cand_xy = np.column_stack([cand_x, cand_y])

    if not corr_dense_df.empty:
        corr_xy = np.column_stack([corr_dense_df["x"].to_numpy(), corr_dense_df["y"].to_numpy()])
        corr_tree = cKDTree(corr_xy)
        c_dists, c_idx = corr_tree.query(cand_xy)

        adj_mask = c_dists <= float(cv2.corridor_adjacency_m)
        cx_near = corr_xy[c_idx, 0]
        cy_near = corr_xy[c_idx, 1]
        tx_near = corr_dense_df["tx"].to_numpy()[c_idx]
        ty_near = corr_dense_df["ty"].to_numpy()[c_idx]
        cross = tx_near * (cand_y - cy_near) - ty_near * (cand_x - cx_near)

        road_side = np.full(after_dedupe, None, dtype=object)
        side_vals = np.where(
            cross > 1.0,
            "left",
            np.where(cross < -1.0, "right", "center"),
        )
        road_side[adj_mask] = side_vals[adj_mask]
        is_virt = deduped["poi_type"].eq("corridor_virtual").to_numpy()
        road_side[is_virt] = "center"

        corridor_ref = np.full(after_dedupe, None, dtype=object)
        chainage_km = np.full(after_dedupe, np.nan, dtype=np.float64)
        ref_arr = corr_dense_df["corridor_ref"].to_numpy()[c_idx]
        ch_arr = corr_dense_df["chainage_km"].to_numpy()[c_idx]
        corridor_ref[adj_mask | is_virt] = ref_arr[adj_mask | is_virt]
        chainage_km[adj_mask | is_virt] = ch_arr[adj_mask | is_virt]
    else:
        road_side = np.full(after_dedupe, None, dtype=object)
        corridor_ref = np.full(after_dedupe, None, dtype=object)
        chainage_km = np.full(after_dedupe, np.nan, dtype=np.float64)

    hw_path = REPO_ROOT / "EV-Roads" / "india_highways.gpkg"
    road_tree, _, road_classes = _build_full_road_kdtree(corr_dense_df, hw_path)
    road_dists, r_idx = road_tree.query(cand_xy)
    deduped["dist_to_road_m"] = np.round(road_dists, 2)
    deduped["road_class"] = road_classes[r_idx]
    deduped["road_side"] = road_side
    deduped["corridor_ref"] = corridor_ref
    deduped["chainage_km"] = np.where(np.isfinite(chainage_km), np.round(chainage_km, 3), None)

    # 7. Vectorized Raster Enrichment (WorldPop 1 km + VIIRS 500 m)
    ntl_tif = REPO_ROOT / "EV-NightLights" / "data" / "india_viirs_ntl_500m.tif"
    deduped["pop_density"] = np.round(
        _sample_raster_fast(
            pop_tif, deduped["lon"].to_numpy(), deduped["lat"].to_numpy(), default=0.0
        ),
        3,
    )
    deduped["nightlights"] = np.round(
        _sample_raster_fast(
            ntl_tif, deduped["lon"].to_numpy(), deduped["lat"].to_numpy(), default=0.0
        ),
        3,
    )

    # 8. Local hard-filter flags known before DB KNN enrichment (updated after KNN)
    restricted_kw = tuple(k.lower() for k in cv2.restricted_land_keywords)
    poi_low = (
        deduped["poi_name"].fillna("").astype(str).str.lower()
        + " "
        + deduped["other_tags"].fillna("").astype(str).str.lower()
    )
    has_restricted = np.zeros(after_dedupe, dtype=bool)
    for kw in restricted_kw:
        has_restricted |= poi_low.str.contains(kw, regex=False).to_numpy()
    land_type_ok = (~deduped["poi_type"].eq("corridor_virtual").to_numpy()) & (~has_restricted)

    deduped["is_in_india"] = True
    deduped["is_near_road"] = deduped["dist_to_road_m"] <= float(cv2.near_road_max_m)
    deduped["land_type_ok"] = land_type_ok

    # 9. Bulk load to PostgreSQL core.candidate_sites_v2 + batched PostGIS GIST KNN (<->) enrichment
    batch_id = uuid.uuid4()
    with eng.begin() as conn:
        quar_cnt = _quarantine_outside_india_rows(conn, all_quarantined, batch_id=batch_id)
        conn.execute(text("TRUNCATE TABLE core.candidate_sites_v2;"))

        # Stream fast CSV/COPY via psycopg raw connection into a temp staging buffer or parameterized batches
        insert_sql = text(
            """
            INSERT INTO core.candidate_sites_v2 (
                candidate_id, lat, lon, geom, poi_type, poi_name, source, sources,
                state_id, state, district_id, district, h3_r8,
                corridor_ref, road_side, chainage_km,
                pop_density, nightlights, road_class, dist_to_road_m,
                is_in_india, is_near_road, is_not_duplicate_of_station,
                grid_reachable, land_type_ok, needs_manual_check
            )
            VALUES (
                :candidate_id, :lat, :lon, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326),
                :poi_type, :poi_name, :source, CAST(:sources AS jsonb),
                :state_id, :state, :district_id, :district, :h3_r8,
                :corridor_ref, :road_side, :chainage_km,
                :pop_density, :nightlights, :road_class, :dist_to_road_m,
                :is_in_india, :is_near_road, true,
                false, :land_type_ok, :needs_manual_check
            );
            """
        )

        recs_all = []
        for r in deduped.itertuples(index=False):
            recs_all.append(
                {
                    "candidate_id": str(r.candidate_id),
                    "lat": float(r.lat),
                    "lon": float(r.lon),
                    "poi_type": str(r.poi_type),
                    "poi_name": str(r.poi_name) if pd.notna(r.poi_name) else None,
                    "source": str(r.source),
                    "sources": json.dumps(list(r.sources)),
                    "state_id": str(r.state_id) if pd.notna(r.state_id) else None,
                    "state": str(r.state) if pd.notna(r.state) else None,
                    "district_id": str(r.district_id) if pd.notna(r.district_id) else None,
                    "district": str(r.district) if pd.notna(r.district) else None,
                    "h3_r8": str(r.h3_r8),
                    "corridor_ref": str(r.corridor_ref)
                    if r.corridor_ref is not None and pd.notna(r.corridor_ref)
                    else None,
                    "road_side": str(r.road_side)
                    if r.road_side is not None and pd.notna(r.road_side)
                    else None,
                    "chainage_km": float(r.chainage_km)
                    if r.chainage_km is not None and pd.notna(r.chainage_km)
                    else None,
                    "pop_density": float(r.pop_density),
                    "nightlights": float(r.nightlights),
                    "road_class": str(r.road_class),
                    "dist_to_road_m": float(r.dist_to_road_m),
                    "is_in_india": bool(r.is_in_india),
                    "is_near_road": bool(r.is_near_road),
                    "land_type_ok": bool(r.land_type_ok),
                    "needs_manual_check": bool(r.needs_manual_check),
                }
            )

        for start in range(0, len(recs_all), batch_size):
            conn.execute(insert_sql, recs_all[start : start + batch_size])

        conn.execute(text("ANALYZE core.candidate_sites_v2;"))

        # Batched PostGIS KNN (<->) enrichment by state_id (fast GIST index scans per chunk)
        state_ids = [
            str(r[0])
            for r in conn.execute(
                text(
                    "SELECT DISTINCT state_id FROM core.candidate_sites_v2 WHERE state_id IS NOT NULL;"
                )
            ).fetchall()
        ]
        min_gap_m = float(pol.spacing_rules.min_gap_to_existing_m)
        grid_max_m = float(cv2.grid_reachable_max_m)

        has_grid = (
            int(conn.execute(text("SELECT COUNT(*) FROM core.grid_assets;")).scalar_one()) > 0
        )
        has_toll = (
            int(conn.execute(text("SELECT COUNT(*) FROM core.toll_plazas;")).scalar_one()) > 0
        )
        has_sta = int(conn.execute(text("SELECT COUNT(*) FROM core.stations;")).scalar_one()) > 0

        for sid in state_ids:
            if has_grid:
                conn.execute(
                    text(
                        """
                        WITH knn AS (
                            SELECT c.candidate_id,
                                   g.dist_m AS gdist
                            FROM core.candidate_sites_v2 c
                            CROSS JOIN LATERAL (
                                SELECT ST_Distance(c.geom::geography, ga.geom::geography) AS dist_m
                                FROM core.grid_assets ga
                                ORDER BY ga.geom <-> c.geom
                                LIMIT 1
                            ) AS g
                            WHERE c.state_id = :sid
                        )
                        UPDATE core.candidate_sites_v2 c
                        SET grid_dist_m = ROUND(knn.gdist::numeric, 2)::double precision,
                            spare_kw = CASE
                                WHEN knn.gdist <= 500.0 THEN 120.0
                                WHEN knn.gdist <= 2000.0 THEN 80.0
                                WHEN knn.gdist <= 5000.0 THEN 45.0
                                ELSE 25.0
                            END,
                            grid_reachable = (knn.gdist <= :grid_max_m)
                        FROM knn
                        WHERE c.candidate_id = knn.candidate_id;
                        """
                    ),
                    {"sid": sid, "grid_max_m": grid_max_m},
                )

            if has_toll:
                conn.execute(
                    text(
                        """
                        WITH toll_latest AS (
                            SELECT DISTINCT ON (plaza_id)
                                plaza_id,
                                COALESCE(pcu, 0)::double precision AS pcu
                            FROM core.toll_traffic_monthly
                            WHERE data_scope = 'FULL_TRAFFIC'
                            ORDER BY plaza_id, month DESC
                        ),
                        knn AS (
                            SELECT c.candidate_id,
                                   ROUND((t.dist_m / 1000.0)::numeric, 3)::double precision AS t_km,
                                   CASE
                                       WHEN t.dist_m < 35000.0 THEN ROUND((COALESCE(tl.pcu, 0.0) / 30.0)::numeric, 1)::double precision
                                       ELSE 0.0
                                   END AS pcu
                            FROM core.candidate_sites_v2 c
                            CROSS JOIN LATERAL (
                                SELECT tp.plaza_id,
                                       ST_Distance(c.geom::geography, tp.geom::geography) AS dist_m
                                FROM core.toll_plazas tp
                                ORDER BY tp.geom <-> c.geom
                                LIMIT 1
                            ) AS t
                            LEFT JOIN toll_latest tl ON tl.plaza_id = t.plaza_id
                            WHERE c.state_id = :sid
                        )
                        UPDATE core.candidate_sites_v2 c
                        SET nearest_toll_km = knn.t_km,
                            traffic_proxy = knn.pcu
                        FROM knn
                        WHERE c.candidate_id = knn.candidate_id;
                        """
                    ),
                    {"sid": sid},
                )

            if has_sta:
                conn.execute(
                    text(
                        """
                        WITH knn AS (
                            SELECT c.candidate_id,
                                   ROUND(s.dist_m::numeric, 2)::double precision AS s_dist_m
                            FROM core.candidate_sites_v2 c
                            CROSS JOIN LATERAL (
                                SELECT ST_Distance(c.geom::geography, st.geom) AS dist_m
                                FROM core.stations st
                                WHERE st.status IN ('active', 'completed_new')
                                ORDER BY (st.geom::geometry) <-> c.geom
                                LIMIT 1
                            ) AS s
                            WHERE c.state_id = :sid
                        )
                        UPDATE core.candidate_sites_v2 c
                        SET dist_to_existing_station_m = knn.s_dist_m,
                            is_not_duplicate_of_station = (knn.s_dist_m >= :min_gap_m)
                        FROM knn
                        WHERE c.candidate_id = knn.candidate_id;
                        """
                    ),
                    {"sid": sid, "min_gap_m": min_gap_m},
                )

        conn.execute(text("ANALYZE core.candidate_sites_v2;"))

        # Collect audit stats inside transaction
        total_final = int(
            conn.execute(text("SELECT COUNT(*) FROM core.candidate_sites_v2;")).scalar_one()
        )
        states_cov = int(
            conn.execute(
                text("SELECT COUNT(DISTINCT state_id) FROM core.candidate_sites_v2;")
            ).scalar_one()
        )
        dists_cov = int(
            conn.execute(
                text("SELECT COUNT(DISTINCT district_id) FROM core.candidate_sites_v2;")
            ).scalar_one()
        )
        by_src = {
            str(r[0]): int(r[1])
            for r in conn.execute(
                text("SELECT source, COUNT(*) FROM core.candidate_sites_v2 GROUP BY 1;")
            ).fetchall()
        }
        by_type = {
            str(r[0]): int(r[1])
            for r in conn.execute(
                text("SELECT poi_type, COUNT(*) FROM core.candidate_sites_v2 GROUP BY 1;")
            ).fetchall()
        }
        by_state = [
            (str(r[0]), int(r[1]))
            for r in conn.execute(
                text(
                    "SELECT COALESCE(state, 'UNKNOWN'), COUNT(*) FROM core.candidate_sites_v2 GROUP BY 1 ORDER BY 2 DESC, 1;"
                )
            ).fetchall()
        ]
        flag_row = (
            conn.execute(
                text(
                    """
                    SELECT
                        COUNT(*) FILTER (WHERE is_in_india) AS is_in_india,
                        COUNT(*) FILTER (WHERE is_near_road) AS is_near_road,
                        COUNT(*) FILTER (WHERE is_not_duplicate_of_station) AS is_not_duplicate_of_station,
                        COUNT(*) FILTER (WHERE grid_reachable) AS grid_reachable,
                        COUNT(*) FILTER (WHERE land_type_ok) AS land_type_ok
                    FROM core.candidate_sites_v2;
                    """
                )
            )
            .mappings()
            .one()
        )
        flagged = {k: int(v) for k, v in flag_row.items()}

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
        null_rates: dict[str, float] = {}
        for col in key_cols:
            ncnt = int(
                conn.execute(
                    text(f"SELECT COUNT(*) FROM core.candidate_sites_v2 WHERE {col} IS NULL;")
                ).scalar_one()
            )
            null_rates[col] = round((100.0 * ncnt / total_final) if total_final else 0.0, 4)

    elapsed = round(time.perf_counter() - t0, 2)
    summary = CandidateV2BuildSummary(
        total_raw_extracted=total_raw_extracted,
        quarantined_outside_india=quar_cnt,
        candidates_before_dedupe=before_dedupe,
        corridor_virtual_added=virtual_added,
        urban_fill_added=urban_fill_added,
        candidates_after_dedupe=after_dedupe,
        states_covered=states_cov,
        districts_covered=dists_cov,
        flagged_counts=flagged,
        null_rates_pct=null_rates,
        by_source=by_src,
        by_poi_type=by_type,
        runtime_seconds=elapsed,
        report_path=str(out_report),
    )
    _write_quality_report(summary, by_state_rows=by_state, report_path=out_report)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build core.candidate_sites_v2 (Phase 1 RecSys)")
    parser.add_argument("--report-path", default=None, help="Output markdown quality report path.")
    args = parser.parse_args(argv)
    res = build_candidate_sites_v2(report_path=Path(args.report_path) if args.report_path else None)
    print(json.dumps(res.__dict__, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
