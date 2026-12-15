"""Tasks 2-5: Pure unpivot/transform helpers and staging loads for VAHAN F1-F4."""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from pipeline.extract.vahan import F3_COL_MAP, VahanFileExtractResult
from pipeline.transform.admin_resolver import resolve_state

YEAR_COL_RE = re.compile(r"^y(\d{4})$")

CATEGORY_COL_MAP: dict[str, str] = {
    "two_wheeler": "2W",
    "three_wheeler": "3W",
    "four_wheeler": "4W",
    "bus": "BUS",
    "others": "OTHER",
}

STATE_CLASS_CODES: tuple[str, ...] = tuple(
    k
    for k in F3_COL_MAP
    if k
    not in {
        "rank",
        "state",
        "state_code",
        "state_dropdown_label",
        "total_bov",
        "extracted_at",
        "report_title",
        "source_url",
    }
)


@dataclass(frozen=True)
class VahanTransformSummary:
    yearly_rows: int
    master_rows: int
    state_class_rows: int
    rto_map_rows: int
    quarantined_rows: int


def normalise_rto_code(raw_code: str | None, rto_name: str | None) -> str:
    """Normalise RTO code; assigns deterministic UNSPEC_* key when VAHAN omits rto_code."""
    code = str(raw_code or "").strip().upper()
    if code:
        return code
    slug = re.sub(r"[^A-Za-z0-9]+", "_", str(rto_name or "UNKNOWN").strip().upper()).strip("_")
    return f"UNSPEC_{slug or 'UNKNOWN'}"


def _parse_int(val: Any) -> int | None:
    s = str(val if val is not None else "").strip().replace(",", "")
    if not s:
        return None
    try:
        f = float(s)
        if not f.is_integer():
            return None
        return int(f)
    except ValueError:
        return None


def _parse_date(val: Any) -> date | None:
    s = str(val if val is not None else "").strip()
    if not s:
        return None
    # Handle timestamps like '2026-12-11 23:16:45 UTC+05:30' or '2026-12-11'
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if not m:
        return None
    try:
        return date.fromisoformat(m.group(1))
    except ValueError:
        return None


