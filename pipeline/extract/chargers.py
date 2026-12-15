"""Step 2: Idempotent extraction of raw chargers CSV into raw.chargers_csv."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine

EXPECTED_CHARGER_COLUMNS: tuple[str, ...] = (
    "CPO Name",
    "Govt/Private",
    "State",
    "District",
    "City/Village",
    "Location",
    "Latitude",
    "Longitude",
    "Types of Chargers Installed/ Connector",
    "Charger Rating",
    "Connector Rating",
    "No. of Connector",
)

RAW_COL_MAP: dict[str, str] = {
    "CPO Name": "cpo_name",
    "Govt/Private": "govt_private",
    "State": "state",
    "District": "district",
    "City/Village": "city_village",
    "Location": "location",
    "Latitude": "latitude",
    "Longitude": "longitude",
    "Types of Chargers Installed/ Connector": "types_of_chargers_installed_connector",
    "Charger Rating": "charger_rating",
    "Connector Rating": "connector_rating",
    "No. of Connector": "no_of_connector",
}


@dataclass(frozen=True)
class ExtractResult:
    batch_id: uuid.UUID
    source_name: str
    file_name: str
    file_hash: str
    row_count: int
    skipped: bool


def compute_file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file in 1 MiB chunks."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def extract_chargers_csv(
    csv_path: Path,
    *,
    source_name: str = "chargers_csv",
    mark_completed: bool = False,
    engine: Engine | None = None,
) -> ExtractResult:
    """Extract raw chargers CSV into raw.chargers_csv as TEXT, skipping if file_hash already completed."""
    if not csv_path.exists():
        raise FileNotFoundError(f"Chargers CSV not found: {csv_path}")

    eng = engine or get_engine()
    file_hash = compute_file_sha256(csv_path)

    with eng.begin() as conn:
        existing = conn.execute(
            text(
                "SELECT batch_id, row_count, status "
                "FROM raw.ingest_batches "
                "WHERE source_name = :source_name AND file_hash = :file_hash;"
            ),
            {"source_name": source_name, "file_hash": file_hash},
        ).fetchone()

        if existing is not None and str(existing[2]) == "completed":
            return ExtractResult(
                batch_id=uuid.UUID(str(existing[0])),
                source_name=source_name,
                file_name=csv_path.name,
                file_hash=file_hash,
                row_count=int(existing[1]),
                skipped=True,
            )

        # Clean up any prior failed/partial attempt for this exact file_hash
        if existing is not None:
            old_batch_id = str(existing[0])
            conn.execute(
                text("UPDATE core.pipeline_runs SET batch_id = NULL WHERE batch_id = :bid;"),
                {"bid": old_batch_id},
            )
            conn.execute(
                text("DELETE FROM staging.dedupe_audit WHERE batch_id = :bid;"),
                {"bid": old_batch_id},
            )
            conn.execute(
                text("DELETE FROM staging.stations_clean WHERE batch_id = :bid;"),
                {"bid": old_batch_id},
            )
            conn.execute(
                text("DELETE FROM staging.quarantine WHERE batch_id = :bid;"),
                {"bid": old_batch_id},
            )
            conn.execute(
                text("DELETE FROM raw.chargers_csv WHERE batch_id = :bid;"),
                {"bid": old_batch_id},
            )
            conn.execute(
                text("DELETE FROM raw.ingest_batches WHERE batch_id = :bid;"),
                {"bid": old_batch_id},
            )

        df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
        missing_cols = [c for c in EXPECTED_CHARGER_COLUMNS if c not in df.columns]
        if missing_cols:
            raise ValueError(f"Missing expected charger CSV columns: {missing_cols}")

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
            records: list[dict[str, object]] = []
            for idx, row in enumerate(df.itertuples(index=False), start=1):
                row_dict = dict(zip(df.columns, row, strict=True))
                rec: dict[str, object] = {
                    sql_col: str(row_dict[csv_col]) for csv_col, sql_col in RAW_COL_MAP.items()
                }
                rec["source_file"] = str(csv_path)
                rec["file_hash"] = file_hash
                rec["row_number"] = idx
                rec["batch_id"] = str(batch_id)
                records.append(rec)

            insert_sql = text(
                """
                INSERT INTO raw.chargers_csv (
                    cpo_name, govt_private, state, district, city_village, location,
                    latitude, longitude, types_of_chargers_installed_connector,
                    charger_rating, connector_rating, no_of_connector,
                    source_file, file_hash, row_number, batch_id
                )
                VALUES (
                    :cpo_name, :govt_private, :state, :district, :city_village, :location,
                    :latitude, :longitude, :types_of_chargers_installed_connector,
                    :charger_rating, :connector_rating, :no_of_connector,
                    :source_file, :file_hash, :row_number, :batch_id
                );
                """
            )
            chunk_size = 5000
            for start in range(0, len(records), chunk_size):
                conn.execute(insert_sql, records[start : start + chunk_size])

        if mark_completed:
            conn.execute(
                text(
                    "UPDATE raw.ingest_batches "
                    "SET status = 'completed', finished_at = now() "
                    "WHERE batch_id = :bid;"
                ),
                {"bid": str(batch_id)},
            )

    return ExtractResult(
        batch_id=batch_id,
        source_name=source_name,
        file_name=csv_path.name,
        file_hash=file_hash,
        row_count=row_count,
        skipped=False,
    )
