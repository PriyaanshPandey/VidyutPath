"""Tests for the 12-month IHMCL toll traffic ETL pipeline."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import text

from db.connection import get_engine
from pipeline.run import run_traffic_pipeline


def test_12_month_traffic_loaded_and_scoped() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        plaza_cnt = conn.execute(text("SELECT COUNT(*) FROM core.toll_plazas;")).scalar_one()
        monthly_cnt = conn.execute(
            text("SELECT COUNT(*) FROM core.toll_traffic_monthly;")
        ).scalar_one()
        scopes: dict[str, int] = {
            str(r[0]): int(r[1])
            for r in conn.execute(
                text(
                    "SELECT data_scope, COUNT(*) FROM core.toll_traffic_monthly "
                    "GROUP BY data_scope ORDER BY data_scope;"
                )
            ).fetchall()
        }
        half_months = conn.execute(
            text("SELECT DISTINCT month FROM core.toll_traffic_monthly WHERE is_half_month;")
        ).fetchall()
        q_cnt = conn.execute(
            text(
                "SELECT COUNT(*) FROM staging.quarantine "
                "WHERE source_name LIKE 'ihmcl_traffic:%' AND reason_code = 'COORDS_MISSING';"
            )
        ).scalar_one()

    assert plaza_cnt == 879
    assert monthly_cnt == 8761
    assert scopes["FULL_TRAFFIC"] == 866
    assert scopes["ANNUAL_PASS"] == 8761 - 866
    assert [str(r[0]) for r in half_months] == ["2025-08-01"]
    assert q_cnt == 2382


def test_traffic_rerun_is_idempotent() -> None:
    tdir = Path(__file__).resolve().parents[2] / "Trafic data" / "ihmcl_monthly"
    res = run_traffic_pipeline(traffic_dir=tdir)
    assert res["skipped"] is True
    assert res["status"] == "skipped"
    assert res["files_count"] == 12
