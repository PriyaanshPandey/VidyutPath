"""Phase 3: Station supply (kW), vectorized E2SFCA accessibility, gap_hex, and policy compliance."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely
from pyproj import Transformer
from scipy.spatial import cKDTree
from shapely.geometry import box
from shapely.ops import substring
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from evplan.recsys.candidates_v2 import _load_admin_geoms
from evplan.recsys.schemas import E2SFCACatchmentSpec, PolicyRecsysConfig, load_recsys_policy

REPO_ROOT = Path(__file__).resolve().parents[2]
WGS84_TO_LCC = Transformer.from_crs("EPSG:4326", "EPSG:7755", always_xy=True)
LCC_TO_WGS84 = Transformer.from_crs("EPSG:7755", "EPSG:4326", always_xy=True)
EARTH_RADIUS_KM = 6371.0088


@dataclass(frozen=True)
class AccessComplianceSummary:
    horizon_years: list[int]
    stations_active: int
    total_supply_kw: float
    hdv_capable_stations: int
    gap_hex_rows: int
    policy_gap_rows: int
    urban_grid_gaps: int
    highway_spacing_gaps: int
    hdv_spacing_gaps: int
    states_in_scorecard: int
    runtime_seconds: float
    scorecard_path: str


def _haversine_km_pairs(
    lat1_rad: np.ndarray, lon1_rad: np.ndarray, lat2_rad: np.ndarray, lon2_rad: np.ndarray
) -> np.ndarray:
    """Vectorized great-circle haversine distance in km between paired arrays."""
    dlat = lat2_rad - lat1_rad
    dlon = lon2_rad - lon1_rad
    a = np.sin(0.5 * dlat) ** 2 + np.cos(lat1_rad) * np.cos(lat2_rad) * np.sin(0.5 * dlon) ** 2
    return np.asarray(
        2.0 * EARTH_RADIUS_KM * np.arcsin(np.minimum(1.0, np.sqrt(a))),
        dtype=np.float64,
    )


def decay_weight(d_km: np.ndarray, spec: E2SFCACatchmentSpec) -> np.ndarray:
    """Evaluate configured distance-decay function f(d) in [0.0, 1.0]."""
    r = float(spec.radius_km)
    t0 = float(spec.tau0_km)
    w = np.zeros_like(d_km, dtype=np.float64)
    in_catch = d_km <= r
    in_core = d_km <= t0
    w[in_core] = 1.0

    mid = in_catch & (~in_core)
    if np.any(mid):
        norm_d = np.clip((d_km[mid] - t0) / max(1e-9, r - t0), 0.0, 1.0)
        if spec.family == "linear":
            w[mid] = 1.0 - norm_d
        elif spec.family == "gaussian":
            # Smooth Gaussian reaching ~0 at r
            w[mid] = np.exp(-3.5 * (norm_d**2)) * (1.0 - norm_d**4)
        else:
            # Smooth shifted exponential bounded to [0, 1] and reaching 0 cleanly at radius_km
            beta = 3.0
            raw = np.exp(-beta * norm_d)
            floor = np.exp(-beta)
            w[mid] = (raw - floor) / (1.0 - floor)
    return w


def load_station_supply(
    engine: Engine,
    policy: PolicyRecsysConfig,
) -> pd.DataFrame:
    """Compute physical station capacity S_j (kW and kWh/day) applying dual-gun cabinet convention."""
    sc = policy.supply_conventions
    cap_sql = (
        "LEAST(cu.charger_rating_kw, COALESCE(cu.connector_rating_kw, cu.charger_rating_kw) * GREATEST(1, COALESCE(cu.connector_count, 1)))"
        if sc.dual_gun_cap_to_cabinet
        else "(COALESCE(cu.connector_rating_kw, cu.charger_rating_kw) * GREATEST(1, COALESCE(cu.connector_count, 1)))"
    )
    sql = text(
        f"""
        WITH unit_calc AS (
            SELECT
                s.station_id,
                s.state_id,
                st.name AS state,
                s.district_id,
                ST_Y(s.geom::geometry) AS lat,
                ST_X(s.geom::geometry) AS lon,
                cu.connector_type,
                cu.charger_rating_kw,
                COALESCE(cu.connector_rating_kw, cu.charger_rating_kw) AS eff_conn_kw,
                ({cap_sql})::double precision AS unit_kw
            FROM core.stations s
            JOIN core.states st ON st.state_id = s.state_id
            JOIN core.charger_units cu ON cu.station_id = s.station_id
            WHERE s.status IN ('active', 'completed_new')
              AND s.geom IS NOT NULL
        )
        SELECT
            station_id,
            state_id,
            state,
            district_id,
            lat,
            lon,
            SUM(unit_kw)::double precision AS s_total_kw,
            SUM(CASE WHEN charger_rating_kw <= 30.0 THEN unit_kw ELSE 0.0 END)::double precision AS s_2w_3w_kw,
            SUM(CASE WHEN charger_rating_kw >= 7.0 THEN unit_kw ELSE 0.0 END)::double precision AS s_4w_kw,
            SUM(CASE WHEN charger_rating_kw >= :hw_min THEN unit_kw ELSE 0.0 END)::double precision AS s_highway_kw,
            BOOL_OR(eff_conn_kw >= :hdv_gun) AS has_hdv_gun,
            MAX(charger_rating_kw)::double precision AS max_unit_kw
        FROM unit_calc
        GROUP BY station_id, state_id, state, district_id, lat, lon;
        """
    )
    with engine.connect() as conn:
        rows = (
            conn.execute(
                sql,
                {"hw_min": float(sc.highway_min_kw), "hdv_gun": float(sc.hdv_gun_min_kw)},
            )
            .mappings()
            .fetchall()
        )
    df = pd.DataFrame([dict(r) for r in rows])
    if df.empty:
        return pd.DataFrame(
            columns=[
                "station_id",
                "state_id",
                "state",
                "district_id",
                "lat",
                "lon",
                "s_total_kw",
                "s_2w_3w_kw",
                "s_4w_kw",
                "s_highway_kw",
                "s_2w_3w_kwh_day",
                "s_4w_kwh_day",
                "s_highway_kwh_day",
                "is_hdv",
            ]
        )
    conv = float(sc.kwh_per_kw_day_factor) * float(sc.station_uptime_default)
    df["s_2w_3w_kwh_day"] = df["s_2w_3w_kw"].astype(float) * conv
    df["s_4w_kwh_day"] = df["s_4w_kw"].astype(float) * conv
    df["s_highway_kwh_day"] = df["s_highway_kw"].astype(float) * conv
    df["is_hdv"] = (df["s_total_kw"].astype(float) >= float(sc.hdv_station_min_kw)) | (
        df["has_hdv_gun"].astype(bool)
    )
    return df


def compute_e2sfca_access(
    hex_df: pd.DataFrame,
    stations_df: pd.DataFrame,
    policy: PolicyRecsysConfig,
) -> pd.DataFrame:
    """Vectorized Two-Step Floating Catchment Area (E2SFCA) accessibility & gap_score per hex.

    Expects `hex_df` columns:
      `h3_r8, state_id, state, district_id, district, lat, lon, demand_2w3w, demand_4w, demand_hw, demand_total`
    Expects `stations_df` columns:
      `station_id, lat, lon, s_2w_3w_kwh_day, s_4w_kwh_day, s_highway_kwh_day`
    """
    out = hex_df.copy().reset_index(drop=True)
    n_h = len(out)
    if n_h == 0:
        for col in ("access_2w_3w", "access_4w", "access_highway", "accessibility", "gap_score"):
            out[col] = pd.Series(dtype=float)
        out["rank_in_district"] = pd.Series(dtype=int)
        return out

    circuity = float(policy.e2sfca.circuity_factor)
    catch_cfg = policy.e2sfca.catchments
    gap_ref = float(policy.e2sfca.gap_score_demand_ref_kwh_day)

    if stations_df.empty:
        out["access_2w_3w"] = 0.0
        out["access_4w"] = 0.0
        out["access_highway"] = 0.0
        out["accessibility"] = 0.0
    else:
        hx, hy = WGS84_TO_LCC.transform(out["lon"].to_numpy(), out["lat"].to_numpy())
        sx, sy = WGS84_TO_LCC.transform(
            stations_df["lon"].to_numpy(), stations_df["lat"].to_numpy()
        )
        h_lat_rad = np.radians(out["lat"].to_numpy(dtype=np.float64))
        h_lon_rad = np.radians(out["lon"].to_numpy(dtype=np.float64))
        s_lat_rad = np.radians(stations_df["lat"].to_numpy(dtype=np.float64))
        s_lon_rad = np.radians(stations_df["lon"].to_numpy(dtype=np.float64))

        h_tree = cKDTree(np.column_stack([hx, hy]))
        s_tree = cKDTree(np.column_stack([sx, sy]))

        # Compute max query radius once so all 3 catchments reuse neighbor distances cleanly
        max_r_km = max(float(c.radius_km) for c in catch_cfg.values())
        # Buffer by +10% in planar coordinates so circuity >= 1.0 never misses edge pairs
        max_euclid_m = (max_r_km * 1000.0 / max(1.0, circuity)) * 1.15
        neighbors = s_tree.query_ball_tree(h_tree, r=max_euclid_m)

        # Flatten pairs `(station_idx, hex_idx)` once
        st_idx_list: list[int] = []
        hx_idx_list: list[int] = []
        for s_i, h_list in enumerate(neighbors):
            if h_list:
                st_idx_list.extend([s_i] * len(h_list))
                hx_idx_list.extend(h_list)

        if not st_idx_list:
            out["access_2w_3w"] = 0.0
            out["access_4w"] = 0.0
            out["access_highway"] = 0.0
            out["accessibility"] = 0.0
        else:
            st_pair = np.array(st_idx_list, dtype=np.int64)
            hx_pair = np.array(hx_idx_list, dtype=np.int64)
            d_road_km = (
                _haversine_km_pairs(
                    s_lat_rad[st_pair],
                    s_lon_rad[st_pair],
                    h_lat_rad[hx_pair],
                    h_lon_rad[hx_pair],
                )
                * circuity
            )

            catch_specs = [
                ("urban_2w_3w", "demand_2w3w", "s_2w_3w_kwh_day", "access_2w_3w"),
                ("urban_4w", "demand_4w", "s_4w_kwh_day", "access_4w"),
                ("highway", "demand_hw", "s_highway_kwh_day", "access_highway"),
            ]
            n_s = len(stations_df)
            for cname, dem_col, sup_col, out_col in catch_specs:
                spec = catch_cfg[cname]
                in_r = d_road_km <= float(spec.radius_km)
                if not np.any(in_r):
                    out[out_col] = 0.0
                    continue

                sp_sub = st_pair[in_r]
                hx_sub = hx_pair[in_r]
                w_sub = decay_weight(d_road_km[in_r], spec)
                nz = w_sub > 0.0
                if not np.any(nz):
                    out[out_col] = 0.0
                    continue
                sp_sub = sp_sub[nz]
                hx_sub = hx_sub[nz]
                w_sub = w_sub[nz]

                dem_vec = out[dem_col].to_numpy(dtype=np.float64)
                sup_vec = stations_df[sup_col].to_numpy(dtype=np.float64)

                # Step 1: Weighted demand W_j in each station's catchment -> ratio R_j = S_j / W_j
                weighted_dem = np.bincount(sp_sub, weights=dem_vec[hx_sub] * w_sub, minlength=n_s)
                ratio_r = np.where(
                    weighted_dem > 1e-6, sup_vec / np.maximum(1.0, weighted_dem), 0.0
                )

                # Step 2: Sum accessible supply ratios back to each hex A_i
                acc_i = np.bincount(hx_sub, weights=ratio_r[sp_sub] * w_sub, minlength=n_h)
                out[out_col] = np.round(acc_i, 6)

            d_tot = np.maximum(1e-9, out["demand_total"].to_numpy(dtype=np.float64))
            w_23 = out["demand_2w3w"].to_numpy(dtype=np.float64) / d_tot
            w_4 = out["demand_4w"].to_numpy(dtype=np.float64) / d_tot
            w_hw = out["demand_hw"].to_numpy(dtype=np.float64) / d_tot
            # Unmapped/0-demand hexes average accessibility across catchments
            zero_d = out["demand_total"].to_numpy(dtype=np.float64) <= 1e-9
            comb = (
                w_23 * out["access_2w_3w"].to_numpy(dtype=np.float64)
                + w_4 * out["access_4w"].to_numpy(dtype=np.float64)
                + w_hw * out["access_highway"].to_numpy(dtype=np.float64)
            )
            comb[zero_d] = (
                0.4 * out.loc[zero_d, "access_2w_3w"].to_numpy(dtype=np.float64)
                + 0.4 * out.loc[zero_d, "access_4w"].to_numpy(dtype=np.float64)
                + 0.2 * out.loc[zero_d, "access_highway"].to_numpy(dtype=np.float64)
            )
            out["accessibility"] = np.round(comb, 6)

    # Monotonic gap_score in [0, 1]: increases with unmet demand, NEVER increases when accessibility rises
    unmet_frac = np.maximum(
        0.0, 1.0 - np.minimum(1.0, out["accessibility"].to_numpy(dtype=np.float64))
    )
    unmet_kwh = out["demand_total"].to_numpy(dtype=np.float64) * unmet_frac
    out["gap_score"] = np.round(np.minimum(1.0, np.log1p(unmet_kwh) / np.log1p(gap_ref)), 6)
    out = out.sort_values(
        ["district_id", "gap_score", "demand_total", "h3_r8"],
        ascending=[True, False, False, True],
    ).reset_index(drop=True)
    out["rank_in_district"] = out.groupby("district_id", sort=False).cumcount() + 1
    return out


def compute_policy_compliance(
    *,
    urban_hex_df: pd.DataFrame,
    stations_df: pd.DataFrame,
    corridors_path: Path,
    states_gdf: gpd.GeoDataFrame,
    policy: PolicyRecsysConfig,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute urban 3x3km grid gaps, highway 25km spacing gaps, HDV 100km gaps, and state scorecard."""
    sp_rules = policy.spacing_rules
    grid_km = float(sp_rules.urban_grid_km)
    hw_max_km = float(sp_rules.highway_spacing_km)
    hdv_max_km = float(sp_rules.heavy_duty_spacing_km)
    adj_m = float(policy.candidate_v2.corridor_adjacency_m)

    gap_rows: list[dict[str, Any]] = []
    score_by_state: dict[str, dict[str, Any]] = {}

    for r in states_gdf[["state_id", "state"]].drop_duplicates("state_id").itertuples(index=False):
        score_by_state[str(r.state_id)] = {
            "state_id": str(r.state_id),
            "state": str(r.state),
            "urban_grid_km": grid_km,
            "highway_spacing_km": hw_max_km,
            "hdv_fast_spacing_km": hdv_max_km,
            "urban_cells_total": 0,
            "urban_cells_covered": 0,
            "urban_grid_pct_covered": 0.0,
            "highway_km_total": 0.0,
            "highway_km_non_compliant": 0.0,
            "hdv_km_non_compliant": 0.0,
            "urban_gap_count": 0,
            "highway_gap_count": 0,
            "hdv_gap_count": 0,
        }

    # --- (a) Urban Grid Cells (urban_grid_km x urban_grid_km) ---
    grid_m = grid_km * 1000.0
    covered_cells: set[tuple[int, int]] = set()
    if not stations_df.empty:
        st_x, st_y = WGS84_TO_LCC.transform(
            stations_df["lon"].to_numpy(dtype=np.float64),
            stations_df["lat"].to_numpy(dtype=np.float64),
        )
        for sx, sy in zip(st_x, st_y, strict=True):
            covered_cells.add((int(np.floor(sx / grid_m)), int(np.floor(sy / grid_m))))

    if not urban_hex_df.empty:
        ux, uy = WGS84_TO_LCC.transform(
            urban_hex_df["lon"].to_numpy(dtype=np.float64),
            urban_hex_df["lat"].to_numpy(dtype=np.float64),
        )
        u_work = urban_hex_df[["state_id", "state", "demand_kwh_day"]].copy()
        u_work["gx"] = np.floor(ux / grid_m).astype(int)
        u_work["gy"] = np.floor(uy / grid_m).astype(int)
        # Canonicalize one row per unique grid cell using its dominant state
        cell_agg = (
            u_work.sort_values("demand_kwh_day", ascending=False)
            .groupby(["gx", "gy"], as_index=False)
            .agg(
                state_id=("state_id", "first"),
                state=("state", "first"),
                cell_demand=("demand_kwh_day", "sum"),
            )
        )
        max_cell_dem = max(1.0, float(cell_agg["cell_demand"].quantile(0.95)))
        cell_area = round(grid_km * grid_km, 4)

        for row in cell_agg.itertuples(index=False):
            sid = str(row.state_id)
            if sid not in score_by_state:
                continue
            sc = score_by_state[sid]
            sc["urban_cells_total"] += 1
            if (int(row.gx), int(row.gy)) in covered_cells:
                sc["urban_cells_covered"] += 1
            else:
                sc["urban_gap_count"] += 1
                x0, y0 = float(row.gx) * grid_m, float(row.gy) * grid_m
                poly_lcc = box(x0, y0, x0 + grid_m, y0 + grid_m)
                bx, by = poly_lcc.exterior.xy
                wlons, wlats = LCC_TO_WGS84.transform(np.asarray(bx), np.asarray(by))
                wkt = shapely.Polygon(zip(wlons, wlats, strict=True)).wkt
                gid = "UG_" + hashlib.sha1(f"{sid}|{row.gx}|{row.gy}".encode()).hexdigest()[:20]
                sev = round(min(1.0, 0.35 + 0.65 * (float(row.cell_demand) / max_cell_dem)), 4)
                gap_rows.append(
                    {
                        "gap_id": gid,
                        "type": "urban_grid",
                        "state_id": sid,
                        "state": str(row.state),
                        "wkt": wkt,
                        "length_or_area": cell_area,
                        "severity": sev,
                        "corridor_ref": None,
                        "road_side": None,
                        "details": json.dumps(
                            {
                                "gx": int(row.gx),
                                "gy": int(row.gy),
                                "demand_kwh_day": round(float(row.cell_demand), 2),
                            }
                        ),
                    }
                )

    for sc in score_by_state.values():
        if sc["urban_cells_total"] > 0:
            sc["urban_grid_pct_covered"] = round(
                100.0 * sc["urban_cells_covered"] / sc["urban_cells_total"], 2
            )

    # --- (b) & (c) Highway Corridor Spacing (>25 km) & HDV Spacing (>100 km) ---
    if corridors_path.exists():
        classes = tuple(policy.e2sfca.compliance_corridor_classes)
        where_sql = "highway IN (" + ",".join(f"'{c}'" for c in classes) + ")"
        corr = pyogrio.read_dataframe(
            corridors_path, where=where_sql, columns=["osm_id", "name", "highway", "other_tags"]
        )
        if not corr.empty:
            refs = corr["other_tags"].fillna("").str.extract(r'"ref"=>"([^"]+)"', expand=False)
            names = corr["name"].fillna("").astype(str).str.strip()
            ckey = refs.fillna("").astype(str).str.strip()
            ckey = ckey.where(ckey != "", names)
            corr["corridor_ref"] = ckey
            named = corr[corr["corridor_ref"].ne("")].copy().to_crs("EPSG:7755")

            corridor_lines: list[tuple[str, Any]] = []
            # Dense corridor points for fast station-to-corridor matching
            dense_x: list[np.ndarray] = []
            dense_y: list[np.ndarray] = []
            dense_tx: list[np.ndarray] = []
            dense_ty: list[np.ndarray] = []
            dense_cid: list[np.ndarray] = []
            dense_ch: list[np.ndarray] = []

            for cid, grp in named.groupby("corridor_ref", sort=False):
                merged = shapely.line_merge(shapely.GeometryCollection(grp.geometry.tolist()))
                lines = (
                    list(merged.geoms)
                    if hasattr(merged, "geoms")
                    else ([merged] if merged.geom_type == "LineString" else [])
                )
                for p_idx, ln in enumerate(lines):
                    L_m = float(ln.length)
                    if L_m < hw_max_km * 1000.0:
                        continue
                    c_id = f"{cid}#{p_idx}"
                    corridor_lines.append((c_id, ln))
                    seg_ln = shapely.segmentize(ln, max_segment_length=250.0)
                    cxy = shapely.get_coordinates(seg_ln)
                    dx = np.diff(cxy[:, 0], append=cxy[-1, 0])
                    dy = np.diff(cxy[:, 1], append=cxy[-1, 1])
                    if len(dx) >= 2:
                        dx[-1], dy[-1] = dx[-2], dy[-2]
                    dn = np.hypot(dx, dy)
                    nz = dn > 1e-6
                    dx[nz] /= dn[nz]
                    dy[nz] /= dn[nz]
                    steps = np.hypot(
                        np.diff(cxy[:, 0], prepend=cxy[0, 0]),
                        np.diff(cxy[:, 1], prepend=cxy[0, 1]),
                    )
                    ch_km = np.cumsum(steps) / 1000.0
                    dense_x.append(cxy[:, 0])
                    dense_y.append(cxy[:, 1])
                    dense_tx.append(dx)
                    dense_ty.append(dy)
                    dense_cid.append(np.full(len(cxy), c_id, dtype=object))
                    dense_ch.append(ch_km)

            if corridor_lines:
                # Spatial state assignment for each corridor stretch midpoint
                line_geoms_lcc = [ln for _, ln in corridor_lines]
                mids = [ln.interpolate(0.5, normalized=True) for ln in line_geoms_lcc]
                mid_lons, mid_lats = LCC_TO_WGS84.transform(
                    np.array([m.x for m in mids]), np.array([m.y for m in mids])
                )
                mid_gdf = gpd.GeoDataFrame(
                    {
                        "cid": [c for c, _ in corridor_lines],
                        "len_km": [ln.length / 1000.0 for ln in line_geoms_lcc],
                    },
                    geometry=gpd.points_from_xy(mid_lons, mid_lats),
                    crs="EPSG:4326",
                )
                mid_st = gpd.sjoin(
                    mid_gdf,
                    states_gdf[["state_id", "state", "geometry"]],
                    how="left",
                    predicate="within",
                )
                mid_st = mid_st[~mid_st.index.duplicated(keep="first")]
                corr_state_map = {
                    str(r.cid): (
                        str(r.state_id) if pd.notna(r.state_id) else None,
                        str(r.state) if pd.notna(r.state) else "All India",
                    )
                    for r in mid_st.itertuples(index=False)
                }
                for cid_s, ln in corridor_lines:
                    sid_opt, _ = corr_state_map.get(cid_s, (None, "All India"))
                    if sid_opt and sid_opt in score_by_state:
                        # 2 sides per corridor
                        score_by_state[sid_opt]["highway_km_total"] += (
                            2.0 * float(ln.length) / 1000.0
                        )

                ax = np.concatenate(dense_x)
                ay = np.concatenate(dense_y)
                atx = np.concatenate(dense_tx)
                aty = np.concatenate(dense_ty)
                acid = np.concatenate(dense_cid)
                ach = np.concatenate(dense_ch)
                corr_tree = cKDTree(np.column_stack([ax, ay]))

                def _eval_corridor_gaps(
                    sub_stations: pd.DataFrame,
                    *,
                    gap_type: str,
                    thresh_km: float,
                    count_key: str,
                    km_key: str,
                ) -> None:
                    # Map stations to (corridor_chain_id, road_side) -> sorted chainages
                    side_ch: dict[tuple[str, str], list[float]] = {}
                    if not sub_stations.empty:
                        sx, sy = WGS84_TO_LCC.transform(
                            sub_stations["lon"].to_numpy(dtype=np.float64),
                            sub_stations["lat"].to_numpy(dtype=np.float64),
                        )
                        dists, idxs = corr_tree.query(
                            np.column_stack([sx, sy]), distance_upper_bound=adj_m
                        )
                        valid = np.isfinite(dists)
                        for si in np.flatnonzero(valid):
                            j = int(idxs[si])
                            cid_k = str(acid[j])
                            ch_val = float(ach[j])
                            cross = float(atx[j] * (sy[si] - ay[j]) - aty[j] * (sx[si] - ax[j]))
                            if cross > 1.0:
                                side_ch.setdefault((cid_k, "left"), []).append(ch_val)
                            elif cross < -1.0:
                                side_ch.setdefault((cid_k, "right"), []).append(ch_val)
                            else:
                                side_ch.setdefault((cid_k, "left"), []).append(ch_val)
                                side_ch.setdefault((cid_k, "right"), []).append(ch_val)

                    for cid_k, ln in corridor_lines:
                        L_km = float(ln.length) / 1000.0
                        if L_km <= thresh_km:
                            continue
                        for side in ("left", "right"):
                            pts = sorted(side_ch.get((cid_k, side), []))
                            stops = [0.0, *[p for p in pts if 0.0 < p < L_km], L_km]
                            for idx_gap in range(len(stops) - 1):
                                a_km = stops[idx_gap]
                                b_km = stops[idx_gap + 1]
                                gap_len = b_km - a_km
                                if gap_len > thresh_km:
                                    sub_ln = substring(ln, a_km * 1000.0, b_km * 1000.0)
                                    if sub_ln.geom_type != "LineString":
                                        continue
                                    g_mid = sub_ln.interpolate(0.5, normalized=True)
                                    mlo, mla = LCC_TO_WGS84.transform(
                                        float(g_mid.x), float(g_mid.y)
                                    )
                                    # Match state at gap midpoint via fallback map
                                    sid, sname = corr_state_map.get(cid_k, (None, "All India"))
                                    if sid is None:
                                        continue
                                    g_wgs = (
                                        gpd.GeoSeries([sub_ln], crs="EPSG:7755")
                                        .to_crs("EPSG:4326")
                                        .iloc[0]
                                    )
                                    gid = (
                                        "HW_" if gap_type == "highway_spacing" else "HDV_"
                                    ) + hashlib.sha1(
                                        f"{gap_type}|{cid_k}|{side}|{a_km:.2f}".encode()
                                    ).hexdigest()[:20]
                                    sev = round(
                                        min(1.0, (gap_len - thresh_km) / max(1.0, thresh_km)), 4
                                    )
                                    gap_rows.append(
                                        {
                                            "gap_id": gid,
                                            "type": gap_type,
                                            "state_id": sid,
                                            "state": sname,
                                            "wkt": g_wgs.wkt,
                                            "length_or_area": round(gap_len, 3),
                                            "severity": sev,
                                            "corridor_ref": cid_k.split("#")[0],
                                            "road_side": side,
                                            "details": json.dumps(
                                                {
                                                    "corridor_chain": cid_k,
                                                    "start_km": round(a_km, 2),
                                                    "end_km": round(b_km, 2),
                                                    "mid_lat": round(mla, 5),
                                                    "mid_lon": round(mlo, 5),
                                                }
                                            ),
                                        }
                                    )
                                    if sid in score_by_state:
                                        score_by_state[sid][count_key] += 1
                                        score_by_state[sid][km_key] += gap_len

                _eval_corridor_gaps(
                    stations_df,
                    gap_type="highway_spacing",
                    thresh_km=hw_max_km,
                    count_key="highway_gap_count",
                    km_key="highway_km_non_compliant",
                )
                hdv_stations = (
                    stations_df[stations_df["is_hdv"].astype(bool)].copy()
                    if not stations_df.empty
                    else stations_df
                )
                _eval_corridor_gaps(
                    hdv_stations,
                    gap_type="hdv_spacing",
                    thresh_km=hdv_max_km,
                    count_key="hdv_gap_count",
                    km_key="hdv_km_non_compliant",
                )

    for sc in score_by_state.values():
        sc["highway_km_total"] = round(float(sc["highway_km_total"]), 2)
        sc["highway_km_non_compliant"] = round(float(sc["highway_km_non_compliant"]), 2)
        sc["hdv_km_non_compliant"] = round(float(sc["hdv_km_non_compliant"]), 2)

    scorecard_rows = sorted(score_by_state.values(), key=lambda r: r["state"])
    return gap_rows, scorecard_rows


