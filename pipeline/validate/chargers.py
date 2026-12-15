"""Step 5: Pandera schema + business rule validation for staging.stations_clean -> staging.quarantine."""

from __future__ import annotations

import json
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Any

import pandas as pd
from pandera.pandas import Check, Column, DataFrameSchema
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine

VALID_CHARGER_SCHEMA = DataFrameSchema(
    columns={
        "operator_canonical": Column(str, checks=Check.str_length(min_value=1), nullable=False),
        "latitude": Column(float, checks=Check.in_range(6.0, 38.0), nullable=False),
        "longitude": Column(float, checks=Check.in_range(68.0, 98.0), nullable=False),
        "connector_count": Column(int, checks=Check.ge(1), nullable=False),
        "charger_rating_kw": Column(
            float,
            checks=[Check.gt(0.0), Check.le(1000.0)],
            nullable=True,
        ),
        "connector_rating_kw": Column(
            float,
            checks=[Check.gt(0.0), Check.le(1000.0)],
            nullable=True,
        ),
    },
    strict=False,
)


@dataclass(frozen=True)
class ValidationResult:
    batch_id: uuid.UUID
    rows_in: int
    valid_count: int
    warning_count: int
    quarantined_count: int
    quarantine_by_reason: dict[str, int]


def _check_row_rules(row: dict[str, Any]) -> tuple[str | None, str | None, list[str]]:
    """Return (reject_reason_code, reject_reason_detail, warning_codes)."""
    coord_note = str(row.get("coord_notes") or "")
    lat = row.get("latitude")
    lon = row.get("longitude")

    if coord_note == "non_numeric_coords":
        return "COORDS_NON_NUMERIC", "Non-numeric latitude or longitude", []
    if coord_note == "non_finite_coords":
        return "COORDS_NON_FINITE", "Non-finite coordinate value", []
    if coord_note == "missing_coords" or lat is None or lon is None:
        return "COORDS_MISSING", "Missing latitude or longitude", []
    if coord_note == "zero_coords":
        return "COORDS_ZERO", f"Zero coordinate ({lat}, {lon})", []
    if coord_note == "lat_equals_lon":
        return "COORDS_LAT_EQUALS_LON", f"Corrupted lat == lon ({lat}, {lon})", []
    if coord_note == "outside_india_bbox" or not (
        6.0 <= float(lat) <= 38.0 and 68.0 <= float(lon) <= 98.0
    ):
        return "COORDS_OUTSIDE_INDIA_BBOX", f"Coordinates outside India bbox ({lat}, {lon})", []
    if coord_note.startswith("outside_india_polygon:"):
        return (
            "COORDS_OUTSIDE_INDIA_POLYGON",
            f"Coordinates outside India state polygons ({coord_note})",
            [],
        )

    stated_sid = row.get("stated_state_id")
    poly_sid = row.get("poly_state_id")
    if stated_sid and poly_sid and str(stated_sid) != str(poly_sid):
        return (
            "STATE_POLYGON_MISMATCH",
            f"Stated state '{row.get('state_raw')}' ({stated_sid}) disagrees with point polygon ({poly_sid})",
            [],
        )

    op_canon = str(row.get("operator_canonical") or "").strip()
    if not op_canon:
        return "MISSING_OPERATOR", "CPO / operator name is missing", []

    chg_kw = row.get("charger_rating_kw")
    if chg_kw is not None and (float(chg_kw) <= 0.0 or float(chg_kw) > 1000.0):
        return "INVALID_CHARGER_RATING", f"Charger rating {chg_kw} kW out of (0, 1000]", []

    con_kw = row.get("connector_rating_kw")
    if con_kw is not None and (float(con_kw) <= 0.0 or float(con_kw) > 1000.0):
        return "INVALID_CONNECTOR_RATING", f"Connector rating {con_kw} kW out of (0, 1000]", []

    con_cnt = row.get("connector_count")
    if con_cnt is None or int(con_cnt) <= 0:
        return "INVALID_CONNECTOR_COUNT", f"Connector count '{con_cnt}' must be > 0", []

    warnings: list[str] = []
    if not row.get("district_id"):
        warnings.append("MISSING_DISTRICT")
    if (
        not str(row.get("city_village") or "").strip()
        or not str(row.get("address_text") or "").strip()
    ):
        warnings.append("EMPTY_CITY_OR_LOCATION")
    if coord_note.startswith("coastal_border_tolerance:"):
        warnings.append("COASTAL_BORDER_TOLERANCE")

    return None, None, warnings


