"""CLI entrypoint and orchestration for the URJA-X PostgreSQL/PostGIS data pipeline."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import structlog
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine, ping_db
from pipeline.dedupe.chargers import dedupe_chargers_batch
from pipeline.extract.chargers import (
    EXPECTED_CHARGER_COLUMNS,
    compute_file_sha256,
    extract_chargers_csv,
)
from pipeline.extract.traffic import extract_traffic_directory
from pipeline.extract.vahan import extract_vahan_files
from pipeline.load.boundaries import (
    import_approved_district_aliases,
    run_phase2_boundary_pipeline,
)
from pipeline.load.chargers import apply_missing_station_refresh, load_chargers_to_core
from pipeline.load.derived import (
    DEFAULT_CANDIDATES_PARQUET,
    DEFAULT_ELECTRICITY_CSV,
    DEFAULT_FORECASTS_PARQUET,
    DEFAULT_HISTORY_PARQUET,
    load_candidate_sites,
    load_forecasts,
    load_grid_assets,
)
from pipeline.load.traffic import load_traffic_to_core
from pipeline.load.vahan import load_vahan_to_core
from pipeline.locks import pipeline_advisory_lock, reconcile_stale_running_runs
from pipeline.quality.report import generate_data_quality_report
from pipeline.refresh.mvs import refresh_planner_materialized_views
from pipeline.sources import (
    load_source_registry,
    resolve_chargers_input,
    resolve_traffic_input_dir,
    resolve_vahan_input_dir,
)
from pipeline.transform.chargers import transform_chargers_batch
from pipeline.transform.traffic import transform_traffic_batches
from pipeline.transform.vahan import transform_vahan_to_staging
from pipeline.validate.chargers import validate_chargers_batch

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ChargerPipelineSummary:
    run_id: uuid.UUID
    batch_id: uuid.UUID
    status: str
    skipped: bool
    raw_rows_in: int
    staging_rows_out: int
    valid_rows: int
    warning_rows: int
    quarantined_rows: int
    stations_before_dedupe: int
    stations_after_dedupe: int
    merges_count: int
    charger_units_total: int
    stations_marked_missing: int
    quarantine_by_reason: dict[str, int]
    parse_notes_by_reason: dict[str, int]
    dry_run: bool = False


def _parse_since(raw: str | None) -> datetime | None:
    if not raw:
        return None
    dt = datetime.fromisoformat(raw.strip())
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


def _record_simple_pipeline_run(
    eng: Engine,
    *,
    run_id: uuid.UUID,
    pipeline_name: str,
    source_file: str,
    file_hash: str,
    status: str,
    dry_run: bool = False,
    since_date: datetime | None = None,
    raw_rows_in: int = 0,
    counts: dict[str, Any] | None = None,
    error: str | None = None,
    notes: str | None = None,
    batch_id: uuid.UUID | None = None,
) -> None:
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO core.pipeline_runs (
                    run_id, pipeline_name, batch_id, source_file, file_hash, status,
                    raw_rows_in, dry_run, since_date, counts, error, finished_at, notes
                )
                VALUES (
                    :run_id, :pipeline_name, :batch_id, :source_file, :file_hash, :status,
                    :raw_rows_in, :dry_run, :since_date, CAST(:counts AS jsonb), :error, now(), :notes
                )
                ON CONFLICT (run_id) DO UPDATE
                SET status = EXCLUDED.status,
                    counts = EXCLUDED.counts,
                    error = EXCLUDED.error,
                    finished_at = now(),
                    notes = EXCLUDED.notes;
                """
            ),
            {
                "run_id": str(run_id),
                "pipeline_name": pipeline_name,
                "batch_id": str(batch_id) if batch_id is not None else None,
                "source_file": source_file,
                "file_hash": file_hash,
                "status": status,
                "raw_rows_in": raw_rows_in,
                "dry_run": dry_run,
                "since_date": since_date,
                "counts": json.dumps(counts or {}, default=str),
                "error": error,
                "notes": notes,
            },
        )


