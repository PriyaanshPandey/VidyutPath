"""Phase 2 Demand Surface: dasymetric H3 res-8 urban hex demand + 5 km highway corridor demand."""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import pyogrio
import shapely
from pyproj import Transformer
from scipy.spatial import cKDTree
from shapely.ops import substring
from sqlalchemy import text
from sqlalchemy.engine import Engine

from api.v1_db import (
    load_ev_registrations_from_db,
    load_forecast_bundle_from_db,
    load_states_admin_from_db,
)
from db.connection import get_engine
from evplan.config.loader import load_config
from evplan.config.models import RunConfig
from evplan.forecast.engine import state_growth_multipliers
from evplan.recsys.candidates_v2 import _load_admin_geoms, _sample_raster_fast
from evplan.recsys.schemas import (
    DemandDisaggregationWeights,
    PolicyRecsysConfig,
    load_demand_weights,
    load_recsys_policy,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
WGS84_TO_LCC = Transformer.from_crs("EPSG:4326", "EPSG:7755", always_xy=True)
LCC_TO_WGS84 = Transformer.from_crs("EPSG:7755", "EPSG:4326", always_xy=True)


@dataclass(frozen=True)
class DemandSurfaceBuildSummary:
    horizon_years: list[int]
    demand_hex_rows: int
    unique_hexes: int
    mapped_districts: int
    corridor_seg_rows: int
    unique_corridors: int
    max_conservation_rel_error_pct: float
    runtime_seconds: float
    notes_path: str


def _scenario_key(scenario: str) -> str:
    s = str(scenario or "base").strip().lower()
    if s in {"conservative", "low"}:
        return "conservative"
    if s in {"optimistic", "high"}:
        return "optimistic"
    return "base"


def _energy_per_vehicle_kwh_day(cfg: RunConfig, policy: PolicyRecsysConfig) -> dict[str, float]:
    """Compute public charging kWh/day per EV for 2W, 3W, 4W, BUS, OTHER from config."""
    vparams = cfg.params.demand.vehicle_params
    k_day = float(cfg.params.demand.kappa_day)
    out: dict[str, float] = {}
    for cat in ("2W", "3W", "4W", "BUS"):
        vp = vparams[cat]
        pub_share = max(0.0, min(1.0, 1.0 - vp.home_share_prior * vp.home_energy_share))
        out[cat] = float(k_day * vp.daily_km * vp.kwh_per_km / vp.charge_eff * pub_share)
    oe = policy.demand_surface.other_vehicle_energy
    out["OTHER"] = float(k_day * oe.daily_km * oe.kwh_per_km / oe.charge_eff * oe.public_share)
    return out


def _compute_hex_covariates(
    engine: Engine,
    *,
    hex_res: int,
    highways_path: Path,
    pois_path: Path,
    pop_tif: Path,
    ntl_tif: Path,
) -> pd.DataFrame:
    """Assemble active H3 res-8 hexes per district and compute pop, nightlights, road_km & commercial POI density."""
    with engine.connect() as conn:
        cand_hex_rows = conn.execute(
            text(
                """
                SELECT DISTINCT ON (c.h3_r8)
                    c.h3_r8,
                    d.state_id,
                    s.name AS state,
                    d.district_id,
                    d.name AS district,
                    c.pop_density,
                    c.nightlights
                FROM core.candidate_sites_v2 c
                JOIN core.districts d ON d.district_id = c.district_id
                JOIN core.states s ON s.state_id = d.state_id
                WHERE c.district_id IS NOT NULL
                ORDER BY c.h3_r8, c.pop_density DESC;
                """
            )
        ).fetchall()

        dist_rows = conn.execute(
            text(
                """
                SELECT
                    d.district_id,
                    d.name AS district,
                    d.state_id,
                    s.name AS state,
                    ST_Y(ST_PointOnSurface(d.geom)) AS lat,
                    ST_X(ST_PointOnSurface(d.geom)) AS lon
                FROM core.districts d
                JOIN core.states s ON s.state_id = d.state_id;
                """
            )
        ).fetchall()

        poi_cand_rows = conn.execute(
            text(
                """
                SELECT h3_r8, COUNT(*) AS cnt
                FROM core.candidate_sites_v2
                WHERE poi_type <> 'corridor_virtual'
                GROUP BY h3_r8;
                """
            )
        ).fetchall()

    base_df = pd.DataFrame(
        [
            {
                "h3_r8": str(r[0]),
                "state_id": str(r[1]),
                "state": str(r[2]),
                "district_id": str(r[3]),
                "district": str(r[4]),
            }
            for r in cand_hex_rows
        ]
    )

    covered_dists = set(base_df["district_id"].unique()) if not base_df.empty else set()

    # Ensure every district has at least one centroid H3 hex even if sparse
    extra_dist_hexes: list[dict[str, str]] = []
    for did, dname, sid, sname, la, lo in dist_rows:
        hx = h3.latlng_to_cell(float(la), float(lo), hex_res)
        if str(did) not in covered_dists:
            extra_dist_hexes.append(
                {
                    "h3_r8": hx,
                    "state_id": str(sid),
                    "state": str(sname),
                    "district_id": str(did),
                    "district": str(dname),
                }
            )
            covered_dists.add(str(did))

    if extra_dist_hexes:
        base_df = pd.concat([base_df, pd.DataFrame(extra_dist_hexes)], ignore_index=True)

    # Hex center coordinates + vectorized raster lookup (WorldPop + VIIRS)
    centers = [h3.cell_to_latlng(hx) for hx in base_df["h3_r8"]]
    c_lats = np.array([c[0] for c in centers], dtype=np.float64)
    c_lons = np.array([c[1] for c in centers], dtype=np.float64)
    base_df["lat"] = c_lats
    base_df["lon"] = c_lons
    base_df["pop_density"] = _sample_raster_fast(pop_tif, c_lons, c_lats, default=0.0)
    base_df["nightlights"] = _sample_raster_fast(ntl_tif, c_lons, c_lats, default=0.0)

    # Road length proxy per H3 hex (km): segmentize driving roads every ~0.0045 deg (~500 m)
    road_counts: dict[str, float] = {}
    if highways_path.exists():
        hw_df = pyogrio.read_dataframe(
            highways_path,
            where="highway IS NOT NULL",
            columns=[],
        )
        if not hw_df.empty:
            seg = shapely.segmentize(hw_df.geometry.to_numpy(), max_segment_length=0.0045)
            coords_xy = shapely.get_coordinates(seg)
            # Only compute H3 cells for points overlapping active India bbox
            in_b = (
                (coords_xy[:, 1] >= 6.0)
                & (coords_xy[:, 1] <= 37.5)
                & (coords_xy[:, 0] >= 68.0)
                & (coords_xy[:, 0] <= 97.6)
            )
            coords_xy = coords_xy[in_b]
            road_hex_series = pd.Series(
                [h3.latlng_to_cell(float(la), float(lo), hex_res) for lo, la in coords_xy]
            )
            vc = road_hex_series.value_counts()
            # Each 500 m vertex approximates 0.50 km of road centerline
            road_counts = {str(k): float(v) * 0.5 for k, v in vc.items()}

    base_df["road_km"] = base_df["h3_r8"].map(lambda hx: road_counts.get(hx, 0.0)).astype(float)

    # Commercial POI density per H3 hex (from candidate_sites_v2 non-virtual POIs + all tagged OSM POIs)
    poi_counts: dict[str, float] = {str(r[0]): float(r[1]) for r in poi_cand_rows}
    if pois_path.exists():
        p_df = pyogrio.read_dataframe(pois_path, columns=["other_tags"])
        tags = p_df["other_tags"].fillna("").astype(str).str.lower()
        comm_mask = tags.str.contains('"amenity"=>|"shop"=>|"tourism"=>|"office"=>', regex=True)
        sub_p = p_df[comm_mask]
        if not sub_p.empty:
            px = sub_p.geometry.x.to_numpy()
            py = sub_p.geometry.y.to_numpy()
            p_hex_series = pd.Series(
                [
                    h3.latlng_to_cell(float(la), float(lo), hex_res)
                    for lo, la in zip(py, px, strict=True)
                ]
            )
            p_vc = p_hex_series.value_counts()
            for hx_k, cnt_v in p_vc.items():
                hx_s = str(hx_k)
                poi_counts[hx_s] = max(poi_counts.get(hx_s, 0.0), float(cnt_v))

    base_df["poi_count"] = base_df["h3_r8"].map(lambda hx: poi_counts.get(hx, 0.0)).astype(float)
    return base_df


def compute_dasymetric_hex_weights(
    hex_df: pd.DataFrame,
    weights: DemandDisaggregationWeights,
) -> pd.DataFrame:
    """Compute within-district `[0,1]` normalised features and `weight_share` summing strictly to `1.0` per district."""
    if hex_df.empty:
        out = hex_df.copy()
        out["weight_share"] = pd.Series(dtype=float)
        return out

    df = hex_df.copy()

    def _minmax_within_group(s: pd.Series) -> pd.Series:
        s_min = float(s.min())
        s_max = float(s.max())
        span = s_max - s_min
        if span > 1e-12:
            return (s - s_min) / span
        if s_max > 0.0:
            return pd.Series(1.0, index=s.index)
        return pd.Series(0.0, index=s.index)

    for col in ("pop_density", "nightlights", "road_km", "poi_count"):
        df[f"_{col}_norm"] = df.groupby("district_id", sort=False)[col].transform(
            _minmax_within_group
        )

    raw_w = (
        float(weights.pop_density) * df["_pop_density_norm"]
        + float(weights.nightlights) * df["_nightlights_norm"]
        + float(weights.road_length_density) * df["_road_km_norm"]
        + float(weights.commercial_poi_density) * df["_poi_count_norm"]
    )
    df["_raw_w"] = raw_w
    grp_sum = df.groupby("district_id", sort=False)["_raw_w"].transform("sum")
    grp_cnt = df.groupby("district_id", sort=False)["_raw_w"].transform("count")

    # Fallback uniformly inside a district if all covariates are identically zero
    df["weight_share"] = np.where(
        grp_sum > 1e-12,
        df["_raw_w"] / grp_sum,
        1.0 / np.maximum(1, grp_cnt),
    )
    return df.drop(
        columns=[
            "_pop_density_norm",
            "_nightlights_norm",
            "_road_km_norm",
            "_poi_count_norm",
            "_raw_w",
        ]
    )


def _compute_state_multipliers_by_year(
    cfg: RunConfig,
    engine: Engine,
    horizon_years: list[int],
) -> tuple[dict[tuple[int, str, str], float], dict[str, float]]:
    """Return `(year, scenario, state_id) -> growth_multiplier` plus `state_id -> 12m_ev_flow_share`."""
    fc_bundle = load_forecast_bundle_from_db(cfg, root_dir=REPO_ROOT, engine=engine)
    boundaries = load_states_admin_from_db(engine=engine)
    ev_reg = load_ev_registrations_from_db(engine=engine)
    pres_evs = (
        ev_reg.groupby("state_code", as_index=False)["registrations"]
        .sum()
        .set_index("state_code")["registrations"]
        .to_dict()
    )

    with engine.connect() as conn:
        st_rows = conn.execute(text("SELECT state_id, name FROM core.states;")).fetchall()
        sh_rows = conn.execute(
            text(
                """
                SELECT
                    st.state_id,
                    SUM(fh.flow)::double precision AS flow_12m,
                    SUM(fh.total_vehicles)::double precision AS tot_12m
                FROM core.forecast_history fh
                JOIN core.states st ON st.state_id = fh.state_id
                WHERE fh.month >= '2025-06-01'
                GROUP BY st.state_id;
                """
            )
        ).fetchall()
        dec26_rows = conn.execute(
            text(
                """
                SELECT state_id, scenario, stock_value
                FROM core.forecast_state_monthly
                WHERE month = '2026-12-01' AND state_id IS NOT NULL;
                """
            )
        ).fetchall()

    # Baseline 2026 EV traffic share per state
    ev_share_2026: dict[str, float] = {}
    for sid, f12, t12 in sh_rows:
        if t12 and float(t12) > 0.0:
            ev_share_2026[str(sid)] = max(0.01, min(0.85, float(f12) / float(t12)))
    for sid, _ in st_rows:
        ev_share_2026.setdefault(str(sid), 0.086)  # All-India 12m average fallback

    dec26_map = {(str(r[0]), str(r[1])): float(r[2]) for r in dec26_rows}
    mults_out: dict[tuple[int, str, str], float] = {}
    for yr in horizon_years:
        if int(yr) <= 2026:
            for sid, _ in st_rows:
                s_id = str(sid)
                b26 = dec26_map.get((s_id, "base"), 1.0)
                c26 = dec26_map.get((s_id, "conservative"), b26)
                o26 = dec26_map.get((s_id, "optimistic"), b26)
                r_low = min(1.0, max(0.5, c26 / max(1.0, b26)))
                r_high = max(1.0, min(1.5, o26 / max(1.0, b26)))
                mults_out[(int(yr), "base", s_id)] = 1.0
                mults_out[(int(yr), "conservative", s_id)] = r_low
                mults_out[(int(yr), "optimistic", s_id)] = r_high
        else:
            for scen in ("conservative", "base", "optimistic"):
                m_dict = state_growth_multipliers(
                    fc_bundle,
                    boundaries,
                    target_year=int(yr),
                    pathway=scen,  # type: ignore[arg-type]
                    present_evs_by_state=pres_evs,
                )
                for sid, _ in st_rows:
                    s_id = str(sid)
                    mults_out[(int(yr), scen, s_id)] = float(m_dict.get(s_id, 1.0))

    # Enforce monotonic ordering conservative <= base <= optimistic per (year, state)
    for yr in horizon_years:
        for sid, _ in st_rows:
            s_id = str(sid)
            mb = mults_out[(int(yr), "base", s_id)]
            ml = min(mb, mults_out[(int(yr), "conservative", s_id)])
            mh = max(mb, mults_out[(int(yr), "optimistic", s_id)])
            mults_out[(int(yr), "conservative", s_id)] = ml
            mults_out[(int(yr), "base", s_id)] = mb
            mults_out[(int(yr), "optimistic", s_id)] = mh

    return mults_out, ev_share_2026


def _build_corridor_segments(
    corridors_path: Path,
    engine: Engine,
    policy: PolicyRecsysConfig,
    *,
    mults_by_state: dict[tuple[int, str, str], float],
    ev_share_2026: dict[str, float],
) -> tuple[list[dict[str, Any]], int]:
    """Discretize highway corridors into 5 km chainage segments, IDW-interpolate toll PCU, and compute horizon demand."""
    ds_cfg = policy.demand_surface
    classes = tuple(policy.candidate_v2.corridor_highway_classes)
    where_sql = "highway IN (" + ",".join(f"'{c}'" for c in classes) + ")"
    corr = pyogrio.read_dataframe(
        corridors_path, where=where_sql, columns=["osm_id", "name", "highway", "other_tags"]
    )
    if corr.empty:
        return [], 0

    refs = corr["other_tags"].fillna("").str.extract(r'"ref"=>"([^"]+)"', expand=False)
    names = corr["name"].fillna("").astype(str).str.strip()
    corr_key = refs.fillna("").astype(str).str.strip()
    corr_key = corr_key.where(corr_key != "", names)
    corr["corridor_id"] = corr_key
    named = corr[corr["corridor_id"].ne("")].copy().to_crs("EPSG:7755")

    seg_len_m = float(ds_cfg.segment_length_km) * 1000.0
    seg_records: list[dict[str, Any]] = []
    unique_corrs: set[str] = set()

    for cid, grp in named.groupby("corridor_id", sort=False):
        merged = shapely.line_merge(shapely.GeometryCollection(grp.geometry.tolist()))
        lines = (
            list(merged.geoms)
            if hasattr(merged, "geoms")
            else ([merged] if merged.geom_type == "LineString" else [])
        )
        hw_mode = str(grp["highway"].mode().iloc[0])
        cum_m = 0.0
        seg_idx = 0
        for ln in lines:
            L = float(ln.length)
            if L < 1000.0:
                cum_m += L
                continue
            start_m = 0.0
            while start_m < L - 250.0:
                end_m = min(L, start_m + seg_len_m)
                sub_line = substring(ln, start_m, end_m)
                if sub_line.geom_type == "LineString" and sub_line.length >= 250.0:
                    mid = sub_line.interpolate(0.5, normalized=True)
                    seg_records.append(
                        {
                            "corridor_id": str(cid),
                            "seg_id": f"SEG_{seg_idx:04d}",
                            "chainage_km": round((cum_m + 0.5 * (start_m + end_m)) / 1000.0, 3),
                            "road_class": hw_mode,
                            "geom_lcc": sub_line,
                            "mid_x": float(mid.x),
                            "mid_y": float(mid.y),
                        }
                    )
                    seg_idx += 1
                    unique_corrs.add(str(cid))
                start_m = end_m
            cum_m += L

    if not seg_records:
        return [], 0

    seg_df = pd.DataFrame(seg_records)
    mid_lons, mid_lats = LCC_TO_WGS84.transform(
        seg_df["mid_x"].to_numpy(), seg_df["mid_y"].to_numpy()
    )
    seg_df["mid_lon"] = mid_lons
    seg_df["mid_lat"] = mid_lats

    # Reproject segment LineStrings cleanly to EPSG:4326 WKT
    geoms_wgs84 = gpd.GeoSeries(seg_df["geom_lcc"], crs="EPSG:7755").to_crs("EPSG:4326")
    seg_df["wkt"] = [g.wkt for g in geoms_wgs84]

    # Spatial state + district for each corridor segment midpoint
    states_gdf, districts_gdf = _load_admin_geoms(engine)
    pts_gdf = gpd.GeoDataFrame(
        seg_df[["corridor_id"]],
        geometry=gpd.points_from_xy(seg_df["mid_lon"], seg_df["mid_lat"]),
        crs="EPSG:4326",
    )
    st_j = gpd.sjoin(
        pts_gdf, states_gdf[["state_id", "state", "geometry"]], how="left", predicate="within"
    )
    st_j = st_j[~st_j.index.duplicated(keep="first")]
    dt_j = gpd.sjoin(
        pts_gdf,
        districts_gdf[["district_id", "district", "geometry"]],
        how="left",
        predicate="within",
    )
    dt_j = dt_j[~dt_j.index.duplicated(keep="first")]

    seg_df["state_id"] = st_j["state_id"].to_numpy()
    seg_df["state"] = st_j["state"].to_numpy()
    seg_df["district_id"] = dt_j["district_id"].to_numpy()
    seg_df["district"] = dt_j["district"].to_numpy()

    # Load daily FULL_TRAFFIC toll plaza PCU & IDW interpolate across nearby toll plazas along corridor
    with engine.connect() as conn:
        toll_rows = conn.execute(
            text(
                """
                SELECT
                    tp.plaza_id,
                    ST_Y(tp.geom::geometry) AS lat,
                    ST_X(tp.geom::geometry) AS lon,
                    ROUND((tm.pcu / 30.0)::numeric, 2)::double precision AS daily_pcu
                FROM core.toll_plazas tp
                JOIN LATERAL (
                    SELECT pcu
                    FROM core.toll_traffic_monthly tm
                    WHERE tm.plaza_id = tp.plaza_id
                      AND tm.data_scope = 'FULL_TRAFFIC'
                      AND tm.pcu > 0
                    ORDER BY tm.month DESC
                    LIMIT 1
                ) tm ON true;
                """
            )
        ).fetchall()

    max_toll_m = float(ds_cfg.toll_interpolation_max_km) * 1000.0
    fallback_pcu = ds_cfg.fallback_corridor_daily_pcu_by_class

    if toll_rows:
        t_lons = np.array([float(r[2]) for r in toll_rows], dtype=np.float64)
        t_lats = np.array([float(r[1]) for r in toll_rows], dtype=np.float64)
        t_pcu = np.array([float(r[3]) for r in toll_rows], dtype=np.float64)
        tx, ty = WGS84_TO_LCC.transform(t_lons, t_lats)
        t_tree = cKDTree(np.column_stack([tx, ty]))

        s_xy = np.column_stack([seg_df["mid_x"].to_numpy(), seg_df["mid_y"].to_numpy()])
        dists_k, idxs_k = t_tree.query(
            s_xy, k=min(3, len(toll_rows)), distance_upper_bound=max_toll_m
        )
        if dists_k.ndim == 1:
            dists_k = dists_k[:, None]
            idxs_k = idxs_k[:, None]

        interp_pcu = np.zeros(len(seg_df), dtype=np.float64)
        for i in range(len(seg_df)):
            d_row = dists_k[i]
            j_row = idxs_k[i]
            valid = np.isfinite(d_row) & (j_row < len(t_pcu))
            if np.any(valid):
                w = 1.0 / np.maximum(500.0, d_row[valid])
                interp_pcu[i] = float(np.sum(w * t_pcu[j_row[valid]]) / np.sum(w))
            else:
                rc = str(seg_df["road_class"].iloc[i])
                interp_pcu[i] = float(fallback_pcu.get(rc, 2500.0))
    else:
        interp_pcu = np.array(
            [float(fallback_pcu.get(str(rc), 2500.0)) for rc in seg_df["road_class"]],
            dtype=np.float64,
        )
    seg_df["pcu"] = np.round(interp_pcu, 2)

    # Expand across horizon years cleanly
    need_f = float(ds_cfg.public_charging_need_factor)
    kwh_per_ev = float(ds_cfg.avg_kwh_per_corridor_charge)
    ann_g = float(ds_cfg.total_vehicle_annual_growth)
    cap_sh = float(ds_cfg.max_ev_traffic_share_cap)

    out_rows: list[dict[str, Any]] = []
    for yr in ds_cfg.horizon_years:
        yrs_ahead = max(0, int(yr) - 2026)
        tot_growth = (1.0 + ann_g) ** yrs_ahead
        for r in seg_df.itertuples(index=False):
            sid = str(r.state_id) if pd.notna(r.state_id) else None
            base_sh = ev_share_2026.get(sid or "", 0.086)
            m_base = mults_by_state.get((int(yr), "base", sid or ""), 1.0)
            m_low = mults_by_state.get((int(yr), "conservative", sid or ""), m_base)
            m_high = mults_by_state.get((int(yr), "optimistic", sid or ""), m_base)

            sh_base = min(
                cap_sh, max(base_sh if yr <= 2026 else 0.0, base_sh * m_base / tot_growth)
            )
            sh_low = min(sh_base, base_sh * m_low / tot_growth)
            sh_high = min(cap_sh, max(sh_base, base_sh * m_high / tot_growth))

            ev_trips = float(r.pcu) * sh_base
            kwh_base = ev_trips * need_f * kwh_per_ev
            kwh_low = float(r.pcu) * sh_low * need_f * kwh_per_ev
            kwh_high = float(r.pcu) * sh_high * need_f * kwh_per_ev

            out_rows.append(
                {
                    "corridor_id": str(r.corridor_id),
                    "seg_id": str(r.seg_id),
                    "chainage_km": float(r.chainage_km),
                    "wkt": str(r.wkt),
                    "state_id": sid,
                    "state": str(r.state) if pd.notna(r.state) else None,
                    "district_id": str(r.district_id) if pd.notna(r.district_id) else None,
                    "district": str(r.district) if pd.notna(r.district) else None,
                    "road_class": str(r.road_class),
                    "pcu": float(r.pcu),
                    "ev_trips": round(ev_trips, 3),
                    "kwh_day": round(kwh_base, 3),
                    "uncertainty_low": round(kwh_low, 3),
                    "uncertainty_high": round(kwh_high, 3),
                    "horizon_year": int(yr),
                }
            )

    return out_rows, len(unique_corrs)


def build_demand_surface(
    *,
    engine: Engine | None = None,
    policy: PolicyRecsysConfig | None = None,
    weights: DemandDisaggregationWeights | None = None,
    notes_path: Path | None = None,
    batch_size: int = 25000,
) -> DemandSurfaceBuildSummary:
    """Populate `core.demand_hex` & `core.demand_corridor_seg` idempotently across horizon years."""
    t0 = time.perf_counter()
    eng = engine or get_engine()
    pol = policy or load_recsys_policy()
    w_cfg = weights or load_demand_weights()
    cfg = load_config()
    out_notes = notes_path or (REPO_ROOT / "docs" / "recsys_demand_v2_notes.md")

    hex_res = int(pol.spacing_rules.hex_resolution)
    pop_tif = REPO_ROOT / "EV-Population" / "data" / "ind_pd_2020_1km.tif"
    ntl_tif = REPO_ROOT / "EV-NightLights" / "data" / "india_viirs_ntl_500m.tif"
    hw_path = REPO_ROOT / "EV-Roads" / "india_highways.gpkg"
    pois_path = REPO_ROOT / "EV-Roads" / "india_pois.gpkg"
    corr_path = REPO_ROOT / "EV-Roads" / "india_corridors.gpkg"

    raw_hex = _compute_hex_covariates(
        eng,
        hex_res=hex_res,
        highways_path=hw_path,
        pois_path=pois_path,
        pop_tif=pop_tif,
        ntl_tif=ntl_tif,
    )
    hex_weighted = compute_dasymetric_hex_weights(raw_hex, w_cfg)

    # Mapped district EV stock from VAHAN (core.v_ev_by_district where is_unmapped = false)
    with eng.connect() as conn:
        dist_ev_rows = conn.execute(
            text(
                """
                SELECT district_id, category, SUM(ev_count)::double precision AS cnt
                FROM core.v_ev_by_district
                WHERE is_unmapped = false AND district_id IS NOT NULL
                GROUP BY district_id, category;
                """
            )
        ).fetchall()

    dist_cat_map: dict[str, dict[str, float]] = {}
    for did, cat, cnt in dist_ev_rows:
        d_s = str(did)
        dist_cat_map.setdefault(d_s, {"2W": 0.0, "3W": 0.0, "4W": 0.0, "BUS": 0.0, "OTHER": 0.0})
        dist_cat_map[d_s][str(cat)] = float(cnt)

    e_per_veh = _energy_per_vehicle_kwh_day(cfg, pol)
    mults_by_state, ev_share_2026 = _compute_state_multipliers_by_year(
        cfg, eng, pol.demand_surface.horizon_years
    )

    hex_records: list[dict[str, Any]] = []
    max_cons_err = 0.0
    mapped_dist_ids = set(dist_cat_map.keys())

    for yr in pol.demand_surface.horizon_years:
        # Vectorize per-row district EV totals & energy cleanly
        dids = hex_weighted["district_id"].astype(str).tolist()
        sids = hex_weighted["state_id"].astype(str).tolist()
        shares = hex_weighted["weight_share"].to_numpy(dtype=np.float64)

        b2w = np.array([dist_cat_map.get(d, {}).get("2W", 0.0) for d in dids], dtype=np.float64)
        b3w = np.array([dist_cat_map.get(d, {}).get("3W", 0.0) for d in dids], dtype=np.float64)
        b4w = np.array([dist_cat_map.get(d, {}).get("4W", 0.0) for d in dids], dtype=np.float64)
        bbus = np.array([dist_cat_map.get(d, {}).get("BUS", 0.0) for d in dids], dtype=np.float64)
        both = np.array([dist_cat_map.get(d, {}).get("OTHER", 0.0) for d in dids], dtype=np.float64)

        mb = np.array([mults_by_state.get((int(yr), "base", s), 1.0) for s in sids])
        ml = np.array([mults_by_state.get((int(yr), "conservative", s), 1.0) for s in sids])
        mh = np.array([mults_by_state.get((int(yr), "optimistic", s), 1.0) for s in sids])

        h2w = b2w * mb * shares
        h3w = b3w * mb * shares
        h4w = b4w * mb * shares
        hbus_only = bbus * mb * shares
        hoth = (
            both * mb * shares
            if pol.demand_surface.include_other_in_bus_truck
            else np.zeros_like(h2w)
        )
        hbustruck = hbus_only + hoth

        kwh_base = (
            h2w * e_per_veh["2W"]
            + h3w * e_per_veh["3W"]
            + h4w * e_per_veh["4W"]
            + hbus_only * e_per_veh["BUS"]
            + hoth * e_per_veh["OTHER"]
        )
        ratio_low = np.where(mb > 0.0, ml / mb, 1.0)
        ratio_high = np.where(mb > 0.0, mh / mb, 1.0)
        kwh_low = kwh_base * ratio_low
        kwh_high = kwh_base * ratio_high

        # Conservation error check against mapped district totals
        chk = pd.DataFrame(
            {
                "did": dids,
                "allocated": h2w + h3w + h4w + hbustruck,
                "expected": (
                    b2w
                    + b3w
                    + b4w
                    + bbus
                    + (both if pol.demand_surface.include_other_in_bus_truck else 0.0)
                )
                * mb,
            }
        )
        grp_chk = chk.groupby("did", sort=False).agg(
            alloc_sum=("allocated", "sum"),
            exp_val=("expected", "first"),
        )
        pos_mask = grp_chk["exp_val"] > 0.0
        if pos_mask.any():
            rel_err = (
                np.abs(grp_chk.loc[pos_mask, "alloc_sum"] - grp_chk.loc[pos_mask, "exp_val"])
                / grp_chk.loc[pos_mask, "exp_val"]
                * 100.0
            )
            max_cons_err = max(max_cons_err, float(rel_err.max()))

        for idx_r, r in enumerate(hex_weighted.itertuples(index=False)):
            hex_records.append(
                {
                    "h3_r8": str(r.h3_r8),
                    "state_id": str(r.state_id),
                    "state": str(r.state),
                    "district_id": str(r.district_id),
                    "district": str(r.district),
                    "horizon_year": int(yr),
                    "lat": float(r.lat),
                    "lon": float(r.lon),
                    "ev_demand_2w": float(h2w[idx_r]),
                    "ev_demand_3w": float(h3w[idx_r]),
                    "ev_demand_4w": float(h4w[idx_r]),
                    "ev_demand_bus_truck": float(hbustruck[idx_r]),
                    "demand_kwh_day": float(kwh_base[idx_r]),
                    "uncertainty_low": float(kwh_low[idx_r]),
                    "uncertainty_high": float(kwh_high[idx_r]),
                    "weight_share": float(r.weight_share),
                }
            )

    corridor_records, uniq_corrs = _build_corridor_segments(
        corr_path,
        eng,
        pol,
        mults_by_state=mults_by_state,
        ev_share_2026=ev_share_2026,
    )

    with eng.begin() as conn:
        conn.execute(text("TRUNCATE TABLE core.demand_hex;"))
        hex_sql = text(
            """
            INSERT INTO core.demand_hex (
                h3_r8, state_id, state, district_id, district, horizon_year, geom,
                ev_demand_2w, ev_demand_3w, ev_demand_4w, ev_demand_bus_truck,
                demand_kwh_day, uncertainty_low, uncertainty_high, weight_share
            )
            VALUES (
                :h3_r8, :state_id, :state, :district_id, :district, :horizon_year,
                ST_SetSRID(ST_MakePoint(:lon, :lat), 4326),
                :ev_demand_2w, :ev_demand_3w, :ev_demand_4w, :ev_demand_bus_truck,
                :demand_kwh_day, :uncertainty_low, :uncertainty_high, :weight_share
            );
            """
        )
        for i in range(0, len(hex_records), batch_size):
            conn.execute(hex_sql, hex_records[i : i + batch_size])

        conn.execute(text("TRUNCATE TABLE core.demand_corridor_seg;"))
        corr_sql = text(
            """
            INSERT INTO core.demand_corridor_seg (
                corridor_id, seg_id, chainage_km, geom, state_id, state,
                district_id, district, road_class, pcu, ev_trips,
                kwh_day, uncertainty_low, uncertainty_high, horizon_year
            )
            VALUES (
                :corridor_id, :seg_id, :chainage_km, ST_GeomFromText(:wkt, 4326),
                :state_id, :state, :district_id, :district, :road_class, :pcu, :ev_trips,
                :kwh_day, :uncertainty_low, :uncertainty_high, :horizon_year
            );
            """
        )
        for i in range(0, len(corridor_records), batch_size):
            conn.execute(corr_sql, corridor_records[i : i + batch_size])

        conn.execute(text("ANALYZE core.demand_hex;"))
        conn.execute(text("ANALYZE core.demand_corridor_seg;"))

    elapsed = round(time.perf_counter() - t0, 2)
    summary = DemandSurfaceBuildSummary(
        horizon_years=list(pol.demand_surface.horizon_years),
        demand_hex_rows=len(hex_records),
        unique_hexes=int(hex_weighted["h3_r8"].nunique()),
        mapped_districts=len(mapped_dist_ids),
        corridor_seg_rows=len(corridor_records),
        unique_corridors=uniq_corrs,
        max_conservation_rel_error_pct=round(max_cons_err, 6),
        runtime_seconds=elapsed,
        notes_path=str(out_notes),
    )
    _write_demand_notes(summary, out_notes)
    return summary


def get_demand(
    state: str,
    district: str | None = None,
    horizon_year: int = 2030,
    scenario: str = "base",
    *,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Query urban hex & highway corridor demand surface for a state/district, horizon_year, and scenario."""
    eng = engine or get_engine()
    scen = _scenario_key(scenario)
    st_clean = str(state).strip()
    dt_clean = str(district).strip() if district else None

    hex_where = "horizon_year = :yr AND (lower(state) = lower(:st) OR state_id = :st)"
    corr_where = "horizon_year = :yr AND (lower(state) = lower(:st) OR state_id = :st)"
    params: dict[str, Any] = {"yr": int(horizon_year), "st": st_clean}
    if dt_clean:
        hex_where += " AND (lower(district) = lower(:dt) OR district_id = :dt)"
        corr_where += " AND (lower(district) = lower(:dt) OR district_id = :dt)"
        params["dt"] = dt_clean

    with eng.connect() as conn:
        h_rows = (
            conn.execute(
                text(
                    f"""
                    SELECT h3_r8, state_id, state, district_id, district, horizon_year,
                           ST_Y(geom) AS lat, ST_X(geom) AS lon,
                           ev_demand_2w, ev_demand_3w, ev_demand_4w, ev_demand_bus_truck,
                           demand_kwh_day, uncertainty_low, uncertainty_high, weight_share
                    FROM core.demand_hex
                    WHERE {hex_where}
                    ORDER BY demand_kwh_day DESC, h3_r8;
                    """
                ),
                params,
            )
            .mappings()
            .fetchall()
        )
        c_rows = (
            conn.execute(
                text(
                    f"""
                    SELECT corridor_id, seg_id, chainage_km, state_id, state,
                           district_id, district, road_class, pcu, ev_trips,
                           kwh_day, uncertainty_low, uncertainty_high, horizon_year
                    FROM core.demand_corridor_seg
                    WHERE {corr_where}
                    ORDER BY corridor_id, chainage_km;
                    """
                ),
                params,
            )
            .mappings()
            .fetchall()
        )

    hex_df = pd.DataFrame([dict(r) for r in h_rows])
    corr_df = pd.DataFrame([dict(r) for r in c_rows])

    if not hex_df.empty:
        base_k = hex_df["demand_kwh_day"].astype(float)
        if scen == "conservative":
            sel_k = hex_df["uncertainty_low"].astype(float)
        elif scen == "optimistic":
            sel_k = hex_df["uncertainty_high"].astype(float)
        else:
            sel_k = base_k
        scale = np.where(base_k > 0.0, sel_k / base_k, 1.0)
        hex_df["selected_kwh_day"] = sel_k
        for seg_col in ("ev_demand_2w", "ev_demand_3w", "ev_demand_4w", "ev_demand_bus_truck"):
            hex_df[seg_col] = hex_df[seg_col].astype(float) * scale
    else:
        hex_df["selected_kwh_day"] = pd.Series(dtype=float)

    if not corr_df.empty:
        if scen == "conservative":
            corr_df["selected_kwh_day"] = corr_df["uncertainty_low"].astype(float)
        elif scen == "optimistic":
            corr_df["selected_kwh_day"] = corr_df["uncertainty_high"].astype(float)
        else:
            corr_df["selected_kwh_day"] = corr_df["kwh_day"].astype(float)
    else:
        corr_df["selected_kwh_day"] = pd.Series(dtype=float)

    urban_kwh = float(hex_df["selected_kwh_day"].sum()) if not hex_df.empty else 0.0
    corr_kwh = float(corr_df["selected_kwh_day"].sum()) if not corr_df.empty else 0.0
    total_evs = (
        float(
            hex_df[["ev_demand_2w", "ev_demand_3w", "ev_demand_4w", "ev_demand_bus_truck"]]
            .sum()
            .sum()
        )
        if not hex_df.empty
        else 0.0
    )

    return {
        "state": st_clean,
        "district": dt_clean,
        "horizon_year": int(horizon_year),
        "scenario": scen,
        "total_evs": round(total_evs, 2),
        "urban_kwh_day": round(urban_kwh, 2),
        "corridor_kwh_day": round(corr_kwh, 2),
        "total_kwh_day": round(urban_kwh + corr_kwh, 2),
        "hex_df": hex_df,
        "corridor_df": corr_df,
    }


def export_district_demand_geojson(
    state: str,
    district: str,
    horizon_year: int = 2030,
    scenario: str = "base",
    *,
    out_path: Path,
    engine: Engine | None = None,
) -> Path:
    """Export one district's H3 res-8 demand polygons & 5 km corridor segments as GeoJSON for visual verification."""
    eng = engine or get_engine()
    res = get_demand(state, district, horizon_year, scenario, engine=eng)
    hex_df: pd.DataFrame = res["hex_df"]

    features: list[dict[str, Any]] = []
    for r in hex_df.itertuples(index=False):
        boundary = h3.cell_to_boundary(str(r.h3_r8))
        ring = [[float(lo), float(la)] for la, lo in boundary]
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [ring]},
                "properties": {
                    "layer": "demand_hex",
                    "h3_r8": str(r.h3_r8),
                    "state": str(r.state),
                    "district": str(r.district),
                    "horizon_year": int(r.horizon_year),
                    "demand_kwh_day": round(float(r.selected_kwh_day), 2),
                    "ev_demand_2w": round(float(r.ev_demand_2w), 2),
                    "ev_demand_3w": round(float(r.ev_demand_3w), 2),
                    "ev_demand_4w": round(float(r.ev_demand_4w), 2),
                    "ev_demand_bus_truck": round(float(r.ev_demand_bus_truck), 2),
                    "weight_share": round(float(r.weight_share), 6),
                },
            }
        )

    with eng.connect() as conn:
        c_geoms = (
            conn.execute(
                text(
                    """
                    SELECT corridor_id, seg_id, chainage_km, pcu, kwh_day, ST_AsGeoJSON(geom) AS gj
                    FROM core.demand_corridor_seg
                    WHERE horizon_year = :yr
                      AND (lower(state) = lower(:st) OR state_id = :st)
                      AND (lower(district) = lower(:dt) OR district_id = :dt)
                    ORDER BY corridor_id, chainage_km;
                    """
                ),
                {"yr": int(horizon_year), "st": state, "dt": district},
            )
            .mappings()
            .fetchall()
        )
    for row in c_geoms:
        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(str(row["gj"])),
                "properties": {
                    "layer": "demand_corridor_seg",
                    "corridor_id": str(row["corridor_id"]),
                    "seg_id": str(row["seg_id"]),
                    "chainage_km": float(row["chainage_km"]),
                    "pcu": float(row["pcu"]),
                    "kwh_day": float(row["kwh_day"]),
                },
            }
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps({"type": "FeatureCollection", "features": features}, indent=2),
        encoding="utf-8",
    )
    return out_path


