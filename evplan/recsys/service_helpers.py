"""Shared service helpers for Phase 7: cached station supply, DPR export, offline geocoding, and GeoJSON layers."""

from __future__ import annotations

import csv
import io
import json
import threading
from typing import Any

import numpy as np
import pandas as pd
from pyproj import Transformer
from scipy.spatial import cKDTree
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from evplan.recsys.schemas import RecommendedSite

WGS84_TO_LCC = Transformer.from_crs("EPSG:4326", "EPSG:7755", always_xy=True)

_SUPPLY_LOCK = threading.RLock()
# state_id -> (ex_df, xy_lcc_m, fingerprint)
_STATE_SUPPLY_CACHE: dict[str, tuple[pd.DataFrame, np.ndarray, str]] = {}


def invalidate_supply_cache(state_id: str | None = None) -> None:
    """Invalidate cached station supply (for one state or all states) after nodal placement updates."""
    with _SUPPLY_LOCK:
        if state_id is None:
            _STATE_SUPPLY_CACHE.clear()
        else:
            _STATE_SUPPLY_CACHE.pop(str(state_id), None)


def get_cached_state_supply(
    state_id: str,
    engine: Engine | None = None,
) -> tuple[pd.DataFrame, np.ndarray, str]:
    """Return `(stations_supply_df, xy_lcc_m, fingerprint)` from `core.stations`, cached per state."""
    sid = str(state_id)
    with _SUPPLY_LOCK:
        cached = _STATE_SUPPLY_CACHE.get(sid)
        if cached is not None:
            df_c, xy_c, fp_c = cached
            return df_c.copy(), xy_c.copy(), fp_c

    eng = engine or get_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT s.station_id, s.district_id,
                       ST_Y(s.geom::geometry) AS lat,
                       ST_X(s.geom::geometry) AS lon,
                       COALESCE(MAX(s.last_seen)::text, '') AS last_seen_txt,
                       COALESCE(SUM(CASE WHEN COALESCE(u.connector_rating_kw, u.charger_rating_kw, 0) < 30
                                         THEN COALESCE(u.connector_count, 1) * 18.0 ELSE 0 END), 0.0) AS s_lev,
                       COALESCE(SUM(CASE WHEN COALESCE(u.connector_rating_kw, u.charger_rating_kw, 0) >= 30
                                              AND COALESCE(u.connector_rating_kw, u.charger_rating_kw, 0) < 120
                                         THEN COALESCE(u.connector_count, 1) * 110.0 ELSE 0 END), 0.0) AS s_lmv,
                       COALESCE(SUM(CASE WHEN COALESCE(u.connector_rating_kw, u.charger_rating_kw, 0) >= 120
                                         THEN COALESCE(u.connector_count, 1) * 280.0 ELSE 0 END), 0.0) AS s_hd
                FROM core.stations s
                LEFT JOIN core.charger_units u ON u.station_id = s.station_id
                WHERE s.state_id = :sid
                  AND s.status IN ('active', 'completed_new')
                  AND s.geom IS NOT NULL
                GROUP BY s.station_id, s.district_id, s.geom
                ORDER BY s.station_id;
                """
            ),
            {"sid": sid},
        ).mappings().fetchall()

    df = pd.DataFrame([dict(r) for r in rows])
    if df.empty:
        df = pd.DataFrame(
            columns=["station_id", "district_id", "lat", "lon", "last_seen_txt", "s_lev", "s_lmv", "s_hd"]
        )
        xy = np.zeros((0, 2), dtype=float)
        fp = "0:"
    else:
        sx, sy = WGS84_TO_LCC.transform(df["lon"].to_numpy(dtype=float), df["lat"].to_numpy(dtype=float))
        xy = np.column_stack([sx, sy])
        max_ls = str(df["last_seen_txt"].max())
        fp = f"{len(df)}:{max_ls}"

    with _SUPPLY_LOCK:
        _STATE_SUPPLY_CACHE[sid] = (df.copy(), xy.copy(), fp)
    return df, xy, fp


def resolve_state_key(state_key: str, *, engine: Engine | None = None) -> tuple[str, str, str]:
    """Resolve `MH` / `IN-MH` / `Maharashtra` / ADM1 `state_id` -> `(state_id, name, code)`."""
    eng = engine or get_engine()
    raw = str(state_key or "").strip()
    iso_cand = f"IN-{raw.upper()}" if len(raw) == 2 else raw
    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT state_id, name, COALESCE(code, '') AS code
                FROM core.states
                WHERE state_id = :raw
                   OR lower(name) = lower(:raw)
                   OR lower(code) = lower(:raw)
                   OR lower(code) = lower(:iso_cand)
                LIMIT 1;
                """
            ),
            {"raw": raw, "iso_cand": iso_cand},
        ).fetchone()
    if row is None:
        raise ValueError(f"State '{state_key}' not found in core.states")
    return str(row[0]), str(row[1]), str(row[2])