def run_chargers_pipeline(
    csv_path: Path,
    *,
    source_name: str = "chargers_csv",
    mark_missing_from_source: bool = True,
    force_missing_check: bool = False,
    dry_run: bool = False,
    since: datetime | None = None,
    engine: Engine | None = None,
) -> ChargerPipelineSummary:
    """Execute extract -> transform -> validate -> dedupe -> load for a chargers CSV."""
    eng = engine or get_engine()
    run_id = uuid.uuid4()

    if not csv_path.exists():
        raise FileNotFoundError(f"Chargers CSV not found: {csv_path}")

    if since is not None:
        mtime = datetime.fromtimestamp(csv_path.stat().st_mtime, tz=UTC)
        if mtime < since:
            fhash = compute_file_sha256(csv_path)
            _record_simple_pipeline_run(
                eng,
                run_id=run_id,
                pipeline_name="chargers",
                source_file=str(csv_path),
                file_hash=fhash,
                status="skipped",
                dry_run=dry_run,
                since_date=since,
                notes=f"File mtime {mtime.isoformat()} older than --since {since.isoformat()}; skipped.",
            )
            return ChargerPipelineSummary(
                run_id=run_id,
                batch_id=uuid.UUID(int=0),
                status="skipped",
                skipped=True,
                raw_rows_in=0,
                staging_rows_out=0,
                valid_rows=0,
                warning_rows=0,
                quarantined_rows=0,
                stations_before_dedupe=0,
                stations_after_dedupe=0,
                merges_count=0,
                charger_units_total=0,
                stations_marked_missing=0,
                quarantine_by_reason={},
                parse_notes_by_reason={},
                dry_run=dry_run,
            )

    if dry_run:
        fhash = compute_file_sha256(csv_path)
        df_head = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
        missing_cols = [c for c in EXPECTED_CHARGER_COLUMNS if c not in df_head.columns]
        if missing_cols:
            raise ValueError(f"Dry-run schema validation failed; missing columns: {missing_cols}")
        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="chargers",
            source_file=str(csv_path),
            file_hash=fhash,
            status="completed",
            dry_run=True,
            since_date=since,
            raw_rows_in=len(df_head),
            counts={"dry_run_rows_validated": len(df_head), "source_name": source_name},
            notes="Dry run: CSV schema validated without mutating raw/staging/core tables.",
        )
        return ChargerPipelineSummary(
            run_id=run_id,
            batch_id=uuid.UUID(int=0),
            status="dry_run",
            skipped=False,
            raw_rows_in=len(df_head),
            staging_rows_out=0,
            valid_rows=0,
            warning_rows=0,
            quarantined_rows=0,
            stations_before_dedupe=0,
            stations_after_dedupe=0,
            merges_count=0,
            charger_units_total=0,
            stations_marked_missing=0,
            quarantine_by_reason={},
            parse_notes_by_reason={},
            dry_run=True,
        )

    ext = extract_chargers_csv(csv_path, source_name=source_name, engine=eng)
    log.info(
        "chargers.extract",
        batch_id=str(ext.batch_id),
        rows_in=ext.row_count,
        skipped=ext.skipped,
        file_hash=ext.file_hash[:12],
    )

    if ext.skipped:
        marked_on_skip = 0
        status_out = "skipped"
        notes_out = "Identical file_hash already completed; skipped."
        if force_missing_check and mark_missing_from_source:
            with eng.begin() as conn:
                seen_rows = conn.execute(
                    text(
                        """
                        SELECT DISTINCT station_id
                        FROM core.station_source_links
                        WHERE source = :src
                          AND source_record_ref LIKE :prefix;
                        """
                    ),
                    {"src": source_name, "prefix": f"{source_name}:{ext.file_hash[:12]}:%"},
                ).fetchall()
                seen_ids = [str(r[0]) for r in seen_rows]
                if seen_ids:
                    marked_on_skip = apply_missing_station_refresh(
                        conn,
                        seen_ids,
                        source_name=source_name,
                    )
                    status_out = "completed"
                    notes_out = (
                        "Identical file_hash already ingested; evaluated missing stations for "
                        f"refresh cycle (marked_missing={marked_on_skip})."
                    )

        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="chargers",
            batch_id=ext.batch_id,
            source_file=str(csv_path),
            file_hash=ext.file_hash,
            status=status_out,
            since_date=since,
            raw_rows_in=ext.row_count,
            counts={"stations_marked_missing": marked_on_skip, "skipped_extract": True},
            notes=notes_out,
        )
        return ChargerPipelineSummary(
            run_id=run_id,
            batch_id=ext.batch_id,
            status=status_out,
            skipped=(status_out == "skipped"),
            raw_rows_in=ext.row_count,
            staging_rows_out=0,
            valid_rows=0,
            warning_rows=0,
            quarantined_rows=0,
            stations_before_dedupe=0,
            stations_after_dedupe=0,
            merges_count=0,
            charger_units_total=0,
            stations_marked_missing=marked_on_skip,
            quarantine_by_reason={},
            parse_notes_by_reason={},
        )

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO core.pipeline_runs (
                    run_id, pipeline_name, batch_id, source_file, file_hash, status,
                    raw_rows_in, dry_run, since_date
                )
                VALUES (
                    :run_id, 'chargers', :batch_id, :source_file, :file_hash, 'running',
                    :raw_rows_in, false, :since_date
                );
                """
            ),
            {
                "run_id": str(run_id),
                "batch_id": str(ext.batch_id),
                "source_file": str(csv_path),
                "file_hash": ext.file_hash,
                "raw_rows_in": ext.row_count,
                "since_date": since,
            },
        )

    try:
        tx = transform_chargers_batch(ext.batch_id, source_name=source_name, engine=eng)
        log.info(
            "chargers.transform",
            rows_in=tx.rows_in,
            rows_out=tx.rows_out,
            swapped_coords=tx.swapped_coords,
            parse_notes=tx.parse_notes_by_reason,
        )

        val = validate_chargers_batch(ext.batch_id, source_name=source_name, engine=eng)
        log.info(
            "chargers.validate",
            rows_in=val.rows_in,
            valid=val.valid_count,
            warning=val.warning_count,
            quarantined=val.quarantined_count,
            reasons=val.quarantine_by_reason,
        )

        ded = dedupe_chargers_batch(ext.batch_id, source_name=source_name, engine=eng)
        log.info(
            "chargers.dedupe",
            stations_before=ded.stations_before,
            stations_after=ded.stations_after,
            merges=ded.merges_count,
            units_total=ded.charger_units_total,
        )

        ld = load_chargers_to_core(
            ded,
            source_name=source_name,
            mark_missing_from_source=mark_missing_from_source,
            engine=eng,
        )
        log.info(
            "chargers.load",
            stations_upserted=ld.stations_upserted,
            units_loaded=ld.units_loaded,
            source_links=ld.source_links_upserted,
            marked_missing=ld.stations_marked_missing,
        )

        counts_payload = {
            "raw_rows_in": ext.row_count,
            "staging_rows_out": tx.rows_out,
            "quarantined_rows": val.quarantined_count,
            "warning_rows": val.warning_count,
            "stations_before_dedupe": ded.stations_before,
            "stations_after_dedupe": ded.stations_after,
            "merges_count": ded.merges_count,
            "charger_units_total": ld.units_loaded,
            "stations_marked_missing": ld.stations_marked_missing,
        }

        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    UPDATE core.pipeline_runs
                    SET status = 'completed',
                        staging_rows_out = :staging_rows_out,
                        quarantined_rows = :quarantined_rows,
                        warning_rows = :warning_rows,
                        stations_before_dedupe = :stations_before_dedupe,
                        stations_after_dedupe = :stations_after_dedupe,
                        merges_count = :merges_count,
                        charger_units_total = :charger_units_total,
                        quarantine_by_reason = CAST(:quarantine_by_reason AS jsonb),
                        parse_notes_by_reason = CAST(:parse_notes_by_reason AS jsonb),
                        counts = CAST(:counts AS jsonb),
                        finished_at = now()
                    WHERE run_id = :run_id;
                    """
                ),
                {
                    "run_id": str(run_id),
                    "staging_rows_out": tx.rows_out,
                    "quarantined_rows": val.quarantined_count,
                    "warning_rows": val.warning_count,
                    "stations_before_dedupe": ded.stations_before,
                    "stations_after_dedupe": ded.stations_after,
                    "merges_count": ded.merges_count,
                    "charger_units_total": ld.units_loaded,
                    "quarantine_by_reason": json.dumps(val.quarantine_by_reason),
                    "parse_notes_by_reason": json.dumps(tx.parse_notes_by_reason),
                    "counts": json.dumps(counts_payload),
                },
            )
            conn.execute(
                text(
                    "UPDATE raw.ingest_batches SET status = 'completed', finished_at = now() "
                    "WHERE batch_id = :bid;"
                ),
                {"bid": str(ext.batch_id)},
            )
    except Exception as exc:
        with eng.begin() as conn:
            conn.execute(
                text(
                    "UPDATE core.pipeline_runs "
                    "SET status = 'failed', finished_at = now(), error = :err, notes = :err "
                    "WHERE run_id = :run_id;"
                ),
                {"run_id": str(run_id), "err": str(exc)},
            )
            conn.execute(
                text(
                    "UPDATE raw.ingest_batches SET status = 'failed', finished_at = now() "
                    "WHERE batch_id = :bid AND status = 'running';"
                ),
                {"bid": str(ext.batch_id)},
            )
        raise

    return ChargerPipelineSummary(
        run_id=run_id,
        batch_id=ext.batch_id,
        status="completed",
        skipped=False,
        raw_rows_in=ext.row_count,
        staging_rows_out=tx.rows_out,
        valid_rows=val.valid_count,
        warning_rows=val.warning_count,
        quarantined_rows=val.quarantined_count,
        stations_before_dedupe=ded.stations_before,
        stations_after_dedupe=ded.stations_after,
        merges_count=ded.merges_count,
        charger_units_total=ld.units_loaded,
        stations_marked_missing=ld.stations_marked_missing,
        quarantine_by_reason=val.quarantine_by_reason,
        parse_notes_by_reason=tx.parse_notes_by_reason,
    )


