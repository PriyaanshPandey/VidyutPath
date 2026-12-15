"""Idempotent raw extraction for all monthly IHMCL toll traffic CSVs into raw.ihmcl_traffic."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine
from pipeline.extract.chargers import compute_file_sha256

TRAFFIC_COL_MAP: dict[str, str] = {
    "plaza_name_report": "plaza_name_report",
    "plaza_name_source": "plaza_name_source",
    "latitude": "latitude",
    "longitude": "longitude",
    "piu": "piu",
    "ro": "ro",
    "car_jeep_cnt": "car_jeep_cnt",
    "car_jeep_amt": "car_jeep_amt",
    "lcv_cnt": "lcv_cnt",
    "lcv_amt": "lcv_amt",
    "bus_truck_cnt": "bus_truck_cnt",
    "bus_truck_amt": "bus_truck_amt",
    "3_axle_cnt": "three_axle_cnt",
    "3_axle_amt": "three_axle_amt",
    "4_6_axle_cnt": "four_six_axle_cnt",
    "4_6_axle_amt": "four_six_axle_amt",
    "osv_cnt": "osv_cnt",
    "osv_amt": "osv_amt",
    "total_cnt": "total_cnt",
    "total_amt": "total_amt",
    "reporting_month": "reporting_month",
    "match_method": "match_method",
}


@dataclass(frozen=True)
class TrafficFileExtractResult:
    source_name: str
    batch_id: uuid.UUID
    file_path: Path
    file_hash: str
    data_scope: str
    row_count: int
    skipped: bool


def _infer_data_scope(df: pd.DataFrame) -> str:
    has_car = (
        (df["car_jeep_cnt"].astype(str).str.strip() != "").any()
        if "car_jeep_cnt" in df.columns
        else False
    )
    return "FULL_TRAFFIC" if has_car else "ANNUAL_PASS"


def extract_traffic_csv(
    csv_path: Path,
    *,
    source_prefix: str = "ihmcl_traffic",
    engine: Engine | None = None,
) -> TrafficFileExtractResult:
    """Extract a single IHMCL monthly CSV into raw.ihmcl_traffic (idempotent on file_hash)."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Traffic CSV not found: {csv_path}")

    eng = engine or get_engine()
    file_hash = compute_file_sha256(csv_path)
    source_name = f"{source_prefix}:{csv_path.stem}"

    with eng.begin() as conn:
        existing = conn.execute(
            text(
                "SELECT batch_id, row_count, status "
                "FROM raw.ingest_batches "
                "WHERE source_name = :sname AND file_hash = :fhash;"
            ),
            {"sname": source_name, "fhash": file_hash},
        ).fetchone()

        if existing is not None and str(existing[2]) == "completed":
            scope_val = conn.execute(
                text("SELECT data_scope FROM raw.ihmcl_traffic WHERE batch_id = :bid LIMIT 1;"),
                {"bid": str(existing[0])},
            ).scalar_one_or_none()
            return TrafficFileExtractResult(
                source_name=source_name,
                batch_id=uuid.UUID(str(existing[0])),
                file_path=csv_path,
                file_hash=file_hash,
                data_scope=str(scope_val or "ANNUAL_PASS"),
                row_count=int(existing[1]),
                skipped=True,
            )

        if existing is not None:
            old_bid = str(existing[0])
            conn.execute(
                text("DELETE FROM raw.ihmcl_traffic WHERE batch_id = :bid;"), {"bid": old_bid}
            )
            conn.execute(
                text("DELETE FROM raw.ingest_batches WHERE batch_id = :bid;"), {"bid": old_bid}
            )

        df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
        missing = [c for c in TRAFFIC_COL_MAP if c not in df.columns]
        if missing:
            raise ValueError(f"Missing expected columns in {csv_path.name}: {missing}")

        data_scope = _infer_data_scope(df)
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
            sql_cols = list(TRAFFIC_COL_MAP.values()) + [
                "data_scope",
                "source_file",
                "file_hash",
                "row_number",
                "batch_id",
            ]
            placeholders = ", ".join(f":{c}" for c in sql_cols)
            insert_sql = text(
                f"INSERT INTO raw.ihmcl_traffic ({', '.join(sql_cols)}) VALUES ({placeholders});"
            )
            records: list[dict[str, object]] = []
            for idx, row in enumerate(df.itertuples(index=False), start=1):
                rdict = dict(zip(df.columns, row, strict=True))
                rec: dict[str, object] = {
                    sql_c: str(rdict[csv_c]) for csv_c, sql_c in TRAFFIC_COL_MAP.items()
                }
                rec["data_scope"] = data_scope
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

    return TrafficFileExtractResult(
        source_name=source_name,
        batch_id=batch_id,
        file_path=csv_path,
        file_hash=file_hash,
        data_scope=data_scope,
        row_count=row_count,
        skipped=False,
    )


def extract_traffic_directory(
    traffic_dir: Path,
    *,
    source_prefix: str = "ihmcl_traffic",
    engine: Engine | None = None,
) -> list[TrafficFileExtractResult]:
    """Extract all monthly IHMCL CSVs found in traffic_dir (sorted deterministically)."""
    eng = engine or get_engine()
    csv_files = sorted(traffic_dir.glob("*.csv"))
    if not csv_files:
        raise FileNotFoundError(f"No CSV files found in {traffic_dir}")
    return [extract_traffic_csv(p, source_prefix=source_prefix, engine=eng) for p in csv_files]
