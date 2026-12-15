"""PostgreSQL-backed loaders replacing file/parquet reads for `/v1/...` analytics endpoints."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
from shapely.geometry import shape
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from evplan.config.models import RunConfig
from evplan.forecast.engine import ForecastBundle


def _map_charger_type(connector_type: str | None, rating_kw: float | None) -> str:
    kw = float(rating_kw) if rating_kw is not None and rating_kw > 0 else 7.4
    if kw <= 5.0:
        return "LEV_AC_3_3"
    if kw <= 15.0:
        return "AC_7_4"
    if kw <= 45.0:
        return "DC_30"
    if kw <= 90.0:
        return "DC_60"
    if kw <= 180.0:
        return "DC_120"
    return "HD_DC_240"


def load_health_counts_from_db(engine: Engine | None = None) -> dict[str, Any]:
    """Read live state, station, and unit counts from core.*."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        n_states = int(conn.execute(text("SELECT COUNT(*) FROM core.states;")).scalar_one())
        n_stations = int(
            conn.execute(
                text(
                    "SELECT COUNT(*) FROM core.stations WHERE status IN ('active', 'completed_new');"
                )
            ).scalar_one()
        )
        n_units = int(conn.execute(text("SELECT COUNT(*) FROM core.charger_units;")).scalar_one())
        last_dt = conn.execute(
            text(
                """
                SELECT COALESCE(
                    (SELECT MAX(run_at) FROM core.data_quality_runs),
                    (SELECT MAX(finished_at) FROM core.pipeline_runs WHERE status = 'completed'),
                    now()
                );
                """
            )
        ).scalar_one()
    return {
        "snapshot_id": "postgres-core-live",
        "snapshot_date": last_dt.date().isoformat() if hasattr(last_dt, "date") else str(last_dt),
        "n_states": n_states,
        "n_existing_stations": n_stations,
        "n_valid_charger_units": n_units,
    }


def load_v1_quality_payload_from_db(
    *,
    tier: str = "REAL",
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Build `/v1/data/quality` payload from `core.data_quality_runs` + `staging.*` preserving legacy keys."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        dq_row = conn.execute(
            text(
                "SELECT run_id, run_at, report, report_path FROM core.data_quality_runs "
                "ORDER BY run_at DESC LIMIT 1;"
            )
        ).fetchone()
        q_rows = conn.execute(
            text(
                "SELECT source_name, COUNT(*)::BIGINT FROM staging.quarantine "
                "GROUP BY source_name ORDER BY source_name;"
            )
        ).fetchall()
        dedup_conflicts = int(
            conn.execute(text("SELECT COUNT(*) FROM staging.dedupe_audit;")).scalar_one()
        )
        row_counts = {}
        for tbl in ("states", "districts", "stations", "charger_units", "rto", "candidate_sites"):
            row_counts[f"core.{tbl}"] = int(
                conn.execute(text(f"SELECT COUNT(*) FROM core.{tbl};")).scalar_one()
            )

    run_id = str(dq_row[0]) if dq_row else "postgres-live"
    snap_date = dq_row[1].date().isoformat() if dq_row and hasattr(dq_row[1], "date") else "live"
    report_dict = dict(dq_row[2]) if dq_row and isinstance(dq_row[2], dict) else {}
    report_dict.setdefault("tables", row_counts)
    report_dict.setdefault("snapshot_id", run_id)
    report_dict.setdefault("tier", tier)
    report_dict.setdefault("snapshot_date", snap_date)
    if dq_row and dq_row[3]:
        report_dict.setdefault("report_path", str(dq_row[3]))

    return {
        "tier": tier,
        "snapshot_id": run_id,
        "snapshot_date": snap_date,
        "quality_report": report_dict,
        "quarantine_counts": {str(r[0]): int(r[1]) for r in q_rows},
        "dedup_conflicts": dedup_conflicts,
    }