def run_vahan_pipeline(
    *,
    f1_path: Path,
    f2_path: Path,
    f3_path: Path,
    f4_path: Path,
    source_prefix: str = "vahan",
    dry_run: bool = False,
    since: datetime | None = None,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Run extract -> transform -> load -> reconciliation for VAHAN F1-F4 CSVs."""
    eng = engine or get_engine()
    run_id = uuid.uuid4()
    paths = (f1_path, f2_path, f3_path, f4_path)

    for p in paths:
        if not p.exists():
            raise FileNotFoundError(f"VAHAN input file not found: {p}")

    if since is not None:
        latest_mtime = max(datetime.fromtimestamp(p.stat().st_mtime, tz=UTC) for p in paths)
        if latest_mtime < since:
            fhash = compute_file_sha256(f2_path)
            _record_simple_pipeline_run(
                eng,
                run_id=run_id,
                pipeline_name="ev",
                source_file=str(f2_path.parent),
                file_hash=fhash,
                status="skipped",
                dry_run=dry_run,
                since_date=since,
                notes=f"All VAHAN files older than --since {since.isoformat()}; skipped.",
            )
            return {
                "run_id": str(run_id),
                "status": "skipped",
                "skipped": True,
                "reason": "older_than_since",
            }

    if dry_run:
        row_counts = {p.name: len(pd.read_csv(p, dtype=str, keep_default_na=False)) for p in paths}
        fhash = compute_file_sha256(f2_path)
        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="ev",
            source_file=str(f2_path.parent),
            file_hash=fhash,
            status="completed",
            dry_run=True,
            since_date=since,
            raw_rows_in=sum(row_counts.values()),
            counts=row_counts,
            notes="Dry run: VAHAN F1-F4 files readable & row-counted without DB writes.",
        )
        return {
            "run_id": str(run_id),
            "status": "dry_run",
            "skipped": False,
            "dry_run": True,
            "file_rows": row_counts,
        }

    extracts = extract_vahan_files(
        f1_path=f1_path,
        f2_path=f2_path,
        f3_path=f3_path,
        f4_path=f4_path,
        source_prefix=source_prefix,
        engine=eng,
    )
    all_skipped = all(e.skipped for e in extracts.values())
    raw_rows_in = sum(e.row_count for e in extracts.values())

    if all_skipped:
        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="ev",
            batch_id=extracts["F2"].batch_id,
            source_file=str(f2_path.parent),
            file_hash=extracts["F2"].file_hash,
            status="skipped",
            since_date=since,
            raw_rows_in=raw_rows_in,
            counts={"raw_rows_in": raw_rows_in},
            notes="All 4 VAHAN file hashes already completed; skipped.",
        )
        return {
            "run_id": str(run_id),
            "status": "skipped",
            "skipped": True,
            "raw_rows_in": raw_rows_in,
        }

    try:
        tx = transform_vahan_to_staging(extracts, engine=eng)
        ld, recon = load_vahan_to_core(extracts, engine=eng)
    except Exception as exc:
        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="ev",
            batch_id=extracts["F2"].batch_id,
            source_file=str(f2_path.parent),
            file_hash=extracts["F2"].file_hash,
            status="failed",
            since_date=since,
            raw_rows_in=raw_rows_in,
            error=str(exc),
            notes=f"VAHAN pipeline failed: {exc}",
        )
        raise

    staging_out = tx.yearly_rows + tx.master_rows + tx.state_class_rows + tx.rto_map_rows
    summary = {
        "run_id": str(run_id),
        "status": "completed",
        "skipped": False,
        "raw_rows_in": raw_rows_in,
        "staging_yearly": tx.yearly_rows,
        "staging_master": tx.master_rows,
        "staging_state_class": tx.state_class_rows,
        "staging_rto_map": tx.rto_map_rows,
        "quarantined_rows": tx.quarantined_rows,
        "rtos_total": ld.rtos_total,
        "rtos_mapped_to_district": ld.rtos_mapped_to_district,
        "rtos_unmapped_null": ld.rtos_unmapped_null,
        "rtos_by_confidence": ld.rtos_by_confidence,
        "yearly_rows_loaded": ld.yearly_rows_loaded,
        "category_rows_loaded": ld.category_rows_loaded,
        "state_class_rows_loaded": ld.state_class_rows_loaded,
        "reconciliation_run_id": str(ld.reconciliation_run_id),
        "reconciliation_md": str(ld.reconciliation_md_path),
        "worst_10_gaps": recon["check_3_state_totals_f1_f2_vs_f3"]["worst_10_gaps"],
    }

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO core.pipeline_runs (
                    run_id, pipeline_name, batch_id, source_file, file_hash, status,
                    raw_rows_in, staging_rows_out, quarantined_rows, since_date, counts,
                    finished_at, notes
                )
                VALUES (
                    :run_id, 'ev', :batch_id, :source_file, :file_hash, 'completed',
                    :raw_rows_in, :staging_rows_out, :quarantined_rows, :since_date,
                    CAST(:counts AS jsonb), now(), :notes
                );
                """
            ),
            {
                "run_id": str(run_id),
                "batch_id": str(extracts["F2"].batch_id),
                "source_file": str(f2_path.parent),
                "file_hash": extracts["F2"].file_hash,
                "raw_rows_in": raw_rows_in,
                "staging_rows_out": staging_out,
                "quarantined_rows": tx.quarantined_rows,
                "since_date": since,
                "counts": json.dumps(
                    {
                        "rtos_total": ld.rtos_total,
                        "yearly_rows_loaded": ld.yearly_rows_loaded,
                        "category_rows_loaded": ld.category_rows_loaded,
                        "state_class_rows_loaded": ld.state_class_rows_loaded,
                    }
                ),
                "notes": f"reconciliation_run_id={ld.reconciliation_run_id}",
            },
        )

    return summary


