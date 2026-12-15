"""Phase 5 derived-layer loaders: candidate_sites, grid_assets, and EV forecasts/history."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from pipeline.extract.chargers import compute_file_sha256
from pipeline.transform.admin_resolver import resolve_state

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CANDIDATES_PARQUET = REPO_ROOT / "data" / "snapshots" / "real_india_candidates.parquet"
DEFAULT_ELECTRICITY_CSV = REPO_ROOT / "Electricity-Data" / "Points" / "india_electricity_final.csv"
DEFAULT_FORECASTS_PARQUET = REPO_ROOT / "forecast_engine" / "artifacts" / "forecasts_state.parquet"
DEFAULT_HISTORY_PARQUET = REPO_ROOT / "forecast_engine" / "artifacts" / "history_state.parquet"

# TODO: Electricity-Data/Transmission-Lines/india_transmission_lines.geojson (129 MB) is
# currently only checked for existence in evplan/data/ingest.py and is NOT used at runtime.
# Keep it on disk in data_lake/ unless future feeder/line routing requires loading it.

GRID_ASSET_TYPES: frozenset[str] = frozenset({"substation", "transformer", "plant"})


@dataclass(frozen=True)
class CandidateLoadSummary:
    source_rows: int
    loaded_rows: int
    skipped_invalid: int


@dataclass(frozen=True)
class GridAssetLoadSummary:
    csv_total_rows: int
    filtered_asset_rows: int
    valid_rows: int
    quarantined_rows: int
    loaded_rows: int
    skipped_extract: bool


@dataclass(frozen=True)
class ForecastLoadSummary:
    forecasts_source_rows: int
    history_source_rows: int
    annual_rows_loaded: int
    monthly_rows_loaded: int
    history_rows_loaded: int
    skipped_extract: bool


def deterministic_grid_asset_id(asset_type: str, lat: float, lon: float, name: str) -> str:
    """Stable deterministic ID for core.grid_assets."""
    norm_name = re.sub(r"\s+", " ", name.strip().lower())
    key = f"{asset_type.strip().lower()}|{lat:.5f}|{lon:.5f}|{norm_name}"
    return f"GA_{hashlib.sha256(key.encode('utf-8')).hexdigest()[:20]}"


def _parse_voltage_kv(raw_voltage: str | None) -> float | None:
    s = str(raw_voltage or "").strip()
    if not s:
        return None
    nums: list[float] = []
    for part in re.split(r"[;,/\s]+", s):
        if not part:
            continue
        try:
            v = float(part)
            if v > 0.0:
                nums.append(v)
        except ValueError:
            continue
    if not nums:
        return None
    max_v = max(nums)
    # OSM voltage tag is in Volts (e.g. 11000, 132000, 400000); convert to kV if >= 1000
    return round(max_v / 1000.0 if max_v >= 1000.0 else max_v, 3)


def load_candidate_sites(
    parquet_path: Path = DEFAULT_CANDIDATES_PARQUET,
    *,
    engine: Engine | None = None,
) -> CandidateLoadSummary:
    """Load real_india_candidates.parquet into core.candidate_sites and resolve state/district spatially."""
    if not parquet_path.exists():
        raise FileNotFoundError(f"Candidates parquet not found: {parquet_path}")

    eng = engine or get_engine()
    df = pd.read_parquet(parquet_path)
    source_rows = len(df)
    if source_rows == 0:
        return CandidateLoadSummary(source_rows=0, loaded_rows=0, skipped_invalid=0)

    valid_mask = (
        df["lat"].notna()
        & df["lon"].notna()
        & df["lat"].astype(float).between(6.0, 38.0)
        & df["lon"].astype(float).between(68.0, 98.0)
    )
    valid_df = df[valid_mask].copy()
    skipped = int((~valid_mask).sum())

    records: list[dict[str, Any]] = []
    for r in valid_df.to_dict(orient="records"):
        records.append(
            {
                "candidate_id": str(r["site_id"]),
                "lat": float(r["lat"]),
                "lon": float(r["lon"]),
                "poi_type": str(r.get("parcel_type") or "default"),
                "site_name": str(r.get("site_name") or ""),
                "osm_id": str(r.get("osm_id") or ""),
                "bays_max": int(r["bays_max"]) if pd.notna(r.get("bays_max")) else None,
                "grid_dist_m": float(r["grid_dist_m"]) if pd.notna(r.get("grid_dist_m")) else None,
                "spare_kw": float(r["spare_kw"]) if pd.notna(r.get("spare_kw")) else None,
                "pop_density_km2": float(r["pop_density_km2"])
                if pd.notna(r.get("pop_density_km2"))
                else None,
                "ntl_radiance": float(r["ntl_radiance"])
                if pd.notna(r.get("ntl_radiance"))
                else None,
                "nearest_toll_km": float(r["nearest_toll_km"])
                if pd.notna(r.get("nearest_toll_km"))
                else None,
                "traffic_proxy": float(r["traffic_proxy"])
                if pd.notna(r.get("traffic_proxy"))
                else None,
                "region_multiplier": float(r["region_multiplier"])
                if pd.notna(r.get("region_multiplier"))
                else None,
            }
        )

    with eng.begin() as conn:
        upsert_sql = text(
            """
            INSERT INTO core.candidate_sites (
                candidate_id, geom, poi_type, site_name, osm_id, bays_max,
                grid_dist_m, spare_kw, pop_density_km2, ntl_radiance,
                nearest_toll_km, traffic_proxy, region_multiplier
            )
            VALUES (
                :candidate_id,
                ST_SetSRID(ST_MakePoint(:lon, :lat), 4326),
                :poi_type, :site_name, :osm_id, :bays_max,
                :grid_dist_m, :spare_kw, :pop_density_km2, :ntl_radiance,
                :nearest_toll_km, :traffic_proxy, :region_multiplier
            )
            ON CONFLICT (candidate_id) DO UPDATE
            SET geom = EXCLUDED.geom,
                poi_type = EXCLUDED.poi_type,
                site_name = EXCLUDED.site_name,
                osm_id = EXCLUDED.osm_id,
                bays_max = EXCLUDED.bays_max,
                grid_dist_m = EXCLUDED.grid_dist_m,
                spare_kw = EXCLUDED.spare_kw,
                pop_density_km2 = EXCLUDED.pop_density_km2,
                ntl_radiance = EXCLUDED.ntl_radiance,
                nearest_toll_km = EXCLUDED.nearest_toll_km,
                traffic_proxy = EXCLUDED.traffic_proxy,
                region_multiplier = EXCLUDED.region_multiplier;
            """
        )
        for start in range(0, len(records), 2000):
            conn.execute(upsert_sql, records[start : start + 2000])

        # Resolve state_id and district_id via PostGIS spatial join (with nearest fallback for coastal edges)
        conn.execute(
            text(
                """
                UPDATE core.candidate_sites c
                SET state_id = s.state_id
                FROM core.states s
                WHERE ST_Contains(s.geom, c.geom);

                UPDATE core.candidate_sites c
                SET state_id = (
                    SELECT s.state_id
                    FROM core.states s
                    ORDER BY s.geom <-> c.geom
                    LIMIT 1
                )
                WHERE c.state_id IS NULL;

                UPDATE core.candidate_sites c
                SET district_id = d.district_id
                FROM core.districts d
                WHERE ST_Contains(d.geom, c.geom);

                UPDATE core.candidate_sites c
                SET district_id = (
                    SELECT d.district_id
                    FROM core.districts d
                    WHERE d.state_id = c.state_id
                    ORDER BY d.geom <-> c.geom
                    LIMIT 1
                )
                WHERE c.district_id IS NULL AND c.state_id IS NOT NULL;
                """
            )
        )

        loaded_cnt = int(
            conn.execute(text("SELECT COUNT(*) FROM core.candidate_sites;")).scalar_one()
        )

    return CandidateLoadSummary(
        source_rows=source_rows,
        loaded_rows=loaded_cnt,
        skipped_invalid=skipped,
    )


def load_grid_assets(
    csv_path: Path = DEFAULT_ELECTRICITY_CSV,
    *,
    source_name: str = "electricity_points_derived",
    engine: Engine | None = None,
) -> GridAssetLoadSummary:
    """Extract derived substations/transformers/plants -> raw -> staging -> core.grid_assets."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Electricity CSV not found: {csv_path}")

    eng = engine or get_engine()
    file_hash = compute_file_sha256(csv_path)

    with eng.connect() as conn:
        existing = conn.execute(
            text(
                "SELECT batch_id, row_count, status FROM raw.ingest_batches "
                "WHERE source_name = :sname AND file_hash = :fhash;"
            ),
            {"sname": source_name, "fhash": file_hash},
        ).fetchone()
        if existing is not None and str(existing[2]) == "completed":
            core_cnt = int(
                conn.execute(text("SELECT COUNT(*) FROM core.grid_assets;")).scalar_one()
            )
            if core_cnt > 0:
                return GridAssetLoadSummary(
                    csv_total_rows=0,
                    filtered_asset_rows=int(existing[1]),
                    valid_rows=core_cnt,
                    quarantined_rows=0,
                    loaded_rows=core_cnt,
                    skipped_extract=True,
                )

    usecols = [
        "type",
        "longitude",
        "latitude",
        "name",
        "voltage",
        "operator",
        "substation",
        "transformer",
        "frequency",
        "location",
    ]
    total_csv_rows = 0
    filtered_chunks: list[pd.DataFrame] = []
    for chunk in pd.read_csv(
        csv_path, usecols=usecols, dtype=str, keep_default_na=False, chunksize=200_000
    ):
        total_csv_rows += len(chunk)
        sub = chunk[chunk["type"].str.strip().str.lower().isin(GRID_ASSET_TYPES)]
        if not sub.empty:
            filtered_chunks.append(sub)

    df = (
        pd.concat(filtered_chunks, ignore_index=True)
        if filtered_chunks
        else pd.DataFrame(columns=usecols)
    )
    filtered_count = len(df)
    batch_id = uuid.uuid4()

    with eng.begin() as conn:
        if existing is not None:
            old_bid = str(existing[0])
            conn.execute(
                text("DELETE FROM staging.grid_assets WHERE batch_id = :bid;"), {"bid": old_bid}
            )
            conn.execute(
                text("DELETE FROM raw.electricity_points WHERE batch_id = :bid;"), {"bid": old_bid}
            )
            conn.execute(
                text("DELETE FROM raw.ingest_batches WHERE batch_id = :bid;"), {"bid": old_bid}
            )

        conn.execute(
            text(
                """
                INSERT INTO raw.ingest_batches (
                    batch_id, source_name, file_name, file_hash, row_count, status
                )
                VALUES (:batch_id, :source_name, :file_name, :file_hash, :row_count, 'running');
                """
            ),
            {
                "batch_id": str(batch_id),
                "source_name": source_name,
                "file_name": csv_path.name,
                "file_hash": file_hash,
                "row_count": filtered_count,
            },
        )

        raw_recs: list[dict[str, Any]] = []
        stg_recs: list[dict[str, Any]] = []
        q_recs: list[dict[str, Any]] = []
        core_by_id: dict[str, dict[str, Any]] = {}

        for idx, r in enumerate(df.to_dict(orient="records"), start=1):
            atype = str(r["type"]).strip().lower()
            aname = str(r["name"] or "").strip()
            raw_recs.append(
                {
                    **{k: str(r[k]) for k in usecols},
                    "source_file": str(csv_path),
                    "file_hash": file_hash,
                    "row_number": idx,
                    "batch_id": str(batch_id),
                }
            )

            try:
                lat = float(str(r["latitude"]).strip())
                lon = float(str(r["longitude"]).strip())
            except ValueError:
                lat, lon = None, None  # type: ignore[assignment]

            v_kv = _parse_voltage_kv(r["voltage"])
            if lat is None or lon is None or not (6.0 <= lat <= 38.0 and 68.0 <= lon <= 98.0):
                q_recs.append(
                    {
                        "source_name": source_name,
                        "batch_id": str(batch_id),
                        "row_number": idx,
                        "reason_code": "COORDS_OUTSIDE_INDIA_OR_INVALID",
                        "reason_detail": f"Invalid coords ({r['latitude']}, {r['longitude']})",
                        "payload": json.dumps(r),
                    }
                )
                stg_recs.append(
                    {
                        "batch_id": str(batch_id),
                        "row_number": idx,
                        "file_hash": file_hash,
                        "asset_type": atype,
                        "name": aname or None,
                        "voltage_kv": v_kv,
                        "latitude": None,
                        "longitude": None,
                        "validation_status": "quarantined",
                    }
                )
            else:
                stg_recs.append(
                    {
                        "batch_id": str(batch_id),
                        "row_number": idx,
                        "file_hash": file_hash,
                        "asset_type": atype,
                        "name": aname or None,
                        "voltage_kv": v_kv,
                        "latitude": lat,
                        "longitude": lon,
                        "validation_status": "valid",
                    }
                )
                aid = deterministic_grid_asset_id(atype, lat, lon, aname)
                core_by_id[aid] = {
                    "asset_id": aid,
                    "asset_type": atype,
                    "name": aname or None,
                    "voltage_kv": v_kv,
                    "latitude": lat,
                    "longitude": lon,
                }

        if raw_recs:
            conn.execute(
                text(
                    """
                    INSERT INTO raw.electricity_points (
                        type, longitude, latitude, name, voltage, operator,
                        substation, transformer, frequency, location,
                        source_file, file_hash, row_number, batch_id
                    )
                    VALUES (
                        :type, :longitude, :latitude, :name, :voltage, :operator,
                        :substation, :transformer, :frequency, :location,
                        :source_file, :file_hash, :row_number, :batch_id
                    );
                    """
                ),
                raw_recs,
            )

        if stg_recs:
            conn.execute(
                text(
                    """
                    INSERT INTO staging.grid_assets (
                        batch_id, row_number, file_hash, asset_type, name,
                        voltage_kv, latitude, longitude, geom, validation_status
                    )
                    VALUES (
                        :batch_id, :row_number, :file_hash, :asset_type, :name,
                        :voltage_kv, :latitude, :longitude,
                        CASE
                            WHEN CAST(:latitude AS DOUBLE PRECISION) IS NOT NULL
                             AND CAST(:longitude AS DOUBLE PRECISION) IS NOT NULL
                            THEN ST_SetSRID(
                                ST_MakePoint(
                                    CAST(:longitude AS DOUBLE PRECISION),
                                    CAST(:latitude AS DOUBLE PRECISION)
                                ),
                                4326
                            )
                            ELSE NULL
                        END,
                        :validation_status
                    );
                    """
                ),
                stg_recs,
            )

        if q_recs:
            conn.execute(
                text(
                    """
                    INSERT INTO staging.quarantine (
                        source_name, batch_id, row_number, reason_code, reason_detail, payload
                    )
                    VALUES (
                        :source_name, :batch_id, :row_number, :reason_code, :reason_detail,
                        CAST(:payload AS jsonb)
                    );
                    """
                ),
                q_recs,
            )

        if core_by_id:
            conn.execute(
                text(
                    """
                    INSERT INTO core.grid_assets (asset_id, asset_type, geom, name, voltage_kv)
                    VALUES (
                        :asset_id, :asset_type,
                        ST_SetSRID(ST_MakePoint(:longitude, :latitude), 4326),
                        :name, :voltage_kv
                    )
                    ON CONFLICT (asset_id) DO UPDATE
                    SET asset_type = EXCLUDED.asset_type,
                        geom = EXCLUDED.geom,
                        name = COALESCE(EXCLUDED.name, core.grid_assets.name),
                        voltage_kv = COALESCE(EXCLUDED.voltage_kv, core.grid_assets.voltage_kv);
                    """
                ),
                list(core_by_id.values()),
            )

        conn.execute(
            text(
                "UPDATE raw.ingest_batches SET status = 'completed', finished_at = now() "
                "WHERE batch_id = :bid;"
            ),
            {"bid": str(batch_id)},
        )

    return GridAssetLoadSummary(
        csv_total_rows=total_csv_rows,
        filtered_asset_rows=filtered_count,
        valid_rows=len(stg_recs) - len(q_recs),
        quarantined_rows=len(q_recs),
        loaded_rows=len(core_by_id),
        skipped_extract=False,
    )


