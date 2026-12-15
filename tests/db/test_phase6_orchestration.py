"""Tests for Phase 6 orchestration, inactive detection, locking, crash recovery, DQ report, scheduler, and backups."""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import text

from db.connection import get_engine
from pipeline.backup import prune_rolling_backups
from pipeline.dedupe.chargers import deterministic_station_id
from pipeline.extract.chargers import EXPECTED_CHARGER_COLUMNS
from pipeline.locks import pipeline_advisory_lock, reconcile_stale_running_runs
from pipeline.quality.report import (
    generate_data_quality_report,
    get_latest_data_quality_report_path,
)
from pipeline.run import run_all_pipeline, run_chargers_pipeline
from pipeline.scheduler import build_scheduler
from pipeline.sources import load_source_registry, resolve_chargers_input


def _write_chargers_csv(path: Path, rows: list[list[str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(list(EXPECTED_CHARGER_COLUMNS))
        w.writerows(rows)


def _cleanup_phase6_source(src: str, extra_station_ids: list[str] | None = None) -> None:
    eng = get_engine()
    with eng.begin() as conn:
        sids = [
            str(r[0])
            for r in conn.execute(
                text("SELECT station_id FROM core.stations WHERE source = :s;"),
                {"s": src},
            ).fetchall()
        ]
        if extra_station_ids:
            sids = sorted(set(sids) | set(extra_station_ids))
        if sids:
            conn.execute(
                text("DELETE FROM core.charger_units WHERE station_id = ANY(:sids);"),
                {"sids": sids},
            )
            conn.execute(
                text("DELETE FROM core.station_source_links WHERE station_id = ANY(:sids);"),
                {"sids": sids},
            )
            conn.execute(
                text("DELETE FROM core.stations WHERE station_id = ANY(:sids);"),
                {"sids": sids},
            )
        conn.execute(
            text(
                "DELETE FROM staging.dedupe_audit WHERE batch_id IN (SELECT batch_id FROM raw.ingest_batches WHERE source_name = :s);"
            ),
            {"s": src},
        )
        conn.execute(text("DELETE FROM staging.stations_clean WHERE source_name = :s;"), {"s": src})
        conn.execute(text("DELETE FROM staging.quarantine WHERE source_name = :s;"), {"s": src})
        conn.execute(
            text(
                "DELETE FROM core.pipeline_runs WHERE source_file LIKE :pat OR file_hash LIKE 'test_p6%';"
            ),
            {"pat": f"%{src}%"},
        )
        conn.execute(
            text(
                "DELETE FROM raw.chargers_csv WHERE batch_id IN (SELECT batch_id FROM raw.ingest_batches WHERE source_name = :s);"
            ),
            {"s": src},
        )
        conn.execute(text("DELETE FROM raw.ingest_batches WHERE source_name = :s;"), {"s": src})


def test_inactive_station_thresholds_and_nodal_officer_exempt(tmp_path: Path) -> None:
    """Simulate 6 kept + 5 removed x3 -> potentially_inactive, x6 -> inactive, re-added -> active; nodal_officer stays exempt."""
    src = f"test_p6_inactive_{uuid.uuid4().hex[:8]}"
    nodal_sid = deterministic_station_id(19.12345, 72.81234, "NODAL TEST")
    eng = get_engine()

    base_stations = [
        (
            "Tata Power",
            "Private",
            "Maharashtra",
            "Mumbai Suburban",
            "Andheri",
            f"{src} Keep 1",
            "19.11000",
            "72.85000",
            "CCS-II",
            "60",
            "60",
            "2",
        ),
        (
            "Ather Grid",
            "Private",
            "Karnataka",
            "Bengaluru Urban",
            "Indiranagar",
            f"{src} Keep 2",
            "12.97800",
            "77.64000",
            "Type-II AC",
            "7.4",
            "7.4",
            "1",
        ),
        (
            "BESCOM",
            "Govt",
            "Karnataka",
            "Bengaluru Urban",
            "MG Road",
            f"{src} Remove 1",
            "12.97500",
            "77.60500",
            "CCS-II",
            "50",
            "50",
            "1",
        ),
        (
            "Statiq",
            "Private",
            "Delhi",
            "New Delhi",
            "CP",
            f"{src} Remove 2",
            "28.63000",
            "77.21700",
            "CCS-II",
            "60",
            "60",
            "2",
        ),
        (
            "Zeon",
            "Private",
            "Tamil Nadu",
            "Chennai",
            "Adyar",
            f"{src} Remove 3",
            "13.00600",
            "80.25700",
            "CCS-II",
            "50",
            "50",
            "1",
        ),
        (
            "Relux",
            "Private",
            "Tamil Nadu",
            "Coimbatore",
            "RS Puram",
            f"{src} Remove 4",
            "11.01000",
            "76.95000",
            "CCS-II",
            "60",
            "60",
            "1",
        ),
        (
            "ChargeZone",
            "Private",
            "Gujarat",
            "Ahmedabad",
            "SG Highway",
            f"{src} Remove 5",
            "23.04000",
            "72.51000",
            "CCS-II",
            "120",
            "120",
            "2",
        ),
    ]
    kept_rows = [list(r) for r in base_stations[:2]]
    all_rows = [list(r) for r in base_stations]
    removed_sids = [
        deterministic_station_id(float(r[6]), float(r[7]), r[0]) for r in base_stations[2:]
    ]

    try:
        # Insert an exempt nodal_officer station
        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO core.stations (
                        station_id, name, geom, source, status, missed_refreshes, geocode_quality
                    )
                    VALUES (
                        :sid, 'Nodal Exempt Station',
                        ST_SetSRID(ST_MakePoint(72.81234, 19.12345), 4326)::geography,
                        'nodal_officer', 'active', 0, 'exact'
                    )
                    ON CONFLICT (station_id) DO NOTHING;
                    """
                ),
                {"sid": nodal_sid},
            )

        # Initial load with all 7 source stations
        f_init = tmp_path / f"{src}_init.csv"
        _write_chargers_csv(f_init, all_rows)
        s0 = run_chargers_pipeline(f_init, source_name=src)
        assert s0.stations_after_dedupe == 7

        # Refreshes 1, 2, 3 with 5 stations removed
        for miss_num in (1, 2, 3):
            f_miss = tmp_path / f"{src}_miss_{miss_num}.csv"
            # Vary connector count slightly on Keep 2 after miss 1 so each batch is a new snapshot
            batch_rows = [list(kept_rows[0]), list(kept_rows[1])]
            batch_rows[1][11] = str(miss_num)
            _write_chargers_csv(f_miss, batch_rows)
            sm = run_chargers_pipeline(f_miss, source_name=src)
            assert sm.stations_marked_missing == 5

        with eng.connect() as conn:
            st_rows = conn.execute(
                text(
                    "SELECT station_id, status, missed_refreshes "
                    "FROM core.stations WHERE station_id = ANY(:sids);"
                ),
                {"sids": removed_sids},
            ).fetchall()
            assert len(st_rows) == 5  # NEVER deleted
            assert all(str(r[1]) == "potentially_inactive" and int(r[2]) == 3 for r in st_rows)

            nodal_row = conn.execute(
                text("SELECT status, missed_refreshes FROM core.stations WHERE station_id = :sid;"),
                {"sid": nodal_sid},
            ).one()
            assert nodal_row == ("active", 0)

        # Refreshes 4, 5, 6 (using force_missing_check=True on same reduced file!) -> >= 6 -> 'inactive'
        f_miss_same = tmp_path / f"{src}_miss_3.csv"
        for _ in (4, 5, 6):
            run_chargers_pipeline(f_miss_same, source_name=src, force_missing_check=True)

        with eng.connect() as conn:
            st_rows = conn.execute(
                text(
                    "SELECT station_id, status, missed_refreshes "
                    "FROM core.stations WHERE station_id = ANY(:sids);"
                ),
                {"sids": removed_sids},
            ).fetchall()
            assert len(st_rows) == 5
            assert all(str(r[1]) == "inactive" and int(r[2]) == 6 for r in st_rows)

        # Seen again -> resets cleanly to 'active' and missed_refreshes=0
        f_back = tmp_path / f"{src}_back.csv"
        back_rows = [list(r) for r in all_rows]
        back_rows[2][11] = "3"  # unique hash vs f_init
        _write_chargers_csv(f_back, back_rows)
        s_back = run_chargers_pipeline(f_back, source_name=src)
        assert s_back.stations_after_dedupe == 7

        with eng.connect() as conn:
            st_rows = conn.execute(
                text(
                    "SELECT status, missed_refreshes "
                    "FROM core.stations WHERE station_id = ANY(:sids);"
                ),
                {"sids": removed_sids},
            ).fetchall()
            assert all(str(r[0]) == "active" and int(r[1]) == 0 for r in st_rows)
    finally:
        _cleanup_phase6_source(src, extra_station_ids=[nodal_sid])


def test_mid_load_failure_rolls_back_and_recovers_cleanly(tmp_path: Path) -> None:
    """Kill/fail mid-load leaves zero partial core rows; retry finishes cleanly."""
    src = f"test_p6_crash_{uuid.uuid4().hex[:8]}"
    f_csv = tmp_path / f"{src}.csv"
    rows = [
        [
            "Tata Power",
            "Private",
            "Maharashtra",
            "Mumbai Suburban",
            "Andheri",
            f"{src} S1",
            "19.11500",
            "72.85500",
            "CCS-II",
            "60",
            "60",
            "2",
        ],
        [
            "Ather Grid",
            "Private",
            "Maharashtra",
            "Pune",
            "Shivajinagar",
            f"{src} S2",
            "18.53000",
            "73.84500",
            "Type-II AC",
            "7.4",
            "7.4",
            "1",
        ],
    ]
    _write_chargers_csv(f_csv, rows)
    eng = get_engine()

    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("Simulated SIGKILL / mid-load crash")

    try:
        with (
            patch("pipeline.run.load_chargers_to_core", side_effect=_boom),
            pytest.raises(RuntimeError, match="Simulated SIGKILL"),
        ):
            run_chargers_pipeline(f_csv, source_name=src)

        with eng.connect() as conn:
            core_cnt = conn.execute(
                text("SELECT COUNT(*) FROM core.stations WHERE source = :s;"),
                {"s": src},
            ).scalar_one()
            failed_runs = conn.execute(
                text(
                    "SELECT status, error FROM core.pipeline_runs "
                    "WHERE source_file LIKE :pat ORDER BY started_at DESC LIMIT 1;"
                ),
                {"pat": f"%{src}%"},
            ).one()
            # Also simulate dangling 'running' row cleanup as after OS SIGKILL
            conn.execute(text("SELECT 1;"))

        assert core_cnt == 0
        assert failed_runs[0] == "failed"
        assert "Simulated SIGKILL" in str(failed_runs[1])

        # Re-run cleanly without fault injection: DB reaches exact final state
        res_ok = run_chargers_pipeline(f_csv, source_name=src)
        assert res_ok.status == "completed"
        assert res_ok.stations_after_dedupe == 2

        with eng.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT COUNT(*) FROM core.stations WHERE source = :s;"),
                    {"s": src},
                ).scalar_one()
                == 2
            )

        # Verify stale 'running' reconciliation
        stale_rid = str(uuid.uuid4())
        with eng.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO core.pipeline_runs (run_id, pipeline_name, source_file, file_hash, status) "
                    "VALUES (:rid, 'all', 'test_p6_stale', 'test_p6_stale', 'running');"
                ),
                {"rid": stale_rid},
            )
        rec = reconcile_stale_running_runs(eng)
        assert rec["stale_pipeline_runs_failed"] >= 1
        with eng.connect() as conn:
            st = conn.execute(
                text("SELECT status FROM core.pipeline_runs WHERE run_id = :rid;"),
                {"rid": stale_rid},
            ).scalar_one()
            assert st == "failed"
    finally:
        with eng.begin() as conn:
            conn.execute(text("DELETE FROM core.pipeline_runs WHERE file_hash = 'test_p6_stale';"))
        _cleanup_phase6_source(src)


def test_advisory_lock_prevents_concurrent_runs() -> None:
    """Two simultaneous runs: second detects lock and exits cleanly (exit code 0)."""
    repo_root = Path(__file__).resolve().parents[2]
    eng = get_engine()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root)

    with pipeline_advisory_lock(engine=eng) as acquired:
        assert acquired is True
        proc = subprocess.run(
            [sys.executable, "-m", "pipeline.run", "all", "--dry-run"],
            cwd=str(repo_root),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0
        payload = json.loads(proc.stdout)
        assert payload["status"] == "skipped_locked"


def test_dry_run_and_since_do_not_mutate_core() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        st_before = int(conn.execute(text("SELECT COUNT(*) FROM core.stations;")).scalar_one())

    dry_res = run_all_pipeline(dry_run=True, engine=eng)
    assert dry_res["dry_run"] is True
    assert dry_res["chargers"]["status"] == "dry_run"

    future_since = datetime.now(UTC) + timedelta(days=7)
    since_res = run_all_pipeline(dry_run=False, since=future_since, engine=eng)
    assert since_res["chargers"]["status"] == "skipped"
    assert since_res["ev"]["status"] == "skipped"
    assert since_res["traffic"]["status"] == "skipped"

    with eng.connect() as conn:
        st_after = int(conn.execute(text("SELECT COUNT(*) FROM core.stations;")).scalar_one())
        assert st_after == st_before
        conn_clean = None
    with eng.begin() as conn:
        conn_clean = conn.execute(
            text("DELETE FROM core.pipeline_runs WHERE dry_run = true OR since_date > now();")
        )
        assert conn_clean.rowcount >= 2


def test_data_quality_report_written_to_db_and_file() -> None:
    report = generate_data_quality_report()
    assert "null_rates" in report
    assert "quarantine" in report
    assert "dedupe_merges" in report
    assert "station_status_and_changes" in report
    assert "freshness_per_source" in report
    assert "core_row_counts" in report

    repo_root = Path(__file__).resolve().parents[2]
    latest_path = get_latest_data_quality_report_path()
    assert latest_path is not None
    full_path = repo_root / latest_path
    assert full_path.exists()
    loaded = json.loads(full_path.read_text(encoding="utf-8"))
    assert loaded["run_id"] == report["run_id"]


def test_sources_registry_inbox_and_scheduler_and_backups(tmp_path: Path) -> None:
    reg = load_source_registry()
    assert reg["sources"]["chargers_public"]["type"] == "manual_upload"
    assert reg["sources"]["vahan_ev_registrations"]["type"] == "manual_upload"

    # Inbox pickup check (temporary inbox path override)
    inbox_dir = tmp_path / "chargers"
    inbox_dir.mkdir(parents=True)
    dropped = inbox_dir / "new_drop.csv"
    dropped.write_text("dummy", encoding="utf-8")
    custom_reg = json.loads(json.dumps(reg))
    custom_reg["sources"]["chargers_public"]["location"] = str(inbox_dir)
    chosen, origin = resolve_chargers_input(custom_reg)
    assert chosen == dropped
    assert origin == "manual_upload:inbox"

    # Scheduler builds weekly & monthly jobs from sources.yaml
    sched = build_scheduler()
    job_ids = {j.id for j in sched.get_jobs()}
    assert {"weekly_chargers_refresh", "monthly_ev_traffic_derived", "weekly_pg_backup"} <= job_ids

    # Rolling 7-copy backup pruning
    bdir = tmp_path / "backups"
    bdir.mkdir()
    created: list[Path] = []
    for idx in range(10):
        f = bdir / f"urjax_202612{idx:02d}_000000.dump"
        f.write_bytes(b"backup")
        os.utime(f, (1700000000 + idx * 60, 1700000000 + idx * 60))
        created.append(f)
    removed = prune_rolling_backups(bdir, keep=7)
    assert len(removed) == 3
    remaining = sorted(p.name for p in bdir.glob("*.dump"))
    assert len(remaining) == 7
    assert remaining[0] == "urjax_20261203_000000.dump"
    assert remaining[-1] == "urjax_20261209_000000.dump"
