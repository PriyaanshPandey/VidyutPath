"""Phase 9 tests: tiny fixture pipeline E2E integration, DQ dashboard endpoint, and spatial query SLAs."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import text

from api.app import create_app
from db.connection import get_engine
from pipeline.run import run_chargers_pipeline

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_CHARGERS = REPO_ROOT / "tests" / "fixtures" / "tiny_chargers.csv"
CLIENT = TestClient(create_app(tier="REAL"))


def test_tiny_fixture_charger_pipeline_end_to_end() -> None:
    """Run full charger pipeline against committed `/tests/fixtures/tiny_chargers.csv` and verify cleanup."""
    assert FIXTURE_CHARGERS.exists()
    src = f"fixture_p9_{uuid.uuid4().hex[:8]}"
    eng = get_engine()

    try:
        res1 = run_chargers_pipeline(
            FIXTURE_CHARGERS, source_name=src, mark_missing_from_source=False, engine=eng
        )
        assert res1.status == "completed"
        assert res1.raw_rows_in == 5
        assert res1.quarantined_rows == 1  # (0.0, 0.0) row
        assert res1.stations_before_dedupe == 4
        # Tata Power pair (~12m apart) merges -> 1; Ather same coords stays separate -> 1; BESCOM swapped fixed -> 1
        assert res1.stations_after_dedupe == 3
        assert res1.merges_count == 1
        assert res1.charger_units_total == 4

        # Second identical run is strictly idempotent
        res2 = run_chargers_pipeline(
            FIXTURE_CHARGERS, source_name=src, mark_missing_from_source=False, engine=eng
        )
        assert res2.skipped is True
    finally:
        with eng.begin() as conn:
            sids = [
                str(r[0])
                for r in conn.execute(
                    text("SELECT station_id FROM core.stations WHERE source = :s;"), {"s": src}
                ).fetchall()
            ]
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
                    "DELETE FROM staging.dedupe_audit WHERE batch_id IN "
                    "(SELECT batch_id FROM raw.ingest_batches WHERE source_name = :s);"
                ),
                {"s": src},
            )
            conn.execute(
                text("DELETE FROM staging.stations_clean WHERE source_name = :s;"), {"s": src}
            )
            conn.execute(text("DELETE FROM staging.quarantine WHERE source_name = :s;"), {"s": src})
            conn.execute(
                text("DELETE FROM core.pipeline_runs WHERE source_file LIKE '%tiny_chargers.csv%';")
            )
            conn.execute(
                text(
                    "DELETE FROM raw.chargers_csv WHERE batch_id IN "
                    "(SELECT batch_id FROM raw.ingest_batches WHERE source_name = :s);"
                ),
                {"s": src},
            )
            conn.execute(text("DELETE FROM raw.ingest_batches WHERE source_name = :s;"), {"s": src})


def test_data_quality_dashboard_json_and_html() -> None:
    resp = CLIENT.get("/data/quality/dashboard")
    assert resp.status_code == 200
    d = resp.json()
    for key in (
        "freshness_per_source",
        "core_row_counts",
        "quarantine",
        "dedupe_merges",
        "station_status_and_changes",
        "ev_reconciliation",
    ):
        assert key in d, f"Missing {key} in /data/quality/dashboard"
    assert d["core_row_counts"]["core.stations"] >= 26_000
    assert d["ev_reconciliation"]["total_rtos"] == 1372

    html_resp = CLIENT.get("/data/quality/dashboard?format=html")
    assert html_resp.status_code == 200
    assert "text/html" in html_resp.headers["content-type"]
    assert "URJA-X Data Quality Dashboard" in html_resp.text


def test_phase9_performance_slas_and_bbox_filter() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        for sql in (
            """
            EXPLAIN ANALYZE
            SELECT s.station_id, s.name
            FROM core.stations s
            WHERE s.status = 'active'
              AND s.geom::geometry && ST_MakeEnvelope(72.75, 18.90, 73.00, 19.30, 4326)
            ORDER BY s.station_id LIMIT 100
            """,
            """
            EXPLAIN ANALYZE
            SELECT state_id, name, ST_AsGeoJSON(COALESCE(geom_map, geom))
            FROM core.states
            """,
            """
            EXPLAIN ANALYZE
            SELECT tp.plaza_id, tm.pcu
            FROM core.toll_plazas tp
            LEFT JOIN LATERAL (
                SELECT pcu FROM core.toll_traffic_monthly m
                WHERE m.plaza_id = tp.plaza_id AND m.data_scope = 'FULL_TRAFFIC'
                ORDER BY m.month DESC LIMIT 1
            ) tm ON true
            """,
        ):
            lines = [str(r[0]) for r in conn.execute(text(sql)).fetchall()]
            exec_line = next(ln for ln in lines if ln.startswith("Execution Time:"))
            ms = float(exec_line.split(":")[1].strip().split()[0])
            assert ms < 50.0, f"Query exceeded 50ms SLA ({ms} ms)"

    r_bbox = CLIENT.get("/v1/map/chargers?bbox=72.75,18.90,73.00,19.30&limit=500")
    assert r_bbox.status_code == 200
    assert 1 <= r_bbox.json()["count"] <= 500