def validate_chargers_batch(
    batch_id: uuid.UUID,
    *,
    source_name: str = "chargers_csv",
    engine: Engine | None = None,
) -> ValidationResult:
    """Validate staging.stations_clean for batch_id via business rules + Pandera schema."""
    eng = engine or get_engine()

    with eng.connect() as conn:
        rows = (
            conn.execute(
                text(
                    """
                SELECT id, row_number, source_record_ref, cpo_name_raw, operator_canonical,
                       state_raw, stated_state_id, poly_state_id, state_id,
                       district_raw, district_id, city_village, address_text,
                       latitude, longitude, coord_notes,
                       connector_type, charger_rating_kw, connector_rating_kw, connector_count,
                       raw_text_charger_type, raw_text_charger_rating, raw_text_connector_rating
                FROM staging.stations_clean
                WHERE batch_id = :bid
                ORDER BY row_number;
                """
                ),
                {"bid": str(batch_id)},
            )
            .mappings()
            .all()
        )

    quarantine_records: list[dict[str, Any]] = []
    quarantine_ids: list[int] = []
    warning_updates: list[dict[str, Any]] = []
    valid_ids: list[int] = []
    passing_dicts: list[dict[str, Any]] = []
    reason_counts: Counter[str] = Counter()

    for r in rows:
        row_dict = dict(r)
        rej_code, rej_detail, warnings = _check_row_rules(row_dict)
        if rej_code is not None:
            reason_counts[rej_code] += 1
            quarantine_ids.append(int(row_dict["id"]))
            quarantine_records.append(
                {
                    "source_name": source_name,
                    "batch_id": str(batch_id),
                    "row_number": int(row_dict["row_number"]),
                    "reason_code": rej_code,
                    "reason_detail": rej_detail,
                    "payload": json.dumps(
                        {
                            "source_record_ref": row_dict["source_record_ref"],
                            "cpo_name_raw": row_dict["cpo_name_raw"],
                            "state_raw": row_dict["state_raw"],
                            "district_raw": row_dict["district_raw"],
                            "city_village": row_dict["city_village"],
                            "address_text": row_dict["address_text"],
                            "latitude": row_dict["latitude"],
                            "longitude": row_dict["longitude"],
                            "coord_notes": row_dict["coord_notes"],
                            "raw_text_charger_type": row_dict["raw_text_charger_type"],
                            "raw_text_charger_rating": row_dict["raw_text_charger_rating"],
                            "raw_text_connector_rating": row_dict["raw_text_connector_rating"],
                            "connector_count": row_dict["connector_count"],
                        }
                    ),
                }
            )
        else:
            passing_dicts.append(row_dict)
            if warnings:
                warning_updates.append(
                    {"id": int(row_dict["id"]), "warnings": json.dumps(warnings)}
                )
            else:
                valid_ids.append(int(row_dict["id"]))

    if passing_dicts:
        pass_df = pd.DataFrame(passing_dicts)
        pass_df["connector_count"] = pass_df["connector_count"].astype(int)
        VALID_CHARGER_SCHEMA.validate(pass_df, lazy=True)

    with eng.begin() as conn:
        conn.execute(
            text("DELETE FROM staging.quarantine WHERE batch_id = :bid AND source_name = :sname;"),
            {"bid": str(batch_id), "sname": source_name},
        )
        if quarantine_records:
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
                quarantine_records,
            )

        if quarantine_ids:
            conn.execute(
                text(
                    "UPDATE staging.stations_clean "
                    "SET validation_status = 'quarantined', validation_warnings = '[]'::jsonb "
                    "WHERE id = ANY(:ids);"
                ),
                {"ids": quarantine_ids},
            )
        if valid_ids:
            conn.execute(
                text(
                    "UPDATE staging.stations_clean "
                    "SET validation_status = 'valid', validation_warnings = '[]'::jsonb "
                    "WHERE id = ANY(:ids);"
                ),
                {"ids": valid_ids},
            )
        if warning_updates:
            conn.execute(
                text(
                    "UPDATE staging.stations_clean "
                    "SET validation_status = 'warning', "
                    "    validation_warnings = CAST(:warnings AS jsonb) "
                    "WHERE id = :id;"
                ),
                warning_updates,
            )

    return ValidationResult(
        batch_id=batch_id,
        rows_in=len(rows),
        valid_count=len(valid_ids),
        warning_count=len(warning_updates),
        quarantined_count=len(quarantine_ids),
        quarantine_by_reason=dict(reason_counts),
    )
