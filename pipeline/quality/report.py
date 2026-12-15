"""Generate and persist comprehensive PostgreSQL + JSON data-quality reports."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_QUALITY_DIR = REPO_ROOT / "data" / "quality"
LATEST_REPORT_FILENAME = "latest_data_quality_report.json"


def generate_data_quality_report(
    *,
    engine: Engine | None = None,
    out_dir: Path = DEFAULT_QUALITY_DIR,
    write_to_db: bool = True,
) -> dict[str, Any]:
    """Compute data-quality metrics from Postgres, write JSON artifact, and insert into core.data_quality_runs."""
    eng = engine or get_engine()
    run_id = uuid.uuid4()
    generated_at = datetime.now(UTC)

    with eng.begin() as conn:
        # 1. Null rates across core tables
        st_nulls = (
            conn.execute(
                text(
                    """
                SELECT
                    COUNT(*)::BIGINT AS total,
                    COUNT(*) FILTER (WHERE operator_id IS NULL)::BIGINT AS null_operator,
                    COUNT(*) FILTER (WHERE address_text IS NULL OR btrim(address_text) = '')::BIGINT AS null_address,
                    COUNT(*) FILTER (WHERE city_village IS NULL OR btrim(city_village) = '')::BIGINT AS null_city,
                    COUNT(*) FILTER (WHERE district_id IS NULL)::BIGINT AS null_district,
                    COUNT(*) FILTER (WHERE state_id IS NULL)::BIGINT AS null_state
                FROM core.stations;
                """
                )
            )
            .mappings()
            .one()
        )
        st_tot = max(1, int(st_nulls["total"]))

        cu_nulls = (
            conn.execute(
                text(
                    """
                SELECT
                    COUNT(*)::BIGINT AS total,
                    COUNT(*) FILTER (WHERE connector_type IS NULL OR connector_type = 'UNKNOWN')::BIGINT AS missing_type,
                    COUNT(*) FILTER (WHERE charger_rating_kw IS NULL)::BIGINT AS null_charger_kw,
                    COUNT(*) FILTER (WHERE connector_rating_kw IS NULL)::BIGINT AS null_connector_kw
                FROM core.charger_units;
                """
                )
            )
            .mappings()
            .one()
        )
        cu_tot = max(1, int(cu_nulls["total"]))

        rto_nulls = (
            conn.execute(
                text(
                    """
                SELECT
                    COUNT(*)::BIGINT AS total,
                    COUNT(*) FILTER (WHERE district_id IS NULL)::BIGINT AS null_district
                FROM core.rto;
                """
                )
            )
            .mappings()
            .one()
        )
        rto_tot = max(1, int(rto_nulls["total"]))

        cand_nulls = (
            conn.execute(
                text(
                    """
                SELECT
                    COUNT(*)::BIGINT AS total,
                    COUNT(*) FILTER (WHERE district_id IS NULL)::BIGINT AS null_district,
                    COUNT(*) FILTER (WHERE grid_dist_m IS NULL)::BIGINT AS null_grid_dist,
                    COUNT(*) FILTER (WHERE traffic_proxy IS NULL)::BIGINT AS null_traffic,
                    COUNT(*) FILTER (WHERE pop_density_km2 IS NULL)::BIGINT AS null_pop,
                    COUNT(*) FILTER (WHERE ntl_radiance IS NULL)::BIGINT AS null_ntl
                FROM core.candidate_sites;
                """
                )
            )
            .mappings()
            .one()
        )
        cand_tot = max(1, int(cand_nulls["total"]))

        null_rates = {
            "core.stations": {
                "total_rows": int(st_nulls["total"]),
                "operator_id_pct": round(100.0 * int(st_nulls["null_operator"]) / st_tot, 2),
                "address_text_empty_pct": round(100.0 * int(st_nulls["null_address"]) / st_tot, 2),
                "city_village_empty_pct": round(100.0 * int(st_nulls["null_city"]) / st_tot, 2),
                "district_id_pct": round(100.0 * int(st_nulls["null_district"]) / st_tot, 2),
                "state_id_pct": round(100.0 * int(st_nulls["null_state"]) / st_tot, 2),
            },
            "core.charger_units": {
                "total_rows": int(cu_nulls["total"]),
                "connector_type_missing_or_unknown_pct": round(
                    100.0 * int(cu_nulls["missing_type"]) / cu_tot, 2
                ),
                "charger_rating_kw_pct": round(
                    100.0 * int(cu_nulls["null_charger_kw"]) / cu_tot, 2
                ),
                "connector_rating_kw_pct": round(
                    100.0 * int(cu_nulls["null_connector_kw"]) / cu_tot, 2
                ),
            },
            "core.rto": {
                "total_rows": int(rto_nulls["total"]),
                "district_id_null_pct": round(100.0 * int(rto_nulls["null_district"]) / rto_tot, 2),
            },
            "core.candidate_sites": {
                "total_rows": int(cand_nulls["total"]),
                "district_id_pct": round(100.0 * int(cand_nulls["null_district"]) / cand_tot, 2),
                "grid_dist_m_pct": round(100.0 * int(cand_nulls["null_grid_dist"]) / cand_tot, 2),
                "traffic_proxy_pct": round(100.0 * int(cand_nulls["null_traffic"]) / cand_tot, 2),
                "pop_density_km2_pct": round(100.0 * int(cand_nulls["null_pop"]) / cand_tot, 2),
                "ntl_radiance_pct": round(100.0 * int(cand_nulls["null_ntl"]) / cand_tot, 2),
            },
        }

        # 2. Quarantine counts by reason
        q_rows = conn.execute(
            text(
                """
                SELECT reason_code, COUNT(*)::BIGINT AS cnt
                FROM staging.quarantine
                GROUP BY reason_code
                ORDER BY cnt DESC, reason_code;
                """
            )
        ).fetchall()
        quarantine_by_reason = {str(r[0]): int(r[1]) for r in q_rows}
        quarantine_total = sum(quarantine_by_reason.values())

        # 3. Dedupe merges
        dedupe_agg = (
            conn.execute(
                text(
                    """
                SELECT
                    COUNT(*)::BIGINT AS clusters,
                    COALESCE(SUM(member_count - 1), 0)::BIGINT AS extra_rows_merged
                FROM staging.dedupe_audit;
                """
                )
            )
            .mappings()
            .one()
        )
        latest_charger_run = (
            conn.execute(
                text(
                    """
                SELECT run_id, status, started_at, finished_at, raw_rows_in,
                       stations_before_dedupe, stations_after_dedupe, merges_count,
                       charger_units_total, quarantined_rows
                FROM core.pipeline_runs
                WHERE pipeline_name = 'chargers' AND status IN ('completed', 'skipped')
                ORDER BY started_at DESC
                LIMIT 1;
                """
                )
            )
            .mappings()
            .fetchone()
        )

        dedupe_merges = {
            "total_audit_clusters": int(dedupe_agg["clusters"]),
            "total_extra_rows_merged": int(dedupe_agg["extra_rows_merged"]),
            "latest_charger_run": (
                {
                    "run_id": str(latest_charger_run["run_id"]),
                    "status": str(latest_charger_run["status"]),
                    "raw_rows_in": int(latest_charger_run["raw_rows_in"]),
                    "stations_before_dedupe": int(latest_charger_run["stations_before_dedupe"]),
                    "stations_after_dedupe": int(latest_charger_run["stations_after_dedupe"]),
                    "merges_count": int(latest_charger_run["merges_count"]),
                    "charger_units_total": int(latest_charger_run["charger_units_total"]),
                    "quarantined_rows": int(latest_charger_run["quarantined_rows"]),
                }
                if latest_charger_run is not None
                else None
            ),
        }

        # 4. Station status, new/changed/inactive counts, nodal officer exempt
        status_rows = conn.execute(
            text(
                """
                SELECT status, COUNT(*)::BIGINT AS cnt
                FROM core.stations
                GROUP BY status
                ORDER BY status;
                """
            )
        ).fetchall()
        by_status = {str(r[0]): int(r[1]) for r in status_rows}
        station_activity = (
            conn.execute(
                text(
                    """
                SELECT
                    COUNT(*) FILTER (WHERE missed_refreshes > 0)::BIGINT AS stations_with_missed_refreshes,
                    COUNT(*) FILTER (WHERE source = 'nodal_officer')::BIGINT AS nodal_officer_exempt_count,
                    COUNT(*) FILTER (
                        WHERE first_seen >= now() - INTERVAL '24 hours'
                    )::BIGINT AS new_stations_24h,
                    COUNT(*) FILTER (
                        WHERE last_seen >= now() - INTERVAL '24 hours'
                          AND first_seen < now() - INTERVAL '24 hours'
                    )::BIGINT AS updated_stations_24h
                FROM core.stations;
                """
                )
            )
            .mappings()
            .one()
        )

        station_counts = {
            "total_stations": sum(by_status.values()),
            "by_status": by_status,
            "potentially_inactive_count": by_status.get("potentially_inactive", 0),
            "inactive_count": by_status.get("inactive", 0),
            "stations_with_missed_refreshes": int(
                station_activity["stations_with_missed_refreshes"]
            ),
            "nodal_officer_exempt_count": int(station_activity["nodal_officer_exempt_count"]),
            "new_stations_24h": int(station_activity["new_stations_24h"]),
            "updated_stations_24h": int(station_activity["updated_stations_24h"]),
        }

        # 5. Freshness per source
        batch_rows = (
            conn.execute(
                text(
                    """
                SELECT DISTINCT ON (source_name)
                    source_name,
                    file_name,
                    row_count,
                    status,
                    finished_at,
                    ROUND(EXTRACT(EPOCH FROM (now() - COALESCE(finished_at, started_at))) / 3600.0, 2) AS age_hours
                FROM raw.ingest_batches
                WHERE status = 'completed'
                ORDER BY source_name, finished_at DESC NULLS LAST;
                """
                )
            )
            .mappings()
            .fetchall()
        )
        freshness_per_source = {
            str(r["source_name"]): {
                "file_name": str(r["file_name"]),
                "row_count": int(r["row_count"]),
                "last_completed_at": r["finished_at"].isoformat() if r["finished_at"] else None,
                "age_hours": float(r["age_hours"]) if r["age_hours"] is not None else None,
            }
            for r in batch_rows
        }

        # 6. Core table & MV row counts
        core_tables: dict[str, int] = {}
        for tbl in (
            "states",
            "districts",
            "operators",
            "stations",
            "charger_units",
            "rto",
            "ev_registrations_by_category",
            "candidate_sites",
            "grid_assets",
            "toll_plazas",
            "toll_traffic_monthly",
            "forecast_state",
            "forecast_state_monthly",
            "forecast_history",
            "mv_station_capacity_by_district",
            "mv_ev_per_charger_by_district",
        ):
            core_tables[f"core.{tbl}"] = int(
                conn.execute(text(f"SELECT COUNT(*) FROM core.{tbl};")).scalar_one()
            )

        # 7. EV reconciliation summary & unmapped RTO count
        rto_map_stats = (
            conn.execute(
                text(
                    """
                    SELECT
                        COUNT(*)::BIGINT AS total_rtos,
                        COUNT(*) FILTER (WHERE district_id IS NOT NULL)::BIGINT AS mapped_rtos,
                        COUNT(*) FILTER (WHERE district_id IS NULL)::BIGINT AS unmapped_rtos
                    FROM core.rto;
                    """
                )
            )
            .mappings()
            .one()
        )
        recon_row = conn.execute(
            text(
                """
                SELECT report
                FROM core.data_quality_runs
                WHERE report ? 'check_3_state_totals_f1_f2_vs_f3'
                ORDER BY run_at DESC
                LIMIT 1;
                """
            )
        ).fetchone()
        recon_dict = (
            dict(recon_row[0])
            if recon_row is not None and isinstance(recon_row[0], dict)
            else (json.loads(str(recon_row[0])) if recon_row is not None and recon_row[0] else {})
        )
        chk3 = recon_dict.get("check_3_state_totals_f1_f2_vs_f3", {})
        ev_reconciliation = {
            "total_rtos": int(rto_map_stats["total_rtos"]),
            "mapped_rtos": int(rto_map_stats["mapped_rtos"]),
            "unmapped_rtos": int(rto_map_stats["unmapped_rtos"]),
            "states_over_5pct_gap": chk3.get("states_beyond_5pct_gap", []),
            "worst_10_gaps": chk3.get("worst_10_gaps", []),
        }

        out_dir.mkdir(parents=True, exist_ok=True)
        latest_path = out_dir / LATEST_REPORT_FILENAME
        archive_path = out_dir / f"dq_report_{generated_at.strftime('%Y%m%dT%H%M%SZ')}.json"
        rel_latest = (
            str(latest_path.relative_to(REPO_ROOT)).replace("\\", "/")
            if latest_path.is_relative_to(REPO_ROOT)
            else str(latest_path)
        )

        payload: dict[str, Any] = {
            "run_id": str(run_id),
            "generated_at": generated_at.isoformat(),
            "report_path": rel_latest,
            "archive_path": str(archive_path.relative_to(REPO_ROOT)).replace("\\", "/")
            if archive_path.is_relative_to(REPO_ROOT)
            else str(archive_path),
            "null_rates": null_rates,
            "quarantine": {
                "total": quarantine_total,
                "by_reason": quarantine_by_reason,
            },
            "dedupe_merges": dedupe_merges,
            "station_status_and_changes": station_counts,
            "freshness_per_source": freshness_per_source,
            "core_row_counts": core_tables,
            "ev_reconciliation": ev_reconciliation,
        }

        serialized = json.dumps(payload, indent=2)
        latest_path.write_text(serialized, encoding="utf-8")
        archive_path.write_text(serialized, encoding="utf-8")

        if write_to_db:
            conn.execute(
                text(
                    """
                    INSERT INTO core.data_quality_runs (run_id, run_at, report, report_path)
                    VALUES (:run_id, :run_at, CAST(:report AS jsonb), :report_path);
                    """
                ),
                {
                    "run_id": str(run_id),
                    "run_at": generated_at,
                    "report": serialized,
                    "report_path": rel_latest,
                },
            )

    return payload


def get_latest_data_quality_report_path(engine: Engine | None = None) -> str | None:
    """Expose the latest data-quality report JSON file path for FastAPI/CLI consumers."""
    eng = engine or get_engine()
    with eng.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT report_path, report->>'report_path'
                FROM core.data_quality_runs
                ORDER BY run_at DESC
                LIMIT 1;
                """
            )
        ).fetchone()
    if row is not None:
        p = row[0] or row[1]
        if p:
            return str(p)
    fallback = DEFAULT_QUALITY_DIR / LATEST_REPORT_FILENAME
    return str(fallback) if fallback.exists() else None