def _write_demand_notes(summary: DemandSurfaceBuildSummary, notes_path: Path) -> None:
    notes_path.parent.mkdir(parents=True, exist_ok=True)
    text_md = "\n".join(
        [
            "# Phase 2 Demand Surface (`core.demand_hex` & `core.demand_corridor_seg`) — Build & Limitations",
            "",
            f"- **Runtime:** `{summary.runtime_seconds:.2f} s`",
            f"- **Horizon years materialized:** `{summary.horizon_years}`",
            f"- **`core.demand_hex` rows:** `{summary.demand_hex_rows:,}` (`{summary.unique_hexes:,}` unique H3 res-8 hexes across `{summary.mapped_districts}` mapped VAHAN districts + all districts)",
            f"- **`core.demand_corridor_seg` rows:** `{summary.corridor_seg_rows:,}` (`{summary.unique_corridors:,}` named highway/road corridors, 5 km bins)",
            f"- **Max District EV Conservation Error:** `{summary.max_conservation_rel_error_pct:.6f}%` (`< 0.1%` SLA)",
            "",
            "## Limitations & Open Assumptions",
            "1. **Unmapped RTOs (`126 / 1,372` RTOs, `306,853` EVs):** `core.v_ev_by_district` preserves unmapped/statewide EVs cleanly under `is_unmapped = true`; mapped districts (`667`) conserve exact VAHAN mapped totals rather than inventing synthetic district allocations for those `306,853` EVs.",
            "2. **Uniform Intra-State Growth Multipliers:** Future horizon years (`2027`, `2030`) apply state-level `forecast_engine` multipliers equally across districts within each state.",
            "3. **Unverified Proxy Weights & Energy Priors (`docs/ASSUMPTIONS.md`):** Dasymetric weights (`0.40 pop + 0.25 NTL + 0.20 road + 0.15 POI`), `daily_km`, `kwh_per_km`, `public_share` (`config/params.yaml`), `OTHER` -> `ev_demand_bus_truck` energy parameters, and corridor `public_charging_need_factor = 0.45` / `18.0 kWh/charge` remain marked `UNVERIFIED`.",
            "4. **Toll Interpolation Sparsity:** Corridor segments beyond `80 km` from any `FULL_TRAFFIC` toll plaza fall back to unverified road-class daily PCU averages (`motorway=12,000`, `trunk=7,500`, `primary=4,000`, `secondary=1,800`).",
            "",
        ]
    )
    notes_path.write_text(text_md, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build core.demand_hex and core.demand_corridor_seg"
    )
    parser.add_argument(
        "--export-maps",
        action="store_true",
        help="Also export Metro (Bangalore) and Rural (Barmer) 2030 GeoJSON visual checks.",
    )
    args = parser.parse_args(argv)
    res = build_demand_surface()
    if args.export_maps:
        export_district_demand_geojson(
            "Karnataka",
            "Bangalore",
            2030,
            out_path=REPO_ROOT / "data" / "quality" / "demand_map_metro_bangalore_2030.geojson",
        )
        export_district_demand_geojson(
            "Rajasthan",
            "Barmer",
            2030,
            out_path=REPO_ROOT / "data" / "quality" / "demand_map_rural_barmer_2030.geojson",
        )
    print(json.dumps(res.__dict__, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