def load_forecasts(
    forecasts_path: Path = DEFAULT_FORECASTS_PARQUET,
    history_path: Path = DEFAULT_HISTORY_PARQUET,
    *,
    source_name: str = "forecast_state_parquet",
    engine: Engine | None = None,
) -> ForecastLoadSummary:
    """Load forecasts_state.parquet and history_state.parquet into raw/staging/core forecast tables."""
    if not forecasts_path.exists():
        raise FileNotFoundError(f"Forecast parquet not found: {forecasts_path}")
    if not history_path.exists():
        raise FileNotFoundError(f"History parquet not found: {history_path}")

    eng = engine or get_engine()
    fc_hash = compute_file_sha256(forecasts_path)
    hs_hash = compute_file_sha256(history_path)
    combo_hash = hashlib.sha256(f"{fc_hash}|{hs_hash}".encode()).hexdigest()

    with eng.connect() as conn:
        existing = conn.execute(
            text(
                "SELECT batch_id, status FROM raw.ingest_batches "
                "WHERE source_name = :sname AND file_hash = :fhash;"
            ),
            {"sname": source_name, "fhash": combo_hash},
        ).fetchone()
        if existing is not None and str(existing[1]) == "completed":
            ann_cnt = int(
                conn.execute(text("SELECT COUNT(*) FROM core.forecast_state;")).scalar_one()
            )
            mon_cnt = int(
                conn.execute(text("SELECT COUNT(*) FROM core.forecast_state_monthly;")).scalar_one()
            )
            hist_cnt = int(
                conn.execute(text("SELECT COUNT(*) FROM core.forecast_history;")).scalar_one()
            )
            if ann_cnt > 0 and mon_cnt > 0 and hist_cnt > 0:
                return ForecastLoadSummary(
                    forecasts_source_rows=0,
                    history_source_rows=0,
                    annual_rows_loaded=ann_cnt,
                    monthly_rows_loaded=mon_cnt,
                    history_rows_loaded=hist_cnt,
                    skipped_extract=True,
                )

    fc_df = pd.read_parquet(forecasts_path)
    fc_df["month"] = pd.to_datetime(fc_df["month"])
    fc_df["year"] = fc_df["month"].dt.year.astype(int)

    hs_df = pd.read_parquet(history_path)
    hs_df["month"] = pd.to_datetime(hs_df["month"])

    all_states = sorted(set(fc_df["state"].astype(str)) | set(hs_df["state"].astype(str)))
    state_map = {
        s: (None if s == "All India" else resolve_state(s, engine=eng)[0]) for s in all_states
    }

    last_actual_stock_by_state = (
        hs_df.sort_values("month").groupby("state")["stock"].last().to_dict()
    )

    batch_id = uuid.uuid4()
    raw_fc_recs: list[dict[str, Any]] = []
    stg_fc_recs: list[dict[str, Any]] = []
    mon_fc_recs: list[dict[str, Any]] = []

    # Build cumulative stock 80%/95% prediction intervals per state (matching evplan/forecast/engine.py)
    fc_df = fc_df.sort_values(["state", "month"]).reset_index(drop=True)
    for state_name, grp in fc_df.groupby("state", sort=False):
        base_s = float(last_actual_stock_by_state.get(state_name, 0.0))
        sp10_arr = base_s + grp["p10"].astype(float).cumsum().to_numpy()
        sp90_arr = base_s + grp["p90"].astype(float).cumsum().to_numpy()
        sp25_arr = base_s + grp["p2_5"].astype(float).cumsum().to_numpy()
        sp975_arr = base_s + grp["p97_5"].astype(float).cumsum().to_numpy()

        sid = state_map.get(str(state_name))
        for pos, r in enumerate(grp.to_dict(orient="records")):
            rnum = len(raw_fc_recs) + 1
            raw_fc_recs.append(
                {
                    "state": str(r["state"]),
                    "month": r["month"].strftime("%Y-%m-%d"),
                    "flow_p50": str(r["flow_p50"]),
                    "p10": str(r["p10"]),
                    "p90": str(r["p90"]),
                    "p2_5": str(r["p2_5"]),
                    "p97_5": str(r["p97_5"]),
                    "stock_p50": str(r["stock_p50"]),
                    "flow_conservative": str(r["flow_conservative"]),
                    "flow_base": str(r["flow_base"]),
                    "flow_optimistic": str(r["flow_optimistic"]),
                    "stock_conservative": str(r["stock_conservative"]),
                    "stock_base": str(r["stock_base"]),
                    "stock_optimistic": str(r["stock_optimistic"]),
                    "model": str(r["model"]),
                    "tier": str(r["tier"]),
                    "confidence": str(r["confidence"]),
                    "source_file": str(forecasts_path),
                    "file_hash": combo_hash,
                    "row_number": rnum,
                    "batch_id": str(batch_id),
                }
            )

            m_date = r["month"].date()
            for scen in ("conservative", "base", "optimistic"):
                fval = float(r[f"flow_{scen}"])
                sval = float(r[f"stock_{scen}"])
                mon_fc_recs.append(
                    {
                        "state_id": sid,
                        "state_name": str(state_name),
                        "month": m_date,
                        "scenario": scen,
                        "flow_value": fval,
                        "stock_value": sval,
                        "lo80": float(sp10_arr[pos]),
                        "hi80": float(sp90_arr[pos]),
                        "lo95": float(sp25_arr[pos]),
                        "hi95": float(sp975_arr[pos]),
                        "model": str(r["model"]),
                        "tier": str(r["tier"]),
                        "confidence": str(r["confidence"]),
                    }
                )
                if sid is not None:
                    stg_fc_recs.append(
                        {
                            "batch_id": str(batch_id),
                            "row_number": rnum,
                            "file_hash": combo_hash,
                            "state_norm": sid,
                            "year": int(r["year"]),
                            "scenario": scen,
                            "value": sval,
                            "lo80": float(sp10_arr[pos]),
                            "hi80": float(sp90_arr[pos]),
                            "lo95": float(sp25_arr[pos]),
                            "hi95": float(sp975_arr[pos]),
                        }
                    )

    # Annual end-of-year (December) rows for 36 states -> core.forecast_state
    ann_df = pd.DataFrame(mon_fc_recs)
    ann_df = ann_df[ann_df["state_id"].notna()].copy()
    ann_df["year"] = pd.to_datetime(ann_df["month"]).dt.year.astype(int)
    ann_eoy = (
        ann_df.sort_values("month").groupby(["state_id", "year", "scenario"], as_index=False).last()
    )
    ann_recs = [
        {
            "state_id": str(r["state_id"]),
            "year": int(r["year"]),
            "scenario": str(r["scenario"]),
            "value": float(r["stock_value"]),
            "lo80": float(r["lo80"]),
            "hi80": float(r["hi80"]),
            "lo95": float(r["lo95"]),
            "hi95": float(r["hi95"]),
        }
        for r in ann_eoy.to_dict(orient="records")
    ]

    hist_recs = [
        {
            "state_id": state_map.get(str(r["state"])),
            "state_name": str(r["state"]),
            "month": r["month"].date(),
            "flow": float(r["flow"]),
            "stock": float(r["stock"]),
            "ev_2w": float(r["ev_2w"]) if pd.notna(r["ev_2w"]) else None,
            "ev_3w": float(r["ev_3w"]) if pd.notna(r["ev_3w"]) else None,
            "ev_4w": float(r["ev_4w"]) if pd.notna(r["ev_4w"]) else None,
            "ev_bus": float(r["ev_bus"]) if pd.notna(r["ev_bus"]) else None,
            "total_vehicles": float(r["total_vehicles"]) if pd.notna(r["total_vehicles"]) else None,
        }
        for r in hs_df.to_dict(orient="records")
    ]

    with eng.begin() as conn:
        if existing is not None:
            old_bid = str(existing[0])
            conn.execute(
                text("DELETE FROM staging.forecast_state WHERE batch_id = :bid;"), {"bid": old_bid}
            )
            conn.execute(
                text("DELETE FROM raw.forecast_state WHERE batch_id = :bid;"), {"bid": old_bid}
            )
            conn.execute(
                text("DELETE FROM raw.ingest_batches WHERE batch_id = :bid;"), {"bid": old_bid}
            )

        conn.execute(
            text(
                """
                INSERT INTO raw.ingest_batches (
                    batch_id, source_name, file_name, file_hash, row_count, status
                )
                VALUES (:batch_id, :source_name, :file_name, :file_hash, :row_count, 'running');
                """
            ),
            {
                "batch_id": str(batch_id),
                "source_name": source_name,
                "file_name": f"{forecasts_path.name}+{history_path.name}",
                "file_hash": combo_hash,
                "row_count": len(raw_fc_recs),
            },
        )

        if raw_fc_recs:
            conn.execute(
                text(
                    """
                    INSERT INTO raw.forecast_state (
                        state, month, flow_p50, p10, p90, p2_5, p97_5, stock_p50,
                        flow_conservative, flow_base, flow_optimistic,
                        stock_conservative, stock_base, stock_optimistic,
                        model, tier, confidence,
                        source_file, file_hash, row_number, batch_id
                    )
                    VALUES (
                        :state, :month, :flow_p50, :p10, :p90, :p2_5, :p97_5, :stock_p50,
                        :flow_conservative, :flow_base, :flow_optimistic,
                        :stock_conservative, :stock_base, :stock_optimistic,
                        :model, :tier, :confidence,
                        :source_file, :file_hash, :row_number, :batch_id
                    );
                    """
                ),
                raw_fc_recs,
            )

        if stg_fc_recs:
            sql_stg = text(
                """
                INSERT INTO staging.forecast_state (
                    batch_id, row_number, file_hash, state_norm, year, scenario,
                    value, lo80, hi80, lo95, hi95, validation_status
                )
                VALUES (
                    :batch_id, :row_number, :file_hash, :state_norm, :year, :scenario,
                    :value, :lo80, :hi80, :lo95, :hi95, 'valid'
                );
                """
            )
            for s in range(0, len(stg_fc_recs), 5000):
                conn.execute(sql_stg, stg_fc_recs[s : s + 5000])

        if ann_recs:
            conn.execute(
                text(
                    """
                    INSERT INTO core.forecast_state (
                        state_id, year, scenario, value, lo80, hi80, lo95, hi95
                    )
                    VALUES (:state_id, :year, :scenario, :value, :lo80, :hi80, :lo95, :hi95)
                    ON CONFLICT (state_id, year, scenario) DO UPDATE
                    SET value = EXCLUDED.value,
                        lo80 = EXCLUDED.lo80,
                        hi80 = EXCLUDED.hi80,
                        lo95 = EXCLUDED.lo95,
                        hi95 = EXCLUDED.hi95;
                    """
                ),
                ann_recs,
            )

        if mon_fc_recs:
            sql_mon = text(
                """
                INSERT INTO core.forecast_state_monthly (
                    state_id, state_name, month, scenario, flow_value, stock_value,
                    lo80, hi80, lo95, hi95, model, tier, confidence
                )
                VALUES (
                    :state_id, :state_name, :month, :scenario, :flow_value, :stock_value,
                    :lo80, :hi80, :lo95, :hi95, :model, :tier, :confidence
                )
                ON CONFLICT (state_name, month, scenario) DO UPDATE
                SET state_id = EXCLUDED.state_id,
                    flow_value = EXCLUDED.flow_value,
                    stock_value = EXCLUDED.stock_value,
                    lo80 = EXCLUDED.lo80,
                    hi80 = EXCLUDED.hi80,
                    lo95 = EXCLUDED.lo95,
                    hi95 = EXCLUDED.hi95,
                    model = EXCLUDED.model,
                    tier = EXCLUDED.tier,
                    confidence = EXCLUDED.confidence;
                """
            )
            for s in range(0, len(mon_fc_recs), 5000):
                conn.execute(sql_mon, mon_fc_recs[s : s + 5000])

        if hist_recs:
            sql_h = text(
                """
                INSERT INTO core.forecast_history (
                    state_id, state_name, month, flow, stock,
                    ev_2w, ev_3w, ev_4w, ev_bus, total_vehicles
                )
                VALUES (
                    :state_id, :state_name, :month, :flow, :stock,
                    :ev_2w, :ev_3w, :ev_4w, :ev_bus, :total_vehicles
                )
                ON CONFLICT (state_name, month) DO UPDATE
                SET state_id = EXCLUDED.state_id,
                    flow = EXCLUDED.flow,
                    stock = EXCLUDED.stock,
                    ev_2w = EXCLUDED.ev_2w,
                    ev_3w = EXCLUDED.ev_3w,
                    ev_4w = EXCLUDED.ev_4w,
                    ev_bus = EXCLUDED.ev_bus,
                    total_vehicles = EXCLUDED.total_vehicles;
                """
            )
            for s in range(0, len(hist_recs), 5000):
                conn.execute(sql_h, hist_recs[s : s + 5000])

        conn.execute(
            text(
                "UPDATE raw.ingest_batches SET status = 'completed', finished_at = now() "
                "WHERE batch_id = :bid;"
            ),
            {"bid": str(batch_id)},
        )

    return ForecastLoadSummary(
        forecasts_source_rows=len(fc_df),
        history_source_rows=len(hs_df),
        annual_rows_loaded=len(ann_recs),
        monthly_rows_loaded=len(mon_fc_recs),
        history_rows_loaded=len(hist_recs),
        skipped_extract=False,
    )