def load_ev_registrations_from_db(engine: Engine | None = None) -> pd.DataFrame:
    """Query `core.ev_registrations_by_category` joined to RTOs and districts."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        rows = (
            conn.execute(
                text(
                    """
                SELECT
                    r.state_id AS state_code,
                    COALESCE(d.name, r.rto_name, r.rto_code) AS district_name,
                    r.rto_code,
                    r.rto_name,
                    CASE WHEN e.category = 'OTHER' THEN 'LCV' ELSE e.category END AS category,
                    e.count::BIGINT AS registrations
                FROM core.ev_registrations_by_category e
                JOIN core.rto r ON r.rto_id = e.rto_id
                LEFT JOIN core.districts d ON d.district_id = r.district_id
                WHERE r.state_id IS NOT NULL;
                """
                )
            )
            .mappings()
            .fetchall()
        )
    return pd.DataFrame([dict(r) for r in rows])


def load_stations_and_units_from_db(
    engine: Engine | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Query active stations and charger units from `core.stations` + `core.charger_units`."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        st_rows = (
            conn.execute(
                text(
                    """
                SELECT
                    s.station_id,
                    s.state_id AS state_code,
                    s.name AS station_name,
                    COALESCE(op.name_canonical, 'Unknown') AS operator,
                    COALESCE(op.ownership, 'unknown') AS govt_private,
                    COALESCE(d.name, s.city_village, '') AS district_raw,
                    COALESCE(s.city_village, '') AS city_village,
                    s.status,
                    ST_Y(s.geom::geometry) AS lat,
                    ST_X(s.geom::geometry) AS lon,
                    0.95::DOUBLE PRECISION AS uptime,
                    'public'::TEXT AS access
                FROM core.stations s
                LEFT JOIN core.operators op ON op.operator_id = s.operator_id
                LEFT JOIN core.districts d ON d.district_id = s.district_id
                WHERE s.status IN ('active', 'completed_new')
                  AND s.state_id IS NOT NULL;
                """
                )
            )
            .mappings()
            .fetchall()
        )

        cu_rows = (
            conn.execute(
                text(
                    """
                SELECT
                    cu.station_id,
                    cu.connector_type,
                    COALESCE(cu.charger_rating_kw, cu.connector_rating_kw, 7.4)::DOUBLE PRECISION AS power_kw,
                    GREATEST(1, COALESCE(cu.connector_count, 1))::INTEGER AS count,
                    COALESCE(cu.raw_text_charger_type, cu.connector_type, 'AC') AS raw_type
                FROM core.charger_units cu
                JOIN core.stations s ON s.station_id = cu.station_id
                WHERE s.status IN ('active', 'completed_new')
                  AND s.state_id IS NOT NULL;
                """
                )
            )
            .mappings()
            .fetchall()
        )

    stations_df = pd.DataFrame([dict(r) for r in st_rows])
    units_df = pd.DataFrame([dict(r) for r in cu_rows])

    if not units_df.empty:
        units_df["charger_type"] = [
            _map_charger_type(ct, pw)
            for ct, pw in zip(units_df["connector_type"], units_df["power_kw"], strict=True)
        ]
        agg_meta = units_df.groupby("station_id", as_index=False).agg(
            total_connectors=("count", "sum"),
            total_power_kw=("power_kw", "sum"),
            charger_summary=("raw_type", lambda s: ", ".join(sorted({str(x) for x in s}))[:120]),
        )
        if not stations_df.empty:
            stations_df = stations_df.merge(agg_meta, on="station_id", how="left")
    else:
        units_df = pd.DataFrame(columns=["station_id", "charger_type", "power_kw", "count"])

    if not stations_df.empty:
        for col, default in (
            ("total_connectors", 1),
            ("total_power_kw", 0.0),
            ("charger_summary", ""),
        ):
            if col not in stations_df.columns:
                stations_df[col] = default
            else:
                stations_df[col] = stations_df[col].fillna(default)

    return stations_df, units_df


def load_states_admin_from_db(engine: Engine | None = None) -> gpd.GeoDataFrame:
    """Load 36 ADM1 state polygons and metadata directly from PostGIS `core.states`."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT
                    state_id,
                    name,
                    code,
                    ST_AsGeoJSON(COALESCE(geom_map, ST_SimplifyPreserveTopology(geom, 0.005)))::TEXT AS geom_json
                FROM core.states
                ORDER BY name;
                """
            )
        ).fetchall()
    records = [
        {
            "level": "ADM1",
            "code": str(r[0]),
            "state_code": str(r[0]),
            "state_iso": str(r[2]),
            "name": str(r[1]),
            "geometry": shape(json.loads(r[3])),
        }
        for r in rows
    ]
    return gpd.GeoDataFrame(records, geometry="geometry", crs="EPSG:4326")


def load_districts_geojson_from_db(
    state_code: str,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Query `core.districts` GeoJSON FeatureCollection for `state_code` from PostGIS."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        rows = conn.execute(
            text(
                """
                SELECT
                    d.district_id,
                    d.state_id,
                    d.name,
                    ROUND((ST_Area(d.geom::geography) / 1000000.0)::numeric, 2)::DOUBLE PRECISION AS area_km2,
                    ST_AsGeoJSON(COALESCE(d.geom_map, ST_SimplifyPreserveTopology(d.geom, 0.003)))::json AS geom_json
                FROM core.districts d
                WHERE d.state_id = :state_id
                ORDER BY d.name;
                """
            ),
            {"state_id": state_code},
        ).fetchall()

    features = [
        {
            "type": "Feature",
            "geometry": r[4],
            "properties": {
                "level": "district",
                "code": str(r[0]),
                "name": str(r[2]),
                "parent_code": str(r[1]),
                "area_km2": float(r[3] or 0.0),
                "region_type": "district",
                "provenance": "OBS",
                "source": "postgres:core.districts",
                "snapshot_date": "live",
                "district_name": str(r[2]),
                "district_code": str(r[0]),
            },
        }
        for r in rows
    ]
    return {"type": "FeatureCollection", "features": features}


def load_traffic_plazas_from_db(engine: Engine | None = None) -> list[dict[str, Any]]:
    """Query `core.toll_plazas` + latest `FULL_TRAFFIC` daily PCU (plus raw vehicle splits) from PostgreSQL."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        rows = (
            conn.execute(
                text(
                    """
                SELECT
                    tp.plaza_id AS segment_id,
                    tp.name AS plaza_name,
                    ST_Y(tp.geom) AS lat,
                    ST_X(tp.geom) AS lon,
                    ROUND((COALESCE(tm.pcu, 0.0) / 30.0)::numeric, 0)::DOUBLE PRECISION AS aadt,
                    ROUND((COALESCE(rt_src.car_jeep_cnt, rt_rpt.car_jeep_cnt, '0')::numeric / 30.0), 0)::DOUBLE PRECISION AS car_jeep_cnt,
                    ROUND((COALESCE(rt_src.bus_truck_cnt, rt_rpt.bus_truck_cnt, '0')::numeric / 30.0), 0)::DOUBLE PRECISION AS bus_truck_cnt,
                    'OBS/IHMCL'::TEXT AS provenance
                FROM core.toll_plazas tp
                LEFT JOIN LATERAL (
                    SELECT pcu, month
                    FROM core.toll_traffic_monthly m
                    WHERE m.plaza_id = tp.plaza_id
                      AND m.data_scope = 'FULL_TRAFFIC'
                    ORDER BY m.month DESC
                    LIMIT 1
                ) tm ON true
                LEFT JOIN LATERAL (
                    SELECT
                        NULLIF(btrim(r.car_jeep_cnt), '') AS car_jeep_cnt,
                        NULLIF(btrim(r.bus_truck_cnt), '') AS bus_truck_cnt
                    FROM raw.ihmcl_traffic r
                    WHERE r.data_scope = 'FULL_TRAFFIC'
                      AND r.plaza_name_source = tp.matched_source_name
                    ORDER BY r.id DESC
                    LIMIT 1
                ) rt_src ON tp.matched_source_name IS NOT NULL
                LEFT JOIN LATERAL (
                    SELECT
                        NULLIF(btrim(r.car_jeep_cnt), '') AS car_jeep_cnt,
                        NULLIF(btrim(r.bus_truck_cnt), '') AS bus_truck_cnt
                    FROM raw.ihmcl_traffic r
                    WHERE r.data_scope = 'FULL_TRAFFIC'
                      AND r.plaza_name_report = tp.name
                    ORDER BY r.id DESC
                    LIMIT 1
                ) rt_rpt ON rt_src.car_jeep_cnt IS NULL
                ORDER BY tp.plaza_id;
                """
                )
            )
            .mappings()
            .fetchall()
        )
    return [dict(r) for r in rows]