def _write_scorecard_markdown(
    summary: AccessComplianceSummary,
    scorecard_rows: list[dict[str, Any]],
    out_path: Path,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Phase 3 Policy Compliance Scorecard & Supply Gap Summary",
        "",
        f"- **Runtime:** `{summary.runtime_seconds:.2f} s`",
        f"- **Active stations (`core.stations` + `core.charger_units`):** `{summary.stations_active:,}` (`{summary.total_supply_kw:,.1f} kW` total dual-gun-capped capacity; `{summary.hdv_capable_stations:,}` HDV-capable stations)",
        f"- **`core.gap_hex` rows:** `{summary.gap_hex_rows:,}` across horizons `{summary.horizon_years}`",
        f"- **`core.policy_gaps` rows:** `{summary.policy_gap_rows:,}` (`urban_grid`: `{summary.urban_grid_gaps:,}`, `highway_spacing`: `{summary.highway_spacing_gaps:,}`, `hdv_spacing`: `{summary.hdv_spacing_gaps:,}`)",
        "",
        "| State / UT | Urban Cells | Covered | Urban Grid % | Corridor km (2-side) | Highway Non-Compliant km | HDV Non-Compliant km | Urban / Hwy / HDV Gaps |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in scorecard_rows:
        lines.append(
            f"| {r['state']} | {r['urban_cells_total']:,} | {r['urban_cells_covered']:,} | "
            f"{r['urban_grid_pct_covered']:.1f}% | {r['highway_km_total']:,.1f} | "
            f"{r['highway_km_non_compliant']:,.1f} | {r['hdv_km_non_compliant']:,.1f} | "
            f"{r['urban_gap_count']} / {r['highway_gap_count']} / {r['hdv_gap_count']} |"
        )
    lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")


def build_supply_gaps_and_compliance(
    *,
    engine: Engine | None = None,
    policy: PolicyRecsysConfig | None = None,
    scorecard_path: Path | None = None,
    batch_size: int = 25000,
) -> AccessComplianceSummary:
    """Compute E2SFCA gaps (`core.gap_hex`) and MoP/PM E-DRIVE compliance (`core.policy_gaps`, `core.policy_compliance_scorecard`)."""
    t0 = time.perf_counter()
    eng = engine or get_engine()
    pol = policy or load_recsys_policy()
    out_md = scorecard_path or (REPO_ROOT / "docs" / "recsys_compliance_scorecard.md")

    stations_df = load_station_supply(eng, pol)
    total_kw = float(stations_df["s_total_kw"].sum()) if not stations_df.empty else 0.0
    hdv_cnt = int(stations_df["is_hdv"].sum()) if not stations_df.empty else 0

    horizon_years = list(pol.demand_surface.horizon_years)
    gap_hex_records: list[dict[str, Any]] = []

    with eng.connect() as conn:
        for yr in horizon_years:
            d_rows = (
                conn.execute(
                    text(
                        """
                        SELECT
                            h3_r8, state_id, state, district_id, district,
                            ST_Y(geom) AS lat, ST_X(geom) AS lon,
                            (ev_demand_2w + ev_demand_3w + ev_demand_4w + ev_demand_bus_truck)::double precision AS total_evs,
                            ev_demand_2w::double precision AS d2w,
                            ev_demand_3w::double precision AS d3w,
                            ev_demand_4w::double precision AS d4w,
                            ev_demand_bus_truck::double precision AS dhw,
                            demand_kwh_day::double precision AS demand_total
                        FROM core.demand_hex
                        WHERE horizon_year = :yr;
                        """
                    ),
                    {"yr": int(yr)},
                )
                .mappings()
                .fetchall()
            )
            hdf = pd.DataFrame([dict(r) for r in d_rows])
            if hdf.empty:
                continue
            ev_sum = np.maximum(1e-9, hdf["total_evs"].to_numpy(dtype=np.float64))
            d_tot = hdf["demand_total"].to_numpy(dtype=np.float64)
            hdf["demand_2w3w"] = (
                (hdf["d2w"].to_numpy(dtype=np.float64) + hdf["d3w"].to_numpy(dtype=np.float64))
                / ev_sum
            ) * d_tot
            hdf["demand_4w"] = (hdf["d4w"].to_numpy(dtype=np.float64) / ev_sum) * d_tot
            hdf["demand_hw"] = (hdf["dhw"].to_numpy(dtype=np.float64) / ev_sum) * d_tot

            acc_df = compute_e2sfca_access(hdf, stations_df, pol)
            for row in acc_df.itertuples(index=False):
                gap_hex_records.append(
                    {
                        "h3_r8": str(row.h3_r8),
                        "state_id": str(row.state_id),
                        "state": str(row.state),
                        "district_id": str(row.district_id),
                        "district": str(row.district),
                        "horizon_year": int(yr),
                        "lat": float(row.lat),
                        "lon": float(row.lon),
                        "demand": float(row.demand_total),
                        "accessibility": float(row.accessibility),
                        "access_2w_3w": float(row.access_2w_3w),
                        "access_4w": float(row.access_4w),
                        "access_highway": float(row.access_highway),
                        "gap_score": float(row.gap_score),
                        "rank_in_district": int(row.rank_in_district),
                    }
                )

        # Populated urban cluster hexes (`pop_density >= urban_cluster_min_pop_km2`) joined with latest horizon demand
        latest_yr = max(horizon_years)
        urban_rows = (
            conn.execute(
                text(
                    """
                    WITH pop_hex AS (
                        SELECT DISTINCT ON (h3_r8) h3_r8, MAX(pop_density) AS pop_d
                        FROM core.candidate_sites_v2
                        GROUP BY h3_r8
                        HAVING MAX(pop_density) >= :min_pop
                    )
                    SELECT dh.h3_r8, dh.state_id, dh.state, ST_Y(dh.geom) AS lat, ST_X(dh.geom) AS lon,
                           dh.demand_kwh_day
                    FROM core.demand_hex dh
                    JOIN pop_hex ph ON ph.h3_r8 = dh.h3_r8
                    WHERE dh.horizon_year = :yr;
                    """
                ),
                {
                    "min_pop": float(pol.e2sfca.urban_cluster_min_pop_km2),
                    "yr": int(latest_yr),
                },
            )
            .mappings()
            .fetchall()
        )
        urban_hex_df = pd.DataFrame([dict(r) for r in urban_rows])

    states_gdf, _ = _load_admin_geoms(eng)
    corr_path = REPO_ROOT / "EV-Roads" / "india_corridors.gpkg"
    policy_gap_rows, scorecard_rows = compute_policy_compliance(
        urban_hex_df=urban_hex_df,
        stations_df=stations_df,
        corridors_path=corr_path,
        states_gdf=states_gdf,
        policy=pol,
    )

    with eng.begin() as conn:
        conn.execute(text("TRUNCATE TABLE core.gap_hex;"))
        gh_sql = text(
            """
            INSERT INTO core.gap_hex (
                h3_r8, state_id, state, district_id, district, horizon_year, geom,
                demand, accessibility, access_2w_3w, access_4w, access_highway,
                gap_score, rank_in_district
            )
            VALUES (
                :h3_r8, :state_id, :state, :district_id, :district, :horizon_year,
                ST_SetSRID(ST_MakePoint(:lon, :lat), 4326),
                :demand, :accessibility, :access_2w_3w, :access_4w, :access_highway,
                :gap_score, :rank_in_district
            );
            """
        )
        for i in range(0, len(gap_hex_records), batch_size):
            conn.execute(gh_sql, gap_hex_records[i : i + batch_size])

        conn.execute(text("TRUNCATE TABLE core.policy_gaps;"))
        pg_sql = text(
            """
            INSERT INTO core.policy_gaps (
                gap_id, type, state_id, state, geom, length_or_area, severity,
                corridor_ref, road_side, details
            )
            VALUES (
                :gap_id, :type, :state_id, :state, ST_GeomFromText(:wkt, 4326),
                :length_or_area, :severity, :corridor_ref, :road_side, CAST(:details AS jsonb)
            )
            ON CONFLICT (gap_id) DO NOTHING;
            """
        )
        for i in range(0, len(policy_gap_rows), batch_size):
            conn.execute(pg_sql, policy_gap_rows[i : i + batch_size])

        conn.execute(text("TRUNCATE TABLE core.policy_compliance_scorecard;"))
        sc_sql = text(
            """
            INSERT INTO core.policy_compliance_scorecard (
                state_id, state, urban_grid_km, highway_spacing_km, hdv_fast_spacing_km,
                urban_cells_total, urban_cells_covered, urban_grid_pct_covered,
                highway_km_total, highway_km_non_compliant, hdv_km_non_compliant,
                urban_gap_count, highway_gap_count, hdv_gap_count
            )
            VALUES (
                :state_id, :state, :urban_grid_km, :highway_spacing_km, :hdv_fast_spacing_km,
                :urban_cells_total, :urban_cells_covered, :urban_grid_pct_covered,
                :highway_km_total, :highway_km_non_compliant, :hdv_km_non_compliant,
                :urban_gap_count, :highway_gap_count, :hdv_gap_count
            );
            """
        )
        if scorecard_rows:
            conn.execute(sc_sql, scorecard_rows)

        conn.execute(text("ANALYZE core.gap_hex;"))
        conn.execute(text("ANALYZE core.policy_gaps;"))
        conn.execute(text("ANALYZE core.policy_compliance_scorecard;"))

    n_urb = sum(1 for r in policy_gap_rows if r["type"] == "urban_grid")
    n_hw = sum(1 for r in policy_gap_rows if r["type"] == "highway_spacing")
    n_hdv = sum(1 for r in policy_gap_rows if r["type"] == "hdv_spacing")

    elapsed = round(time.perf_counter() - t0, 2)
    summary = AccessComplianceSummary(
        horizon_years=horizon_years,
        stations_active=len(stations_df),
        total_supply_kw=round(total_kw, 2),
        hdv_capable_stations=hdv_cnt,
        gap_hex_rows=len(gap_hex_records),
        policy_gap_rows=len(policy_gap_rows),
        urban_grid_gaps=n_urb,
        highway_spacing_gaps=n_hw,
        hdv_spacing_gaps=n_hdv,
        states_in_scorecard=len(scorecard_rows),
        runtime_seconds=elapsed,
        scorecard_path=str(out_md),
    )
    _write_scorecard_markdown(summary, scorecard_rows, out_md)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compute Phase 3 supply, E2SFCA gaps, and MoP/PM E-DRIVE compliance scorecard"
    )
    parser.add_argument("--scorecard-path", default=None, help="Output markdown scorecard path.")
    args = parser.parse_args(argv)
    res = build_supply_gaps_and_compliance(
        scorecard_path=Path(args.scorecard_path) if args.scorecard_path else None
    )
    print(json.dumps(res.__dict__, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
