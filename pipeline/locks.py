"""PostgreSQL advisory lock and stale-run reconciliation for safe pipeline orchestration."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import structlog
from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine

log = structlog.get_logger(__name__)

# Deterministic 64-bit signed advisory lock ID for URJA-X pipeline runs
GLOBAL_PIPELINE_LOCK_ID = 804721001


@contextmanager
def pipeline_advisory_lock(
    lock_id: int = GLOBAL_PIPELINE_LOCK_ID,
    *,
    engine: Engine | None = None,
) -> Iterator[bool]:
    """Acquire a session-level PostgreSQL advisory lock (`pg_try_advisory_lock`).

    Yields ``True`` if the lock was acquired, or ``False`` if another process
    already holds the lock (never blocks, never raises on contention). Always
    releases the lock on context exit (and PostgreSQL releases automatically if
    the process is killed mid-run).
    """
    eng = engine or get_engine()
    conn = eng.connect()
    acquired = False
    try:
        conn.execution_options(isolation_level="AUTOCOMMIT")
        acquired = bool(
            conn.execute(
                text("SELECT pg_try_advisory_lock(:lock_id);"),
                {"lock_id": lock_id},
            ).scalar_one()
        )
        yield acquired
    finally:
        if acquired:
            try:
                conn.execute(
                    text("SELECT pg_advisory_unlock(:lock_id);"),
                    {"lock_id": lock_id},
                )
            except Exception as exc:  # pragma: no cover - best effort on dropped conn
                log.warning("pipeline.lock.unlock_failed", error=str(exc))
        conn.close()


def reconcile_stale_running_runs(engine: Engine | None = None) -> dict[str, int]:
    """Mark leftover 'running' pipeline_runs / ingest_batches as 'failed' after lock acquisition.

    Safe ONLY when the caller already holds ``pipeline_advisory_lock``, guaranteeing
    no live pipeline worker owns those rows.
    """
    eng = engine or get_engine()
    with eng.begin() as conn:
        pr_res = conn.execute(
            text(
                """
                UPDATE core.pipeline_runs
                SET status = 'failed',
                    finished_at = now(),
                    error = COALESCE(error, 'Interrupted mid-run; marked failed on lock-guarded restart'),
                    notes = COALESCE(notes, 'Interrupted mid-run; cleaned up on restart')
                WHERE status = 'running';
                """
            )
        )
        ib_res = conn.execute(
            text(
                """
                UPDATE raw.ingest_batches
                SET status = 'failed',
                    finished_at = now()
                WHERE status = 'running';
                """
            )
        )
        return {
            "stale_pipeline_runs_failed": int(pr_res.rowcount or 0),
            "stale_ingest_batches_failed": int(ib_res.rowcount or 0),
        }