def load_forecast_bundle_from_db(
    cfg: RunConfig,
    *,
    root_dir: Path,
    engine: Engine | None = None,
) -> ForecastBundle:
    """Build `ForecastBundle` directly from `core.forecast_state_monthly` + `core.forecast_history` (no parquet reads)."""
    eng = engine or get_engine()
    art_dir = Path(cfg.data_sources.forecast_artifacts_dir)
    if not art_dir.is_absolute():
        art_dir = root_dir / art_dir

    with eng.connect() as conn:
        fc_rows = (
            conn.execute(
                text(
                    """
                SELECT state_name, month, scenario, flow_value, stock_value,
                       lo80, hi80, lo95, hi95, model, tier, confidence
                FROM core.forecast_state_monthly
                ORDER BY state_name, month, scenario;
                """
                )
            )
            .mappings()
            .fetchall()
        )
        hs_rows = (
            conn.execute(
                text(
                    """
                SELECT state_name AS state, month, flow, stock, ev_2w, ev_3w, ev_4w, ev_bus, total_vehicles
                FROM core.forecast_history
                ORDER BY state_name, month;
                """
                )
            )
            .mappings()
            .fetchall()
        )

    if not fc_rows or not hs_rows:
        raise RuntimeError("core.forecast_state_monthly or core.forecast_history is empty in DB.")

    fc_long = pd.DataFrame([dict(r) for r in fc_rows])
    fc_long["month"] = pd.to_datetime(fc_long["month"])

    # Reconstruct monthly flow deltas from cumulative stock intervals (inverse of Phase 5 load)
    flow_piv = fc_long.pivot(
        index=["state_name", "month"], columns="scenario", values="flow_value"
    ).rename(
        columns={
            "conservative": "flow_conservative",
            "base": "flow_base",
            "optimistic": "flow_optimistic",
        }
    )
    stock_piv = fc_long.pivot(
        index=["state_name", "month"], columns="scenario", values="stock_value"
    ).rename(
        columns={
            "conservative": "stock_conservative",
            "base": "stock_base",
            "optimistic": "stock_optimistic",
        }
    )
    base_rows = fc_long[fc_long["scenario"] == "base"].copy().sort_values(["state_name", "month"])

    hs = pd.DataFrame([dict(r) for r in hs_rows])
    hs["month"] = pd.to_datetime(hs["month"])
    hs["year"] = hs["month"].dt.year.astype(int)
    last_stock_map = hs.sort_values("month").groupby("state")["stock"].last().to_dict()

    p10_list: list[float] = []
    p90_list: list[float] = []
    p25_list: list[float] = []
    p975_list: list[float] = []
    for st_name, grp in base_rows.groupby("state_name", sort=False):
        s0 = float(last_stock_map.get(st_name, 0.0))
        sp10 = grp["lo80"].astype(float).to_numpy()
        sp90 = grp["hi80"].astype(float).to_numpy()
        sp25 = grp["lo95"].astype(float).to_numpy()
        sp975 = grp["hi95"].astype(float).to_numpy()
        p10_list.extend([sp10[0] - s0, *(sp10[1:] - sp10[:-1])])
        p90_list.extend([sp90[0] - s0, *(sp90[1:] - sp90[:-1])])
        p25_list.extend([sp25[0] - s0, *(sp25[1:] - sp25[:-1])])
        p975_list.extend([sp975[0] - s0, *(sp975[1:] - sp975[:-1])])

    base_rows["p10"] = p10_list
    base_rows["p90"] = p90_list
    base_rows["p2_5"] = p25_list
    base_rows["p97_5"] = p975_list

    fc = (
        base_rows[
            ["state_name", "month", "p10", "p90", "p2_5", "p97_5", "model", "tier", "confidence"]
        ]
        .merge(flow_piv.reset_index(), on=["state_name", "month"], how="left")
        .merge(stock_piv.reset_index(), on=["state_name", "month"], how="left")
        .rename(columns={"state_name": "state"})
    )
    fc["flow_p50"] = fc["flow_base"]
    fc["stock_p50"] = fc["stock_base"]
    fc["year"] = fc["month"].dt.year.astype(int)

    # Lightweight metadata JSON/CSV tables (no parquet files read)
    state_metrics = (
        pd.read_csv(art_dir / "state_metrics.csv")
        if (art_dir / "state_metrics.csv").exists()
        else pd.DataFrame(
            columns=["state", "tier", "model", "confidence", "backtest_wMAPE_%", "n_points"]
        )
    )
    if not state_metrics.empty and "state" in state_metrics.columns:
        state_metrics = state_metrics[state_metrics["state"].isin(fc["state"].unique())].copy()

    # Compute district_shares directly from Postgres recent 3y registrations (zero parquet read)
    with eng.connect() as conn:
        ds_rows = (
            conn.execute(
                text(
                    """
                WITH dist_3y AS (
                    SELECT
                        st.name AS state,
                        COALESCE(d.name, 'Unmapped') AS district,
                        SUM(ey.bov_count)::DOUBLE PRECISION AS recent_3y
                    FROM core.ev_registrations_yearly ey
                    JOIN core.rto r ON r.rto_id = ey.rto_id
                    JOIN core.states st ON st.state_id = r.state_id
                    LEFT JOIN core.districts d ON d.district_id = r.district_id
                    WHERE ey.year >= 2024
                      AND d.district_id IS NOT NULL
                    GROUP BY st.name, COALESCE(d.name, 'Unmapped')
                )
                SELECT
                    state,
                    district,
                    recent_3y,
                    CASE
                        WHEN SUM(recent_3y) OVER (PARTITION BY state) > 0
                        THEN recent_3y / SUM(recent_3y) OVER (PARTITION BY state)
                        ELSE 0.0
                    END AS district_share
                FROM dist_3y
                ORDER BY state, district_share DESC;
                """
                )
            )
            .mappings()
            .fetchall()
        )
    district_shares = (
        pd.DataFrame([dict(r) for r in ds_rows])
        if ds_rows
        else pd.DataFrame(columns=["state", "district", "recent_3y", "district_share"])
    )
    leaderboard = (
        pd.read_csv(art_dir / "leaderboard.csv")
        if (art_dir / "leaderboard.csv").exists()
        else pd.DataFrame()
    )
    geo_coverage = (
        pd.read_csv(art_dir / "geo_coverage.csv")
        if (art_dir / "geo_coverage.csv").exists()
        else pd.DataFrame()
    )
    national_summary = (
        json.loads((art_dir / "national_summary.json").read_text(encoding="utf-8"))
        if (art_dir / "national_summary.json").exists()
        else {}
    )
    best_params = (
        json.loads((art_dir / "best_params.json").read_text(encoding="utf-8"))
        if (art_dir / "best_params.json").exists()
        else {}
    )

    return ForecastBundle(
        forecasts_state=fc,
        history_state=hs,
        state_metrics=state_metrics,
        district_shares=district_shares,
        leaderboard=leaderboard,
        geo_coverage=geo_coverage,
        national_summary=national_summary,
        best_params=best_params,
    )
