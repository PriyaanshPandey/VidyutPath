"""APScheduler daemon reading schedules from pipeline/sources.yaml."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import structlog
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger

from db.connection import get_engine
from pipeline.backup import run_pg_backup
from pipeline.locks import pipeline_advisory_lock
from pipeline.quality.report import generate_data_quality_report
from pipeline.refresh.mvs import refresh_planner_materialized_views
from pipeline.run import (
    run_chargers_pipeline,
    run_derived_pipeline,
    run_traffic_pipeline,
    run_vahan_pipeline,
)
from pipeline.sources import (
    DEFAULT_SOURCES_YAML,
    load_source_registry,
    resolve_chargers_input,
    resolve_traffic_input_dir,
    resolve_vahan_input_dir,
)

log = structlog.get_logger(__name__)


def _job_weekly_chargers(registry_path: Path = DEFAULT_SOURCES_YAML) -> None:
    eng = get_engine()
    reg = load_source_registry(registry_path)
    cpath, origin = resolve_chargers_input(reg)
    if cpath is None:
        log.info("scheduler.weekly_chargers.no_input", origin=origin)
        return
    with pipeline_advisory_lock(engine=eng) as acquired:
        if not acquired:
            log.warning("scheduler.weekly_chargers.lock_busy")
            return
        res = run_chargers_pipeline(cpath, mark_missing_from_source=True, engine=eng)
        if not res.skipped:
            refresh_planner_materialized_views(eng)
            generate_data_quality_report(engine=eng)
        log.info(
            "scheduler.weekly_chargers.done", status=res.status, stations=res.stations_after_dedupe
        )


def _job_monthly_ev_traffic_derived(registry_path: Path = DEFAULT_SOURCES_YAML) -> None:
    eng = get_engine()
    reg = load_source_registry(registry_path)
    with pipeline_advisory_lock(engine=eng) as acquired:
        if not acquired:
            log.warning("scheduler.monthly_refresh.lock_busy")
            return
        vdir, _ = resolve_vahan_input_dir(reg)
        if vdir is not None:
            run_vahan_pipeline(
                f1_path=vdir / "ev_rto_bov_yearly.csv",
                f2_path=vdir / "ev_rto_bov_master.csv",
                f3_path=vdir / "ev_state_totals.csv",
                f4_path=vdir / "rto_district_mapping.csv",
                engine=eng,
            )
        tdir, _ = resolve_traffic_input_dir(reg)
        if tdir is not None:
            run_traffic_pipeline(traffic_dir=tdir, engine=eng)
        run_derived_pipeline(refresh_mvs=False, engine=eng)
        refresh_planner_materialized_views(eng)
        dq = generate_data_quality_report(engine=eng)
        log.info("scheduler.monthly_refresh.done", dq_report=dq["report_path"])


def _job_weekly_backup() -> None:
    try:
        res = run_pg_backup(keep=7)
        log.info("scheduler.weekly_backup.done", file=str(res.backup_file), kept=res.kept_count)
    except Exception as exc:
        log.error("scheduler.weekly_backup.failed", error=str(exc))


def build_scheduler(registry_path: Path = DEFAULT_SOURCES_YAML) -> BlockingScheduler:
    """Create configured APScheduler instance aligned to pipeline/sources.yaml crons."""
    reg = load_source_registry(registry_path)
    sources = reg["sources"]

    weekly_cron = str(sources["chargers_public"].get("cron", "0 2 * * 0"))
    monthly_cron = str(sources["vahan_ev_registrations"].get("cron", "0 3 1 * *"))

    scheduler = BlockingScheduler(timezone="UTC")
    scheduler.add_job(
        _job_weekly_chargers,
        trigger=CronTrigger.from_crontab(weekly_cron, timezone="UTC"),
        id="weekly_chargers_refresh",
        name="Weekly chargers refresh + MV & DQ report",
        kwargs={"registry_path": registry_path},
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _job_monthly_ev_traffic_derived,
        trigger=CronTrigger.from_crontab(monthly_cron, timezone="UTC"),
        id="monthly_ev_traffic_derived",
        name="Monthly EV/VAHAN + Traffic + Derived refresh",
        kwargs={"registry_path": registry_path},
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _job_weekly_backup,
        trigger=CronTrigger.from_crontab("30 2 * * 0", timezone="UTC"),
        id="weekly_pg_backup",
        name="Weekly rolling 7-copy pg_dump backup",
        max_instances=1,
        coalesce=True,
    )
    return scheduler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="URJA-X APScheduler pipeline daemon")
    parser.add_argument(
        "--list",
        action="store_true",
        help="List scheduled jobs from pipeline/sources.yaml and exit.",
    )
    args = parser.parse_args(argv)
    sched = build_scheduler()
    if args.list:
        jobs = [
            {
                "id": j.id,
                "name": j.name,
                "trigger": str(j.trigger),
            }
            for j in sched.get_jobs()
        ]
        print(json.dumps(jobs, indent=2))
        return 0
    log.info("scheduler.starting", jobs=[j.id for j in sched.get_jobs()])
    sched.start()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