def unpivot_rto_yearly(
    df: pd.DataFrame,
    *,
    latest_year: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Unpivot y2014..y2026 columns into (valid_rows, bad_rows) with is_partial for latest year."""
    year_cols: list[tuple[str, int]] = []
    for col in df.columns:
        m = YEAR_COL_RE.match(str(col))
        if m:
            year_cols.append((str(col), int(m.group(1))))
    year_cols.sort(key=lambda x: x[1])
    if not year_cols:
        raise ValueError("No yYYYY columns found in rto_yearly dataframe")

    max_year = latest_year if latest_year is not None else max(y for _, y in year_cols)
    valid: list[dict[str, Any]] = []
    bad: list[dict[str, Any]] = []

    for row_idx, r in enumerate(df.to_dict(orient="records"), start=1):
        rnum = int(r.get("row_number") or row_idx)
        state_s = str(r.get("state") or "").strip()
        rto_name = str(r.get("rto_name") or "").strip()
        rto_code = normalise_rto_code(r.get("rto_code"), rto_name)
        as_of = _parse_date(r.get("as_of_date"))
        if not state_s or not rto_name:
            bad.append({"row_number": rnum, "reason": "MISSING_STATE_OR_RTO", "payload": r})
            continue

        for ycol, yr in year_cols:
            cnt = _parse_int(r.get(ycol))
            if cnt is None or cnt < 0:
                bad.append(
                    {
                        "row_number": rnum,
                        "reason": "INVALID_YEARLY_BOV_COUNT",
                        "detail": f"{ycol}={r.get(ycol)!r}",
                        "payload": r,
                    }
                )
                continue
            valid.append(
                {
                    "row_number": rnum,
                    "state_raw": state_s,
                    "rto_code": rto_code,
                    "rto_name": rto_name,
                    "year": yr,
                    "bov_count": cnt,
                    "as_of_date": as_of,
                    "is_partial": yr == max_year,
                }
            )
    return valid, bad


def unpivot_rto_master_categories(
    df: pd.DataFrame,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Unpivot F2 category columns into ('2W','3W','4W','BUS','OTHER') rows."""
    valid: list[dict[str, Any]] = []
    bad: list[dict[str, Any]] = []
    for row_idx, r in enumerate(df.to_dict(orient="records"), start=1):
        rnum = int(r.get("row_number") or row_idx)
        state_s = str(r.get("state") or "").strip()
        rto_name = str(r.get("rto_name") or "").strip()
        rto_code = normalise_rto_code(r.get("rto_code"), rto_name)
        as_of = _parse_date(r.get("as_of_date"))
        if not state_s or not rto_name:
            bad.append({"row_number": rnum, "reason": "MISSING_STATE_OR_RTO", "payload": r})
            continue

        for src_col, cat in CATEGORY_COL_MAP.items():
            cnt = _parse_int(r.get(src_col))
            if cnt is None or cnt < 0:
                bad.append(
                    {
                        "row_number": rnum,
                        "reason": "INVALID_CATEGORY_BOV_COUNT",
                        "detail": f"{src_col}={r.get(src_col)!r}",
                        "payload": r,
                    }
                )
                continue
            valid.append(
                {
                    "row_number": rnum,
                    "state_raw": state_s,
                    "rto_code": rto_code,
                    "rto_name": rto_name,
                    "category": cat,
                    "bov_count": cnt,
                    "as_of_date": as_of,
                }
            )
    return valid, bad


def unpivot_state_class(
    df: pd.DataFrame,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Safely unpivot F3 vehicle-class columns (including hyphenated '2-3N'/'2-3T') into rows."""
    valid: list[dict[str, Any]] = []
    bad: list[dict[str, Any]] = []

    # Support either original CSV headers ('2-3N') or raw SQL column names ('cls_2_3n')
    available_pairs: list[tuple[str, str]] = []
    for csv_code in STATE_CLASS_CODES:
        sql_col = F3_COL_MAP[csv_code]
        if csv_code in df.columns:
            available_pairs.append((csv_code, csv_code))
        elif sql_col in df.columns:
            available_pairs.append((sql_col, csv_code))

    if not available_pairs:
        raise ValueError("No vehicle class columns found in state_class dataframe")

    for row_idx, r in enumerate(df.to_dict(orient="records"), start=1):
        rnum = int(r.get("row_number") or row_idx)
        state_s = str(r.get("state") or "").strip()
        state_code = str(r.get("state_code") or "").strip().upper()
        as_of = _parse_date(r.get("extracted_at")) or _parse_date(r.get("as_of_date"))
        if not state_s:
            bad.append({"row_number": rnum, "reason": "MISSING_STATE", "payload": r})
            continue

        for col_key, class_code in available_pairs:
            cnt = _parse_int(r.get(col_key))
            if cnt is None or cnt < 0:
                bad.append(
                    {
                        "row_number": rnum,
                        "reason": "INVALID_STATE_CLASS_COUNT",
                        "detail": f"{class_code}={r.get(col_key)!r}",
                        "payload": r,
                    }
                )
                continue
            valid.append(
                {
                    "row_number": rnum,
                    "state_raw": state_s,
                    "state_code": state_code,
                    "vehicle_class_code": class_code,
                    "bov_count": cnt,
                    "as_of_date": as_of,
                }
            )
    return valid, bad


def _record_quarantine(
    conn: Any,
    *,
    source_name: str,
    batch_id: uuid.UUID,
    bad_rows: list[dict[str, Any]],
) -> int:
    conn.execute(
        text("DELETE FROM staging.quarantine WHERE batch_id = :bid AND source_name = :sname;"),
        {"bid": str(batch_id), "sname": source_name},
    )
    if not bad_rows:
        return 0
    payloads = [
        {
            "source_name": source_name,
            "batch_id": str(batch_id),
            "row_number": int(b["row_number"]),
            "reason_code": str(b["reason"]),
            "reason_detail": str(b.get("detail") or b["reason"]),
            "payload": json.dumps(b["payload"], default=str),
        }
        for b in bad_rows
    ]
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
        payloads,
    )
    return len(payloads)


def transform_vahan_to_staging(
    extracts: dict[str, VahanFileExtractResult],
    *,
    engine: Engine | None = None,
) -> VahanTransformSummary:
    """Transform F1-F4 raw.* tables into staging.vahan_* tables + staging.quarantine."""
    eng = engine or get_engine()
    quarantined_total = 0

    with eng.connect() as conn:
        f1_df = pd.read_sql(
            text("SELECT * FROM raw.vahan_rto_yearly WHERE batch_id = :bid ORDER BY row_number;"),
            conn,
            params={"bid": str(extracts["F1"].batch_id)},
        )
        f2_df = pd.read_sql(
            text("SELECT * FROM raw.vahan_rto_master WHERE batch_id = :bid ORDER BY row_number;"),
            conn,
            params={"bid": str(extracts["F2"].batch_id)},
        )
        f3_df = pd.read_sql(
            text("SELECT * FROM raw.vahan_state_class WHERE batch_id = :bid ORDER BY row_number;"),
            conn,
            params={"bid": str(extracts["F3"].batch_id)},
        )
        f4_df = pd.read_sql(
            text(
                "SELECT * FROM raw.vahan_rto_district_map WHERE batch_id = :bid ORDER BY row_number;"
            ),
            conn,
            params={"bid": str(extracts["F4"].batch_id)},
        )

    # Resolve unique state names once
    all_states = sorted(
        set(f1_df["state"].astype(str))
        | set(f2_df["state"].astype(str))
        | set(f3_df["state"].astype(str))
        | set(f4_df["state"].astype(str))
    )
    state_map = {s: resolve_state(s, engine=eng)[0] for s in all_states}

    # F1 -> staging.vahan_rto_yearly
    y_rows, y_bad = unpivot_rto_yearly(f1_df)
    y_valid_stg: list[dict[str, Any]] = []
    for r in y_rows:
        sid = state_map.get(r["state_raw"])
        if not sid:
            y_bad.append(
                {"row_number": r["row_number"], "reason": "UNRESOLVED_STATE", "payload": r}
            )
            continue
        y_valid_stg.append(
            {
                "batch_id": str(extracts["F1"].batch_id),
                "row_number": r["row_number"],
                "file_hash": extracts["F1"].file_hash,
                "state_norm": sid,
                "rto_code": r["rto_code"],
                "rto_name": r["rto_name"],
                "year": r["year"],
                "bov_count": r["bov_count"],
                "as_of_date": r["as_of_date"],
                "is_partial": r["is_partial"],
            }
        )

    # F2 -> staging.vahan_rto_master
    m_rows, m_bad = unpivot_rto_master_categories(f2_df)
    m_valid_stg: list[dict[str, Any]] = []
    for r in m_rows:
        sid = state_map.get(r["state_raw"])
        if not sid:
            m_bad.append(
                {"row_number": r["row_number"], "reason": "UNRESOLVED_STATE", "payload": r}
            )
            continue
        m_valid_stg.append(
            {
                "batch_id": str(extracts["F2"].batch_id),
                "row_number": r["row_number"],
                "file_hash": extracts["F2"].file_hash,
                "state_norm": sid,
                "rto_code": r["rto_code"],
                "rto_name": r["rto_name"],
                "category": r["category"],
                "bov_count": r["bov_count"],
                "as_of_date": r["as_of_date"],
            }
        )

    # F3 -> staging.vahan_state_class
    sc_rows, sc_bad = unpivot_state_class(f3_df)
    sc_valid_stg: list[dict[str, Any]] = []
    for r in sc_rows:
        sid = state_map.get(r["state_raw"])
        if not sid:
            sc_bad.append(
                {"row_number": r["row_number"], "reason": "UNRESOLVED_STATE", "payload": r}
            )
            continue
        sc_valid_stg.append(
            {
                "batch_id": str(extracts["F3"].batch_id),
                "row_number": r["row_number"],
                "file_hash": extracts["F3"].file_hash,
                "state_norm": sid,
                "state_code": r["state_code"],
                "vehicle_class_code": r["vehicle_class_code"],
                "bov_count": r["bov_count"],
                "as_of_date": r["as_of_date"],
            }
        )

    # F4 -> staging.vahan_rto_district_map
    map_valid_stg: list[dict[str, Any]] = []
    map_bad: list[dict[str, Any]] = []
    for r in f4_df.to_dict(orient="records"):
        rnum = int(r["row_number"])
        st_s = str(r["state"]).strip()
        sid = state_map.get(st_s)
        if not sid:
            map_bad.append({"row_number": rnum, "reason": "UNRESOLVED_STATE", "payload": r})
            continue
        conf = str(r["mapping_confidence"] or "").strip().lower() or "low"
        rto_name = str(r["rto_name"]).strip()
        rto_code = normalise_rto_code(str(r["rto_code"]), rto_name)
        dist_s = str(r["district"]).strip() or None
        status = "warning" if (conf == "low" or not dist_s) else "valid"
        map_valid_stg.append(
            {
                "batch_id": str(extracts["F4"].batch_id),
                "row_number": rnum,
                "file_hash": extracts["F4"].file_hash,
                "state_norm": sid,
                "rto_code": rto_code,
                "rto_name": rto_name,
                "district_norm": dist_s,
                "mapping_confidence": conf,
                "notes": str(r.get("notes") or "").strip(),
                "validation_status": status,
            }
        )

    with eng.begin() as conn:
        for table, bid in (
            ("staging.vahan_rto_yearly", extracts["F1"].batch_id),
            ("staging.vahan_rto_master", extracts["F2"].batch_id),
            ("staging.vahan_state_class", extracts["F3"].batch_id),
            ("staging.vahan_rto_district_map", extracts["F4"].batch_id),
        ):
            conn.execute(text(f"DELETE FROM {table} WHERE batch_id = :bid;"), {"bid": str(bid)})

        if y_valid_stg:
            sql_y = text(
                """
                INSERT INTO staging.vahan_rto_yearly (
                    batch_id, row_number, file_hash, state_norm, rto_code, rto_name,
                    year, bov_count, as_of_date, is_partial, validation_status
                )
                VALUES (
                    :batch_id, :row_number, :file_hash, :state_norm, :rto_code, :rto_name,
                    :year, :bov_count, :as_of_date, :is_partial, 'valid'
                );
                """
            )
            for s in range(0, len(y_valid_stg), 5000):
                conn.execute(sql_y, y_valid_stg[s : s + 5000])

        if m_valid_stg:
            sql_m = text(
                """
                INSERT INTO staging.vahan_rto_master (
                    batch_id, row_number, file_hash, state_norm, rto_code, rto_name,
                    category, bov_count, as_of_date, validation_status
                )
                VALUES (
                    :batch_id, :row_number, :file_hash, :state_norm, :rto_code, :rto_name,
                    :category, :bov_count, :as_of_date, 'valid'
                );
                """
            )
            for s in range(0, len(m_valid_stg), 5000):
                conn.execute(sql_m, m_valid_stg[s : s + 5000])

        if sc_valid_stg:
            sql_sc = text(
                """
                INSERT INTO staging.vahan_state_class (
                    batch_id, row_number, file_hash, state_norm, state_code,
                    vehicle_class_code, bov_count, as_of_date, validation_status
                )
                VALUES (
                    :batch_id, :row_number, :file_hash, :state_norm, :state_code,
                    :vehicle_class_code, :bov_count, :as_of_date, 'valid'
                );
                """
            )
            conn.execute(sql_sc, sc_valid_stg)

        if map_valid_stg:
            sql_map = text(
                """
                INSERT INTO staging.vahan_rto_district_map (
                    batch_id, row_number, file_hash, state_norm, rto_code, rto_name,
                    district_norm, mapping_confidence, notes, validation_status
                )
                VALUES (
                    :batch_id, :row_number, :file_hash, :state_norm, :rto_code, :rto_name,
                    :district_norm, :mapping_confidence, :notes, :validation_status
                );
                """
            )
            conn.execute(sql_map, map_valid_stg)

        quarantined_total += _record_quarantine(
            conn,
            source_name=extracts["F1"].source_name,
            batch_id=extracts["F1"].batch_id,
            bad_rows=y_bad,
        )
        quarantined_total += _record_quarantine(
            conn,
            source_name=extracts["F2"].source_name,
            batch_id=extracts["F2"].batch_id,
            bad_rows=m_bad,
        )
        quarantined_total += _record_quarantine(
            conn,
            source_name=extracts["F3"].source_name,
            batch_id=extracts["F3"].batch_id,
            bad_rows=sc_bad,
        )
        quarantined_total += _record_quarantine(
            conn,
            source_name=extracts["F4"].source_name,
            batch_id=extracts["F4"].batch_id,
            bad_rows=map_bad,
        )

    return VahanTransformSummary(
        yearly_rows=len(y_valid_stg),
        master_rows=len(m_valid_stg),
        state_class_rows=len(sc_valid_stg),
        rto_map_rows=len(map_valid_stg),
        quarantined_rows=quarantined_total,
    )