def get_recommendation_run_sites(
    run_id: str, *, engine: Engine | None = None
) -> tuple[dict[str, Any], list[RecommendedSite]]:
    """Load run metadata and ordered `RecommendedSite` list for `run_id` from PostgreSQL."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        run_row = conn.execute(
            text(
                """
                SELECT run_id, state_id, state, horizon_year, scenario, budget_inr, seed,
                       total_spend_inr, stage_a_sites, stage_b_sites,
                       uncovered_urban_gaps, uncovered_highway_km, uncovered_hdv_km,
                       pilot_district_id, pilot_greedy_o1, pilot_milp_o1, pilot_optimality_gap_pct,
                       runtime_seconds, created_at
                FROM core.recommendation_runs
                WHERE run_id = :rid;
                """
            ),
            {"rid": run_id},
        ).mappings().fetchone()
        if run_row is None:
            raise KeyError(f"Recommendation run '{run_id}' not found")

        site_rows = conn.execute(
            text(
                """
                SELECT site_id, lat, lon, poi_name, poi_type, rank, score,
                       score_components, reason_codes, charger_mix, kw_total, grid_tier,
                       grid_upgrade_cost_inr, total_cost_inr, demand_served, policy_gap_closed,
                       nearest_existing_m, confidence, needs_manual_check, state, district,
                       horizon_year, stage
                FROM core.recommendations
                WHERE run_id = :rid
                ORDER BY rank ASC, site_id ASC;
                """
            ),
            {"rid": run_id},
        ).mappings().fetchall()

    sites: list[RecommendedSite] = []
    for r in site_rows:
        comps = r["score_components"] or {}
        if isinstance(comps, str):
            comps = json.loads(comps)
        rc = r["reason_codes"] or []
        if isinstance(rc, str):
            rc = json.loads(rc)
        mix = r["charger_mix"] or {}
        if isinstance(mix, str):
            mix = json.loads(mix)
        sites.append(
            RecommendedSite(
                site_id=str(r["site_id"]),
                lat=float(r["lat"]),
                lon=float(r["lon"]),
                poi_name=str(r["poi_name"]),
                poi_type=str(r["poi_type"]),
                rank=int(r["rank"]),
                score=float(r["score"]),
                score_components={str(k): float(v) for k, v in comps.items()},
                reason_codes=[str(x) for x in rc],
                charger_mix={str(k): int(v) for k, v in mix.items()},
                kw_total=float(r["kw_total"]),
                grid_tier=str(r["grid_tier"]),
                grid_upgrade_cost_inr=float(r["grid_upgrade_cost_inr"]),
                total_cost_inr=float(r["total_cost_inr"]),
                demand_served=float(r["demand_served"]),
                policy_gap_closed=float(r["policy_gap_closed"]),
                nearest_existing_m=float(r["nearest_existing_m"]),
                confidence=str(r["confidence"]),  # type: ignore[arg-type]
                needs_manual_check=bool(r["needs_manual_check"]),
                state=str(r["state"]),
                district=str(r["district"]),
                horizon_year=int(r["horizon_year"]),
            )
        )
    return dict(run_row), sites


def offline_reverse_geocode_batch(
    sites: list[RecommendedSite],
    *,
    engine: Engine | None = None,
) -> dict[str, str]:
    """Build deterministic offline address labels from POI metadata + nearest `core.stations` / admin boundaries."""
    if not sites:
        return {}
    eng = engine or get_engine()
    states = sorted({s.state for s in sites})

    with eng.connect() as conn:
        st_rows = conn.execute(
            text(
                """
                SELECT ST_Y(s.geom::geometry) AS lat,
                       ST_X(s.geom::geometry) AS lon,
                       COALESCE(NULLIF(TRIM(s.address_text), ''), NULLIF(TRIM(s.city_village), '')) AS addr,
                       NULLIF(TRIM(s.city_village), '') AS city
                FROM core.stations s
                JOIN core.states st ON st.state_id = s.state_id
                WHERE st.name = ANY(:states)
                  AND s.geom IS NOT NULL
                  AND (NULLIF(TRIM(s.address_text), '') IS NOT NULL OR NULLIF(TRIM(s.city_village), '') IS NOT NULL);
                """
            ),
            {"states": states},
        ).mappings().fetchall()

    tree: cKDTree | None = None
    ref_addrs: list[str] = []
    if st_rows:
        lons = np.array([float(r["lon"]) for r in st_rows], dtype=float)
        lats = np.array([float(r["lat"]) for r in st_rows], dtype=float)
        rx, ry = WGS84_TO_LCC.transform(lons, lats)
        tree = cKDTree(np.column_stack([rx, ry]))
        ref_addrs = [str(r["city"] or r["addr"] or "") for r in st_rows]

    out: dict[str, str] = {}
    sx, sy = WGS84_TO_LCC.transform(
        np.array([s.lon for s in sites], dtype=float),
        np.array([s.lat for s in sites], dtype=float),
    )
    for idx, s in enumerate(sites):
        poi_clean = s.poi_name if s.poi_name.lower() != s.poi_type.lower() else s.poi_type.replace("_", " ").title()
        locality = ""
        if tree is not None:
            dist_m, nb_idx = tree.query([float(sx[idx]), float(sy[idx])], k=1)
            if float(dist_m) <= 8000.0 and ref_addrs[int(nb_idx)]:
                locality = ref_addrs[int(nb_idx)]
        parts = [f"{poi_clean} ({s.poi_type})"]
        if locality and locality.lower() not in poi_clean.lower():
            parts.append(f"near {locality}")
        parts.append(f"{s.district} District")
        parts.append(f"{s.state}, India")
        out[s.site_id] = ", ".join(parts)
    return out


def build_dpr_export_rows(
    run_meta: dict[str, Any],
    sites: list[RecommendedSite],
    *,
    engine: Engine | None = None,
) -> list[dict[str, Any]]:
    """Build DPR-ready per-site specification dicts strictly from DB recommendations + offline geocode."""
    addr_map = offline_reverse_geocode_batch(sites, engine=engine)
    rows: list[dict[str, Any]] = []
    for s in sites:
        reasons_txt = "; ".join(s.reason_codes[:3]) if s.reason_codes else "Multi-criteria priority score"
        gap_clause = (
            f"Closes policy coverage gap ({s.policy_gap_closed:.0%})"
            if s.policy_gap_closed > 0.0
            else "Addresses high unmet E2SFCA catchment demand"
        )
        just_line = (
            f"{gap_clause} in {s.district} District ({s.state}) for FY {s.horizon_year}: {reasons_txt}."
        )
        rows.append(
            {
                "run_id": str(run_meta["run_id"]),
                "rank": int(s.rank),
                "site_id": s.site_id,
                "poi_name": s.poi_name,
                "poi_type": s.poi_type,
                "lat": float(s.lat),
                "lon": float(s.lon),
                "address_text": addr_map.get(s.site_id, f"{s.district}, {s.state}, India"),
                "state": s.state,
                "district": s.district,
                "horizon_year": int(s.horizon_year),
                "charger_mix": s.charger_mix,
                "kw_total": float(s.kw_total),
                "grid_connection_tier": s.grid_tier,
                "grid_upgrade_cost_inr": float(s.grid_upgrade_cost_inr),
                "estimated_capex_inr": float(s.total_cost_inr),
                "expected_demand_served_kwh_day": float(s.demand_served),
                "score": float(s.score),
                "policy_gap_closed": float(s.policy_gap_closed),
                "nearest_existing_m": float(s.nearest_existing_m),
                "confidence": s.confidence,
                "needs_manual_check": bool(s.needs_manual_check),
                "policy_justification": just_line,
            }
        )
    return rows


def dpr_rows_to_csv(rows: list[dict[str, Any]]) -> str:
    """Serialize DPR/recommendation rows cleanly into RFC-4180 CSV."""
    if not rows:
        return "run_id,rank,site_id,lat,lon,address_text,charger_mix,kw_total,grid_connection_tier,estimated_capex_inr,expected_demand_served_kwh_day,policy_justification\n"
    buf = io.StringIO()
    fieldnames = list(rows[0].keys())
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for r in rows:
        flat = dict(r)
        flat["charger_mix"] = json.dumps(r["charger_mix"])
        writer.writerow(flat)
    return buf.getvalue()


def dpr_rows_to_geojson(rows: list[dict[str, Any]], sites: list[RecommendedSite]) -> dict[str, Any]:
    """Serialize DPR + popup fields into a standard GeoJSON FeatureCollection."""
    comp_by_id = {s.site_id: s.score_components for s in sites}
    rc_by_id = {s.site_id: s.reason_codes for s in sites}
    features: list[dict[str, Any]] = []
    for r in rows:
        sid = str(r["site_id"])
        features.append(
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [float(r["lon"]), float(r["lat"])]},
                "properties": {
                    **r,
                    "total_cost_inr": float(r["estimated_capex_inr"]),
                    "grid_tier": str(r["grid_connection_tier"]),
                    "score_components": comp_by_id.get(sid, {}),
                    "reason_codes": rc_by_id.get(sid, []),
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def get_state_gaps_layers(
    state_key: str,
    *,
    horizon_year: int = 2030,
    limit: int = 1200,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Query `core.demand_hex`, `core.gap_hex`, and `core.policy_gaps` as GeoJSON FeatureCollections."""
    eng = engine or get_engine()
    state_id, state_name, state_code = resolve_state_key(state_key, engine=eng)

    with eng.connect() as conn:
        dem_rows = conn.execute(
            text(
                """
                SELECT h3_r8, district, demand_kwh_day,
                       ev_demand_2w, ev_demand_3w, ev_demand_4w, ev_demand_bus_truck,
                       ST_Y(geom) AS lat, ST_X(geom) AS lon
                FROM core.demand_hex
                WHERE state_id = :sid AND horizon_year = :yr
                ORDER BY demand_kwh_day DESC
                LIMIT :lim;
                """
            ),
            {"sid": state_id, "yr": int(horizon_year), "lim": int(limit)},
        ).mappings().fetchall()

        gap_rows = conn.execute(
            text(
                """
                SELECT h3_r8, district, demand, accessibility, gap_score, rank_in_district,
                       ST_Y(geom) AS lat, ST_X(geom) AS lon
                FROM core.gap_hex
                WHERE state_id = :sid AND horizon_year = :yr
                ORDER BY gap_score DESC, demand DESC
                LIMIT :lim;
                """
            ),
            {"sid": state_id, "yr": int(horizon_year), "lim": int(limit)},
        ).mappings().fetchall()

        pg_rows = conn.execute(
            text(
                """
                SELECT gap_id, type, corridor_ref, road_side, length_or_area, severity,
                       ST_AsGeoJSON(geom) AS gj
                FROM core.policy_gaps
                WHERE state_id = :sid
                ORDER BY severity DESC, gap_id
                LIMIT :lim;
                """
            ),
            {"sid": state_id, "lim": int(limit)},
        ).mappings().fetchall()

    demand_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [float(r["lon"]), float(r["lat"])]},
                "properties": {
                    "h3_r8": str(r["h3_r8"]),
                    "district": str(r["district"]),
                    "demand_kwh_day": round(float(r["demand_kwh_day"]), 2),
                    "ev_demand_2w": round(float(r["ev_demand_2w"]), 2),
                    "ev_demand_3w": round(float(r["ev_demand_3w"]), 2),
                    "ev_demand_4w": round(float(r["ev_demand_4w"]), 2),
                    "ev_demand_bus_truck": round(float(r["ev_demand_bus_truck"]), 2),
                },
            }
            for r in dem_rows
        ],
    }

    gap_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [float(r["lon"]), float(r["lat"])]},
                "properties": {
                    "h3_r8": str(r["h3_r8"]),
                    "district": str(r["district"]),
                    "demand": round(float(r["demand"]), 2),
                    "accessibility": round(float(r["accessibility"]), 4),
                    "gap_score": round(float(r["gap_score"]), 4),
                    "rank_in_district": int(r["rank_in_district"]),
                },
            }
            for r in gap_rows
        ],
    }

    policy_fc = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": json.loads(str(r["gj"])),
                "properties": {
                    "gap_id": str(r["gap_id"]),
                    "type": str(r["type"]),
                    "corridor_ref": str(r["corridor_ref"] or ""),
                    "road_side": str(r["road_side"] or ""),
                    "length_or_area": round(float(r["length_or_area"]), 3),
                    "severity": round(float(r["severity"]), 3),
                },
            }
            for r in pg_rows
        ],
    }

    return {
        "state_id": state_id,
        "state": state_name,
        "state_code": state_code,
        "horizon_year": int(horizon_year),
        "counts": {
            "demand_hexes": len(demand_fc["features"]),
            "gap_hexes": len(gap_fc["features"]),
            "policy_gaps": len(policy_fc["features"]),
        },
        "demand_hexes": demand_fc,
        "gap_hexes": gap_fc,
        "policy_gaps": policy_fc,
    }


