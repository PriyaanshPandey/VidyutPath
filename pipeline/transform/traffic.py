"""Transform & validate raw.ihmcl_traffic -> staging.ihmcl_traffic + staging.quarantine."""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from pipeline.extract.traffic import TrafficFileExtractResult


@dataclass(frozen=True)
class TrafficTransformSummary:
    rows_in: int
    valid_rows: int
    quarantined_rows: int
    quarantine_by_reason: dict[str, int]


def _parse_month(raw_month: str | None) -> date | None:
    s = str(raw_month or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})(?:-\d{2})?$", s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), 1)
    except ValueError:
        return None


def _parse_float(raw_val: str | None) -> float | None:
    s = str(raw_val or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def transform_traffic_batches(
    extracts: list[TrafficFileExtractResult],
    *,
    engine: Engine | None = None,
) -> TrafficTransformSummary:
    """Clean, validate, and route invalid IHMCL traffic rows to staging.quarantine."""
    eng = engine or get_engine()
    rows_in = 0
    valid_total = 0
    quarantined_total = 0
    reason_counts: Counter[str] = Counter()

    for ext in extracts:
        if ext.skipped:
            continue

        with eng.connect() as conn:
            raw_rows = (
                conn.execute(
                    text(
                        """
                    SELECT row_number, plaza_name_report, plaza_name_source,
                           latitude, longitude, total_cnt, reporting_month,
                           match_method, data_scope, file_hash, source_file
                    FROM raw.ihmcl_traffic
                    WHERE batch_id = :bid
                    ORDER BY row_number;
                    """
                    ),
                    {"bid": str(ext.batch_id)},
                )
                .mappings()
                .all()
            )

        rows_in += len(raw_rows)
        stg_records: list[dict[str, Any]] = []
        q_records: list[dict[str, Any]] = []

        for r in raw_rows:
            rnum = int(r["row_number"])
            pname = (
                str(r["plaza_name_report"] or "").strip()
                or str(r["plaza_name_source"] or "").strip()
            )
            lat = _parse_float(r["latitude"])
            lon = _parse_float(r["longitude"])
            pcu = _parse_float(r["total_cnt"])
            rmonth = _parse_month(r["reporting_month"])
            scope = str(r["data_scope"] or "ANNUAL_PASS")

            rej_code: str | None = None
            rej_detail: str | None = None
            if not pname:
                rej_code = "MISSING_PLAZA_NAME"
                rej_detail = "Plaza name is empty"
            elif lat is None or lon is None:
                rej_code = "COORDS_MISSING"
                rej_detail = f"Missing coordinates (match_method={r['match_method']})"
            elif not (6.0 <= lat <= 38.0 and 68.0 <= lon <= 98.0):
                rej_code = "COORDS_OUTSIDE_INDIA_BBOX"
                rej_detail = f"Coordinates outside India bbox ({lat}, {lon})"
            elif rmonth is None:
                rej_code = "INVALID_REPORTING_MONTH"
                rej_detail = f"Unparseable reporting_month={r['reporting_month']!r}"
            elif pcu is None or pcu < 0.0:
                rej_code = "INVALID_PCU"
                rej_detail = f"Invalid total_cnt={r['total_cnt']!r}"

            if rej_code is not None:
                reason_counts[rej_code] += 1
                q_records.append(
                    {
                        "source_name": ext.source_name,
                        "batch_id": str(ext.batch_id),
                        "row_number": rnum,
                        "reason_code": rej_code,
                        "reason_detail": rej_detail,
                        "payload": json.dumps(dict(r), default=str),
                    }
                )
                stg_records.append(
                    {
                        "batch_id": str(ext.batch_id),
                        "row_number": rnum,
                        "file_hash": ext.file_hash,
                        "plaza_name": pname or "UNKNOWN",
                        "latitude": lat if (lat is not None and -90 <= lat <= 90) else None,
                        "longitude": lon if (lon is not None and -180 <= lon <= 180) else None,
                        "reporting_month": rmonth,
                        "pcu": pcu,
                        "data_scope": scope,
                        "validation_status": "quarantined",
                    }
                )
            else:
                valid_total += 1
                stg_records.append(
                    {
                        "batch_id": str(ext.batch_id),
                        "row_number": rnum,
                        "file_hash": ext.file_hash,
                        "plaza_name": pname,
                        "latitude": lat,
                        "longitude": lon,
                        "reporting_month": rmonth,
                        "pcu": pcu,
                        "data_scope": scope,
                        "validation_status": "valid",
                    }
                )

        quarantined_total += len(q_records)
        with eng.begin() as conn:
            conn.execute(
                text("DELETE FROM staging.ihmcl_traffic WHERE batch_id = :bid;"),
                {"bid": str(ext.batch_id)},
            )
            conn.execute(
                text(
                    "DELETE FROM staging.quarantine WHERE batch_id = :bid AND source_name = :sname;"
                ),
                {"bid": str(ext.batch_id), "sname": ext.source_name},
            )
            if stg_records:
                conn.execute(
                    text(
                        """
                        INSERT INTO staging.ihmcl_traffic (
                            batch_id, row_number, file_hash, plaza_name,
                            latitude, longitude, geom, reporting_month, pcu,
                            data_scope, validation_status
                        )
                        VALUES (
                            :batch_id, :row_number, :file_hash, :plaza_name,
                            :latitude, :longitude,
                            CASE
                                WHEN CAST(:latitude AS DOUBLE PRECISION) IS NOT NULL
                                 AND CAST(:longitude AS DOUBLE PRECISION) IS NOT NULL
                                 AND CAST(:validation_status AS TEXT) = 'valid'
                                THEN ST_SetSRID(
                                    ST_MakePoint(
                                        CAST(:longitude AS DOUBLE PRECISION),
                                        CAST(:latitude AS DOUBLE PRECISION)
                                    ),
                                    4326
                                )
                                ELSE NULL
                            END,
                            :reporting_month, :pcu, :data_scope, :validation_status
                        );
                        """
                    ),
                    stg_records,
                )
            if q_records:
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
                    q_records,
                )

    return TrafficTransformSummary(
        rows_in=rows_in,
        valid_rows=valid_total,
        quarantined_rows=quarantined_total,
        quarantine_by_reason=dict(reason_counts),
    )