def run_traffic_pipeline(
    *,
    traffic_dir: Path,
    source_prefix: str = "ihmcl_traffic",
    dry_run: bool = False,
    since: datetime | None = None,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Run extract -> transform -> load for all monthly CSVs in traffic_dir."""
    eng = engine or get_engine()
    run_id = uuid.uuid4()
    csvs = sorted(traffic_dir.glob("*.csv")) if traffic_dir.exists() else []

    if since is not None and csvs:
        latest_mtime = max(datetime.fromtimestamp(p.stat().st_mtime, tz=UTC) for p in csvs)
        if latest_mtime < since:
            _record_simple_pipeline_run(
                eng,
                run_id=run_id,
                pipeline_name="traffic",
                source_file=str(traffic_dir),
                file_hash=f"since:{since.isoformat()}",
                status="skipped",
                dry_run=dry_run,
                since_date=since,
                notes=f"All traffic CSVs older than --since {since.isoformat()}; skipped.",
            )
            return {
                "run_id": str(run_id),
                "status": "skipped",
                "skipped": True,
                "files_count": len(csvs),
            }

    if dry_run:
        row_total = sum(len(pd.read_csv(p, dtype=str, keep_default_na=False)) for p in csvs)
        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="traffic",
            source_file=str(traffic_dir),
            file_hash="dry_run",
            status="completed",
            dry_run=True,
            since_date=since,
            raw_rows_in=row_total,
            counts={"files_count": len(csvs), "dry_run_rows": row_total},
            notes="Dry run: traffic CSVs readable without mutating raw/staging/core.",
        )
        return {
            "run_id": str(run_id),
            "status": "dry_run",
            "skipped": False,
            "dry_run": True,
            "files_count": len(csvs),
            "raw_rows_in": row_total,
        }

    extracts = extract_traffic_directory(traffic_dir, source_prefix=source_prefix, engine=eng)
    if not extracts:
        return {"run_id": str(run_id), "status": "skipped", "skipped": True, "files_count": 0}

    all_skipped = all(e.skipped for e in extracts)
    raw_rows_in = sum(e.row_count for e in extracts)
    rep_hash = extracts[-1].file_hash
    rep_batch = extracts[-1].batch_id

    if all_skipped:
        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="traffic",
            batch_id=rep_batch,
            source_file=str(traffic_dir),
            file_hash=rep_hash,
            status="skipped",
            since_date=since,
            raw_rows_in=raw_rows_in,
            counts={"files_count": len(extracts)},
            notes="All IHMCL monthly CSV file hashes already completed; skipped.",
        )
        return {
            "run_id": str(run_id),
            "status": "skipped",
            "skipped": True,
            "files_count": len(extracts),
            "raw_rows_in": raw_rows_in,
        }

    try:
        tx = transform_traffic_batches(extracts, engine=eng)
        ld = load_traffic_to_core(extracts, engine=eng)
    except Exception as exc:
        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="traffic",
            batch_id=rep_batch,
            source_file=str(traffic_dir),
            file_hash=rep_hash,
            status="failed",
            since_date=since,
            raw_rows_in=raw_rows_in,
            error=str(exc),
            notes=f"Traffic pipeline failed: {exc}",
        )
        raise

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO core.pipeline_runs (
                    run_id, pipeline_name, batch_id, source_file, file_hash, status,
                    raw_rows_in, staging_rows_out, quarantined_rows, since_date, counts,
                    finished_at, notes
                )
                VALUES (
                    :run_id, 'traffic', :batch_id, :source_file, :file_hash, 'completed',
                    :raw_rows_in, :staging_rows_out, :quarantined_rows, :since_date,
                    CAST(:counts AS jsonb), now(), :notes
                );
                """
            ),
            {
                "run_id": str(run_id),
                "batch_id": str(rep_batch),
                "source_file": str(traffic_dir),
                "file_hash": rep_hash,
                "raw_rows_in": raw_rows_in,
                "staging_rows_out": tx.rows_in,
                "quarantined_rows": tx.quarantined_rows,
                "since_date": since,
                "counts": json.dumps(
                    {
                        "plazas_upserted": ld.plazas_upserted,
                        "monthly_rows_upserted": ld.monthly_rows_upserted,
                    }
                ),
                "notes": (
                    f"files={len(extracts)}, plazas={ld.plazas_upserted}, "
                    f"monthly_rows={ld.monthly_rows_upserted}"
                ),
            },
        )

    return {
        "run_id": str(run_id),
        "status": "completed",
        "skipped": False,
        "files_count": len(extracts),
        "raw_rows_in": raw_rows_in,
        "staging_rows_out": tx.rows_in,
        "valid_rows": tx.valid_rows,
        "quarantined_rows": tx.quarantined_rows,
        "plazas_upserted": ld.plazas_upserted,
        "monthly_rows_upserted": ld.monthly_rows_upserted,
    }