def get_state_compliance_report(
    state_key: str, *, engine: Engine | None = None
) -> dict[str, Any]:
    """Return compliance scorecard metrics + gap breakdown by type for `{state}`."""
    eng = engine or get_engine()
    state_id, state_name, state_code = resolve_state_key(state_key, engine=eng)
    with eng.connect() as conn:
        sc = conn.execute(
            text(
                """
                SELECT state_id, state, urban_grid_km, highway_spacing_km, hdv_fast_spacing_km,
                       urban_cells_total, urban_cells_covered, urban_grid_pct_covered,
                       highway_km_total, highway_km_non_compliant, hdv_km_non_compliant,
                       urban_gap_count, highway_gap_count, hdv_gap_count
                FROM core.policy_compliance_scorecard
                WHERE state_id = :sid;
                """
            ),
            {"sid": state_id},
        ).mappings().fetchone()
        latest_run = conn.execute(
            text(
                """
                SELECT run_id, horizon_year, scenario, budget_inr, total_spend_inr,
                       stage_a_sites, stage_b_sites, created_at
                FROM core.recommendation_runs
                WHERE state_id = :sid
                ORDER BY created_at DESC
                LIMIT 1;
                """
            ),
            {"sid": state_id},
        ).mappings().fetchone()

    base = dict(sc) if sc is not None else {
        "state_id": state_id,
        "state": state_name,
        "urban_grid_km": 3.0,
        "highway_spacing_km": 25.0,
        "hdv_fast_spacing_km": 100.0,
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
    base["state_code"] = state_code
    base["latest_recommendation_run"] = dict(latest_run) if latest_run else None
    return base
