"""Idempotent UPSERT of staging.ihmcl_traffic into core.toll_plazas and core.toll_traffic_monthly."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from pipeline.extract.traffic import TrafficFileExtractResult


def deterministic_plaza_id(lat: float, lon: float, plaza_name: str) -> str:
    """Stable deterministic toll plaza ID from 5-decimal coords + normalised plaza name."""
    pname = re.sub(r"[^a-z0-9]+", " ", plaza_name.lower()).strip()
    key = f"{lat:.5f}|{lon:.5f}|{pname}"
    return f"PL_{hashlib.sha256(key.encode('utf-8')).hexdigest()[:20]}"


@dataclass(frozen=True)
class TrafficLoadSummary:
    plazas_upserted: int
    monthly_rows_upserted: int


def load_traffic_to_core(
    extracts: list[TrafficFileExtractResult],
    *,
    engine: Engine | None = None,
) -> TrafficLoadSummary:
    """Load valid staging.ihmcl_traffic batches into core.toll_plazas and core.toll_traffic_monthly."""
    eng = engine or get_engine()
    batch_ids = [str(e.batch_id) for e in extracts if not e.skipped]
    if not batch_ids:
        return TrafficLoadSummary(plazas_upserted=0, monthly_rows_upserted=0)

    with eng.connect() as conn:
        rows = (
            conn.execute(
                text(
                    """
                SELECT s.plaza_name, s.latitude, s.longitude, s.reporting_month,
                       s.pcu, s.data_scope, r.plaza_name_source
                FROM staging.ihmcl_traffic s
                JOIN raw.ihmcl_traffic r
                  ON r.batch_id = s.batch_id AND r.row_number = s.row_number
                WHERE s.batch_id = ANY(CAST(:bids AS uuid[]))
                  AND s.validation_status = 'valid'
                ORDER BY s.reporting_month, s.plaza_name;
                """
                ),
                {"bids": batch_ids},
            )
            .mappings()
            .all()
        )

    plazas: dict[str, dict[str, Any]] = {}
    monthly: dict[tuple[str, date], dict[str, Any]] = {}

    for r in rows:
        lat = float(r["latitude"])
        lon = float(r["longitude"])
        pname = str(r["plaza_name"])
        pid = deterministic_plaza_id(lat, lon, pname)
        plazas[pid] = {
            "plaza_id": pid,
            "name": pname,
            "matched_source_name": str(r["plaza_name_source"] or "") or None,
            "lat": lat,
            "lon": lon,
        }
        rmonth = r["reporting_month"]
        is_half = rmonth == date(2025, 8, 1)
        mkey = (pid, rmonth)
        if mkey not in monthly:
            monthly[mkey] = {
                "plaza_id": pid,
                "month": rmonth,
                "pcu": float(r["pcu"]),
                "data_scope": str(r["data_scope"]),
                "is_half_month": is_half,
            }
        else:
            # Aggregate rare duplicate rows in the same (plaza, month) rather than overwriting
            monthly[mkey]["pcu"] += float(r["pcu"])

    with eng.begin() as conn:
        if plazas:
            conn.execute(
                text(
                    """
                    INSERT INTO core.toll_plazas (plaza_id, name, matched_source_name, geom)
                    VALUES (
                        :plaza_id, :name, :matched_source_name,
                        ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)
                    )
                    ON CONFLICT (plaza_id) DO UPDATE
                    SET name = EXCLUDED.name,
                        matched_source_name = COALESCE(EXCLUDED.matched_source_name, core.toll_plazas.matched_source_name),
                        geom = EXCLUDED.geom;
                    """
                ),
                list(plazas.values()),
            )
        if monthly:
            conn.execute(
                text(
                    """
                    INSERT INTO core.toll_traffic_monthly (
                        plaza_id, month, pcu, data_scope, is_half_month
                    )
                    VALUES (:plaza_id, :month, :pcu, :data_scope, :is_half_month)
                    ON CONFLICT (plaza_id, month) DO UPDATE
                    SET pcu = EXCLUDED.pcu,
                        data_scope = EXCLUDED.data_scope,
                        is_half_month = EXCLUDED.is_half_month;
                    """
                ),
                list(monthly.values()),
            )

    return TrafficLoadSummary(
        plazas_upserted=len(plazas),
        monthly_rows_upserted=len(monthly),
    )