def run_derived_pipeline(
    *,
    dry_run: bool = False,
    since: datetime | None = None,
    refresh_mvs: bool = True,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Load derived layers (candidate_sites, grid_assets, forecasts) and optionally refresh MVs."""
    eng = engine or get_engine()
    run_id = uuid.uuid4()
    derived_paths = (
        DEFAULT_CANDIDATES_PARQUET,
        DEFAULT_ELECTRICITY_CSV,
        DEFAULT_FORECASTS_PARQUET,
        DEFAULT_HISTORY_PARQUET,
    )

    if since is not None:
        latest_mtime = max(
            datetime.fromtimestamp(p.stat().st_mtime, tz=UTC) for p in derived_paths if p.exists()
        )
        if latest_mtime < since:
            _record_simple_pipeline_run(
                eng,
                run_id=run_id,
                pipeline_name="derived",
                source_file="derived_layers",
                file_hash=f"since:{since.isoformat()}",
                status="skipped",
                dry_run=dry_run,
                since_date=since,
                notes=f"All derived artifacts older than --since {since.isoformat()}; skipped.",
            )
            return {
                "run_id": str(run_id),
                "status": "skipped",
                "skipped": True,
                "reason": "older_than_since",
            }

    if dry_run:
        exists_map = {p.name: p.exists() for p in derived_paths}
        missing = [k for k, ok in exists_map.items() if not ok]
        if missing:
            raise FileNotFoundError(f"Dry run missing derived files: {missing}")
        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="derived",
            source_file="derived_layers",
            file_hash="dry_run",
            status="completed",
            dry_run=True,
            since_date=since,
            counts=exists_map,
            notes="Dry run: derived artifact files verified on disk without mutating core tables.",
        )
        return {
            "run_id": str(run_id),
            "status": "dry_run",
            "dry_run": True,
            "files_verified": exists_map,
        }

    with eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO core.pipeline_runs (
                    run_id, pipeline_name, batch_id, source_file, file_hash, status,
                    dry_run, since_date
                )
                VALUES (
                    :run_id, 'derived', NULL, 'derived_layers', 'derived_bundle', 'running',
                    false, :since_date
                );
                """
            ),
            {"run_id": str(run_id), "since_date": since},
        )

    try:
        csum = load_candidate_sites(engine=eng)
        gsum = load_grid_assets(engine=eng)
        fsum = load_forecasts(engine=eng)
        mvsum = refresh_planner_materialized_views(eng) if refresh_mvs else {}
    except Exception as exc:
        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="derived",
            source_file="derived_layers",
            file_hash="derived_bundle",
            status="failed",
            since_date=since,
            error=str(exc),
            notes=f"Derived pipeline failed: {exc}",
        )
        raise

    out = {
        "run_id": str(run_id),
        "status": "completed",
        "candidate_sites": csum.__dict__,
        "grid_assets": gsum.__dict__,
        "forecasts": fsum.__dict__,
        "materialized_views": mvsum,
    }
    _record_simple_pipeline_run(
        eng,
        run_id=run_id,
        pipeline_name="derived",
        source_file="derived_layers",
        file_hash="derived_bundle",
        status="completed",
        since_date=since,
        raw_rows_in=csum.source_rows + gsum.filtered_asset_rows + fsum.forecasts_source_rows,
        counts=out,
        notes="Loaded candidate_sites, grid_assets, forecasts.",
    )
    return out


