"""Task 1: Idempotent raw extraction for VAHAN F1-F4 CSVs into raw.* tables."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from pipeline.extract.chargers import compute_file_sha256

F1_HEADERS: tuple[str, ...] = (
    "state",
    "rto_code",
    "rto_name",
    "y2014",
    "y2015",
    "y2016",
    "y2017",
    "y2018",
    "y2019",
    "y2020",
    "y2021",
    "y2022",
    "y2023",
    "y2024",
    "y2025",
    "y2026",
    "sum_2014_2026",
    "cumulative_total_bov",
    "as_of_date",
    "source_url",
)

F2_HEADERS: tuple[str, ...] = (
    "state",
    "rto_code",
    "rto_name",
    "two_wheeler",
    "three_wheeler",
    "four_wheeler",
    "bus",
    "others",
    "total_bov",
    "as_of_date",
    "source_url",
)

# Exact headers in ev_state_totals.csv -> safe SQL column names in raw.vahan_state_class
F3_COL_MAP: dict[str, str] = {
    "rank": "rank",
    "state": "state",
    "state_code": "state_code",
    "state_dropdown_label": "state_dropdown_label",
    "2-3N": "cls_2_3n",
    "2-3T": "cls_2_3t",
    "2WIC": "cls_2wic",
    "2WN": "cls_2wn",
    "2WT": "cls_2wt",
    "3WIC": "cls_3wic",
    "3WN": "cls_3wn",
    "3WT": "cls_3wt",
    "4WIC": "cls_4wic",
    "HGV": "cls_hgv",
    "HMV": "cls_hmv",
    "HPV": "cls_hpv",
    "LGV": "cls_lgv",
    "LMV": "cls_lmv",
    "LPV": "cls_lpv",
    "MGV": "cls_mgv",
    "MMV": "cls_mmv",
    "MPV": "cls_mpv",
    "OTH": "cls_oth",
    "total_bov": "total_bov",
    "extracted_at": "extracted_at",
    "report_title": "report_title",
    "source_url": "source_url",
}

F4_HEADERS: tuple[str, ...] = (
    "state",
    "rto_code",
    "rto_name",
    "district",
    "mapping_confidence",
    "notes",
)


@dataclass(frozen=True)
class VahanFileExtractResult:
    source_name: str
    raw_table: str
    batch_id: uuid.UUID
    file_path: Path
    file_hash: str
    row_count: int
    skipped: bool


def _extract_generic_csv(
    csv_path: Path,
    *,
    source_name: str,
    raw_table: str,
    col_map: dict[str, str],
    engine: Engine,
) -> VahanFileExtractResult:
    if not csv_path.exists():
        raise FileNotFoundError(f"VAHAN CSV not found: {csv_path}")

    file_hash = compute_file_sha256(csv_path)

    with engine.begin() as conn:
        existing = conn.execute(
            text(
                "SELECT batch_id, row_count, status "
                "FROM raw.ingest_batches "
                "WHERE source_name = :source_name AND file_hash = :file_hash;"
            ),
            {"source_name": source_name, "file_hash": file_hash},
        ).fetchone()

        if existing is not None and str(existing[2]) == "completed":
            return VahanFileExtractResult(
                source_name=source_name,
                raw_table=raw_table,
                batch_id=uuid.UUID(str(existing[0])),
                file_path=csv_path,
                file_hash=file_hash,
                row_count=int(existing[1]),
                skipped=True,
            )

        if existing is not None:
            old_bid = str(existing[0])
            conn.execute(text(f"DELETE FROM {raw_table} WHERE batch_id = :bid;"), {"bid": old_bid})
            conn.execute(
                text("DELETE FROM raw.ingest_batches WHERE batch_id = :bid;"),
                {"bid": old_bid},
            )

        df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
        missing = [c for c in col_map if c not in df.columns]
        if missing:
            raise ValueError(f"Missing expected columns in {csv_path.name}: {missing}")

        batch_id = uuid.uuid4()
        row_count = len(df)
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
                "row_count": row_count,
            },
        )

        if row_count > 0:
            sql_cols = list(col_map.values()) + [
                "source_file",
                "file_hash",
                "row_number",
                "batch_id",
            ]
            placeholders = ", ".join(f":{c}" for c in sql_cols)
            col_list_sql = ", ".join(sql_cols)
            insert_sql = text(f"INSERT INTO {raw_table} ({col_list_sql}) VALUES ({placeholders});")

            records: list[dict[str, object]] = []
            for idx, row in enumerate(df.itertuples(index=False), start=1):
                rdict = dict(zip(df.columns, row, strict=True))
                rec: dict[str, object] = {
                    sql_c: str(rdict[csv_c]) for csv_c, sql_c in col_map.items()
                }
                rec["source_file"] = str(csv_path)
                rec["file_hash"] = file_hash
                rec["row_number"] = idx
                rec["batch_id"] = str(batch_id)
                records.append(rec)

            for start in range(0, len(records), 5000):
                conn.execute(insert_sql, records[start : start + 5000])

        conn.execute(
            text(
                "UPDATE raw.ingest_batches "
                "SET status = 'completed', finished_at = now() "
                "WHERE batch_id = :bid;"
            ),
            {"bid": str(batch_id)},
        )

    return VahanFileExtractResult(
        source_name=source_name,
        raw_table=raw_table,
        batch_id=batch_id,
        file_path=csv_path,
        file_hash=file_hash,
        row_count=row_count,
        skipped=False,
    )


def extract_vahan_files(
    *,
    f1_path: Path,
    f2_path: Path,
    f3_path: Path,
    f4_path: Path,
    source_prefix: str = "vahan",
    engine: Engine | None = None,
) -> dict[str, VahanFileExtractResult]:
    """Extract all 4 VAHAN CSVs (F1..F4) idempotently into raw.vahan_* tables."""
    eng = engine or get_engine()
    return {
        "F1": _extract_generic_csv(
            f1_path,
            source_name=f"{source_prefix}_rto_yearly",
            raw_table="raw.vahan_rto_yearly",
            col_map={c: c for c in F1_HEADERS},
            engine=eng,
        ),
        "F2": _extract_generic_csv(
            f2_path,
            source_name=f"{source_prefix}_rto_master",
            raw_table="raw.vahan_rto_master",
            col_map={c: c for c in F2_HEADERS},
            engine=eng,
        ),
        "F3": _extract_generic_csv(
            f3_path,
            source_name=f"{source_prefix}_state_class",
            raw_table="raw.vahan_state_class",
            col_map=F3_COL_MAP,
            engine=eng,
        ),
        "F4": _extract_generic_csv(
            f4_path,
            source_name=f"{source_prefix}_rto_district_map",
            raw_table="raw.vahan_rto_district_map",
            col_map={c: c for c in F4_HEADERS},
            engine=eng,
        ),
    }