def run_all_pipeline(
    *,
    dry_run: bool = False,
    since: datetime | None = None,
    force_missing_check: bool = False,
    engine: Engine | None = None,
    _lock_held: bool = False,
) -> dict[str, Any]:
    """Orchestrate chargers -> ev -> traffic -> derived -> refresh-mvs -> data quality report safely under an advisory lock."""
    eng = engine or get_engine()

    def _execute_unlocked() -> dict[str, Any]:
        reconcile = reconcile_stale_running_runs(eng)
        run_id = uuid.uuid4()
        registry = load_source_registry()

        chargers_path, chargers_origin = resolve_chargers_input(registry, since=since)
        vahan_dir, vahan_origin = resolve_vahan_input_dir(registry, since=since)
        traffic_dir, traffic_origin = resolve_traffic_input_dir(registry, since=since)

        _record_simple_pipeline_run(
            eng,
            run_id=run_id,
            pipeline_name="all",
            source_file="pipeline/sources.yaml",
            file_hash="orchestrator",
            status="running",
            dry_run=dry_run,
            since_date=since,
            counts={"stale_reconciled": reconcile},
            notes="Full URJA-X pipeline orchestration started.",
        )

        results: dict[str, Any] = {
            "run_id": str(run_id),
            "status": "dry_run" if dry_run else "completed",
            "dry_run": dry_run,
            "since": since.isoformat() if since else None,
            "stale_reconciled": reconcile,
            "origins": {
                "chargers": chargers_origin,
                "ev": vahan_origin,
                "traffic": traffic_origin,
            },
        }

        try:
            if chargers_path is not None:
                csum = run_chargers_pipeline(
                    chargers_path,
                    mark_missing_from_source=True,
                    force_missing_check=force_missing_check,
                    dry_run=dry_run,
                    since=since,
                    engine=eng,
                )
                results["chargers"] = csum.__dict__
            else:
                results["chargers"] = {"status": "skipped", "reason": chargers_origin}

            if vahan_dir is not None:
                results["ev"] = run_vahan_pipeline(
                    f1_path=vahan_dir / "ev_rto_bov_yearly.csv",
                    f2_path=vahan_dir / "ev_rto_bov_master.csv",
                    f3_path=vahan_dir / "ev_state_totals.csv",
                    f4_path=vahan_dir / "rto_district_mapping.csv",
                    dry_run=dry_run,
                    since=since,
                    engine=eng,
                )
            else:
                results["ev"] = {"status": "skipped", "reason": vahan_origin}

            if traffic_dir is not None:
                results["traffic"] = run_traffic_pipeline(
                    traffic_dir=traffic_dir,
                    dry_run=dry_run,
                    since=since,
                    engine=eng,
                )
            else:
                results["traffic"] = {"status": "skipped", "reason": traffic_origin}

            results["derived"] = run_derived_pipeline(
                dry_run=dry_run,
                since=since,
                refresh_mvs=False,
                engine=eng,
            )

            if not dry_run:
                results["materialized_views"] = refresh_planner_materialized_views(eng)
                dq = generate_data_quality_report(engine=eng)
                results["data_quality_report"] = {
                    "run_id": dq["run_id"],
                    "report_path": dq["report_path"],
                    "quarantine_total": dq["quarantine"]["total"],
                    "station_status": dq["station_status_and_changes"]["by_status"],
                }
            else:
                results["materialized_views"] = {"skipped": True, "reason": "dry_run"}
                results["data_quality_report"] = {"skipped": True, "reason": "dry_run"}

            _record_simple_pipeline_run(
                eng,
                run_id=run_id,
                pipeline_name="all",
                source_file="pipeline/sources.yaml",
                file_hash="orchestrator",
                status="completed",
                dry_run=dry_run,
                since_date=since,
                counts=results,
                notes="Full URJA-X pipeline orchestration finished.",
            )
            return results
        except Exception as exc:
            _record_simple_pipeline_run(
                eng,
                run_id=run_id,
                pipeline_name="all",
                source_file="pipeline/sources.yaml",
                file_hash="orchestrator",
                status="failed",
                dry_run=dry_run,
                since_date=since,
                error=str(exc),
                notes=f"Orchestration failed: {exc}",
            )
            raise

    if _lock_held:
        return _execute_unlocked()

    with pipeline_advisory_lock(engine=eng) as acquired:
        if not acquired:
            log.warning("pipeline.lock_busy", action="skipping_cleanly")
            return {
                "status": "skipped_locked",
                "reason": "Another pipeline run currently holds the PostgreSQL advisory lock.",
            }
        return _execute_unlocked()


def _print_summary(summary: ChargerPipelineSummary) -> None:
    print(
        json.dumps(
            {
                "run_id": str(summary.run_id),
                "batch_id": str(summary.batch_id),
                "status": summary.status,
                "skipped": summary.skipped,
                "dry_run": summary.dry_run,
                "raw_rows_in": summary.raw_rows_in,
                "staging_rows_out": summary.staging_rows_out,
                "valid_rows": summary.valid_rows,
                "warning_rows": summary.warning_rows,
                "quarantined_rows": summary.quarantined_rows,
                "stations_before_dedupe": summary.stations_before_dedupe,
                "stations_after_dedupe": summary.stations_after_dedupe,
                "merges_count": summary.merges_count,
                "charger_units_total": summary.charger_units_total,
                "stations_marked_missing": summary.stations_marked_missing,
                "quarantine_by_reason": summary.quarantine_by_reason,
                "parse_notes_by_reason": summary.parse_notes_by_reason,
            },
            indent=2,
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="URJA-X / VidyutPath data pipeline CLI")
    parser.add_argument(
        "--check-db", action="store_true", help="Verify PostGIS database connectivity."
    )
    parser.add_argument(
        "--load-boundaries",
        action="store_true",
        help="Run Phase 2 admin boundaries and name-alias pipeline.",
    )
    parser.add_argument(
        "--import-approved-aliases",
        action="store_true",
        help="Import reviewed district aliases from data_lake/reference/district_alias_approved.csv.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate inputs & record dry-run metadata without modifying staging/core tables.",
    )
    parser.add_argument(
        "--since",
        default=None,
        help="Only ingest sources modified on or after ISO date/timestamp (e.g. 2026-12-01).",
    )

    sub = parser.add_subparsers(dest="command")

    p_ch = sub.add_parser("chargers", help="Run the charger ETL pipeline on a raw CSV file.")
    p_ch.add_argument(
        "--file",
        default=None,
        help="Path to raw chargers CSV (default: newest in data_lake/inbox/chargers/ or EV-Charger/india_ev_charging_raw.csv).",
    )
    p_ch.add_argument("--source", default="chargers_csv", help="Logical source name.")
    p_ch.add_argument(
        "--no-mark-missing",
        action="store_true",
        help="Do not increment missed_refreshes for stations absent from this batch.",
    )
    p_ch.add_argument(
        "--force-missing-check",
        action="store_true",
        help="Evaluate missing stations even if identical file_hash was previously completed.",
    )
    p_ch.add_argument("--dry-run", action="store_true", help="Validate CSV without mutating DB.")
    p_ch.add_argument("--since", default=None, help="ISO date/timestamp filter.")

    for ev_cmd in ("ev", "vahan"):
        p_ev = sub.add_parser(
            ev_cmd, help="Run the VAHAN F1-F4 EV registration ETL & reconciliation pipeline."
        )
        p_ev.add_argument(
            "--dir",
            default=None,
            help="Directory containing F1-F4 CSVs (default: data_lake/inbox/vahan/ or EV-Population/vahan).",
        )
        p_ev.add_argument("--source-prefix", default="vahan", help="Batch source_name prefix.")
        p_ev.add_argument(
            "--dry-run", action="store_true", help="Validate files without mutating DB."
        )
        p_ev.add_argument("--since", default=None, help="ISO date/timestamp filter.")

    p_tr = sub.add_parser("traffic", help="Run the 12-month IHMCL traffic ETL pipeline.")
    p_tr.add_argument(
        "--dir",
        default=None,
        help="Directory containing monthly IHMCL CSVs (default: data_lake/inbox/traffic/ or Trafic data/ihmcl_monthly).",
    )
    p_tr.add_argument("--source-prefix", default="ihmcl_traffic", help="Batch source_name prefix.")
    p_tr.add_argument("--dry-run", action="store_true", help="Validate files without mutating DB.")
    p_tr.add_argument("--since", default=None, help="ISO date/timestamp filter.")

    p_der = sub.add_parser(
        "derived",
        help="Load Phase 5 derived layers (candidate_sites, grid_assets, forecasts) and refresh MVs.",
    )
    p_der.add_argument(
        "--dry-run", action="store_true", help="Verify derived files without mutating DB."
    )
    p_der.add_argument("--since", default=None, help="ISO date/timestamp filter.")

    sub.add_parser("refresh-mvs", help="Refresh planner materialized views in core.*.")
    sub.add_parser("dq-report", help="Generate latest JSON + core.data_quality_runs report.")

    p_all = sub.add_parser(
        "all",
        help="Run chargers, ev, traffic, derived, MV refresh, and data-quality report safely.",
    )
    p_all.add_argument(
        "--dry-run", action="store_true", help="Validate all sources without mutating DB."
    )
    p_all.add_argument("--since", default=None, help="ISO date/timestamp filter.")
    p_all.add_argument(
        "--force-missing-check",
        action="store_true",
        help="Evaluate missing chargers even if unchanged file_hash was already completed.",
    )

    args = parser.parse_args(argv)
    since_dt = _parse_since(getattr(args, "since", None))
    dry_run = bool(getattr(args, "dry_run", False))

    if args.check_db:
        version = ping_db()
        print(f"PostGIS connected: {version}")
        return 0

    if args.command is None and not args.load_boundaries and not args.import_approved_aliases:
        parser.print_help()
        return 0

    eng = get_engine()
    with pipeline_advisory_lock(engine=eng) as acquired:
        if not acquired:
            print(
                json.dumps(
                    {
                        "status": "skipped_locked",
                        "reason": "Another pipeline run currently holds the PostgreSQL advisory lock.",
                    },
                    indent=2,
                )
            )
            return 0

        reconcile_stale_running_runs(eng)

        if args.command == "all":
            all_res = run_all_pipeline(
                dry_run=dry_run,
                since=since_dt,
                force_missing_check=bool(args.force_missing_check),
                engine=eng,
                _lock_held=True,
            )
            print(json.dumps(all_res, indent=2, default=str))
            return 0

        if args.command == "derived":
            d_res = run_derived_pipeline(
                dry_run=dry_run, since=since_dt, refresh_mvs=True, engine=eng
            )
            if not dry_run:
                dq = generate_data_quality_report(engine=eng)
                d_res["data_quality_report_path"] = dq["report_path"]
            print(json.dumps(d_res, indent=2, default=str))
            return 0

        if args.command == "refresh-mvs":
            mv_res = refresh_planner_materialized_views(eng)
            print(json.dumps(mv_res, indent=2))
            return 0

        if args.command == "dq-report":
            dq = generate_data_quality_report(engine=eng)
            print(json.dumps({"run_id": dq["run_id"], "report_path": dq["report_path"]}, indent=2))
            return 0

        if args.command == "traffic":
            if args.dir:
                tdir = Path(args.dir)
            else:
                tdir_opt, _ = resolve_traffic_input_dir(since=since_dt)
                if tdir_opt is None:
                    print(json.dumps({"status": "skipped", "reason": "no_traffic_input"}, indent=2))
                    return 0
                tdir = tdir_opt
            tsum = run_traffic_pipeline(
                traffic_dir=tdir,
                source_prefix=args.source_prefix,
                dry_run=dry_run,
                since=since_dt,
                engine=eng,
            )
            if not dry_run and not tsum.get("skipped"):
                tsum["materialized_views"] = refresh_planner_materialized_views(eng)
                dq = generate_data_quality_report(engine=eng)
                tsum["data_quality_report_path"] = dq["report_path"]
            print(json.dumps(tsum, indent=2, default=str))
            return 0

        if args.command in ("ev", "vahan"):
            if args.dir:
                vdir = Path(args.dir)
            else:
                vdir_opt, _ = resolve_vahan_input_dir(since=since_dt)
                if vdir_opt is None:
                    print(json.dumps({"status": "skipped", "reason": "no_vahan_input"}, indent=2))
                    return 0
                vdir = vdir_opt
            vsum = run_vahan_pipeline(
                f1_path=vdir / "ev_rto_bov_yearly.csv",
                f2_path=vdir / "ev_rto_bov_master.csv",
                f3_path=vdir / "ev_state_totals.csv",
                f4_path=vdir / "rto_district_mapping.csv",
                source_prefix=args.source_prefix,
                dry_run=dry_run,
                since=since_dt,
                engine=eng,
            )
            if not dry_run and not vsum.get("skipped"):
                vsum["materialized_views"] = refresh_planner_materialized_views(eng)
                dq = generate_data_quality_report(engine=eng)
                vsum["data_quality_report_path"] = dq["report_path"]
            print(json.dumps(vsum, indent=2, default=str))
            return 0

        if args.command == "chargers":
            if args.file:
                cfile = Path(args.file)
            else:
                cfile_opt, _ = resolve_chargers_input(since=since_dt)
                if cfile_opt is None:
                    print(
                        json.dumps({"status": "skipped", "reason": "no_chargers_input"}, indent=2)
                    )
                    return 0
                cfile = cfile_opt
            summary = run_chargers_pipeline(
                cfile,
                source_name=args.source,
                mark_missing_from_source=not args.no_mark_missing,
                force_missing_check=bool(args.force_missing_check),
                dry_run=dry_run,
                since=since_dt,
                engine=eng,
            )
            if not dry_run and not summary.skipped:
                refresh_planner_materialized_views(eng)
                generate_data_quality_report(engine=eng)
            _print_summary(summary)
            return 0

        if args.load_boundaries:
            bsum = run_phase2_boundary_pipeline()
            print(
                f"Boundaries loaded: states={bsum.states_loaded} (invalid={bsum.invalid_state_geoms}), "
                f"districts={bsum.districts_loaded} (invalid={bsum.invalid_district_geoms}), "
                f"manual_state_aliases={bsum.manual_state_aliases}, "
                f"district_aliases_accepted={bsum.district_aliases_accepted}, "
                f"review_suggestions={bsum.district_aliases_review} -> {bsum.review_csv_path}"
            )
            return 0

        if args.import_approved_aliases:
            n = import_approved_district_aliases()
            print(f"Imported {n} approved district aliases.")
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
