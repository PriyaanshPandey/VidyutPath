"""Phase 4 tests: VAHAN unpivots (incl. hyphenated 2-3N/2-3T), RTO mapping, v_ev_by_district roll-up, and reconciliation."""

from __future__ import annotations

import pandas as pd
from sqlalchemy import text

from db.connection import get_engine
from pipeline.load.vahan import DEFAULT_RECON_MD
from pipeline.run import run_vahan_pipeline
from pipeline.transform.vahan import (
    normalise_rto_code,
    unpivot_rto_master_categories,
    unpivot_rto_yearly,
    unpivot_state_class,
)


def test_unpivot_rto_yearly_and_is_partial() -> None:
    df = pd.DataFrame(
        [
            {
                "row_number": 1,
                "state": "Karnataka",
                "rto_code": "KA01",
                "rto_name": "Bengaluru Central",
                "y2014": "10",
                "y2025": "100",
                "y2026": "25",
                "as_of_date": "2026-12-11",
            },
            {
                "row_number": 2,
                "state": "West Bengal",
                "rto_code": "",
                "rto_name": "Buniadpur ARTO",
                "y2014": "0",
                "y2025": "15",
                "y2026": "-5",  # bad negative count
                "as_of_date": "2026-12-11",
            },
        ]
    )
    valid, bad = unpivot_rto_yearly(df)
    assert len(valid) == 5
    assert len(bad) == 1
    assert bad[0]["reason"] == "INVALID_YEARLY_BOV_COUNT"

    by_yr = {(r["rto_code"], r["year"]): r for r in valid}
    assert by_yr[("KA01", 2014)]["is_partial"] is False
    assert by_yr[("KA01", 2025)]["is_partial"] is False
    assert by_yr[("KA01", 2026)]["is_partial"] is True
    assert by_yr[("UNSPEC_BUNIADPUR_ARTO", 2025)]["bov_count"] == 15


def test_unpivot_rto_master_categories() -> None:
    df = pd.DataFrame(
        [
            {
                "row_number": 1,
                "state": "Delhi",
                "rto_code": "DL1",
                "rto_name": "Mall Road",
                "two_wheeler": "100",
                "three_wheeler": "200",
                "four_wheeler": "50",
                "bus": "10",
                "others": "5",
                "as_of_date": "2026-12-11",
            }
        ]
    )
    valid, bad = unpivot_rto_master_categories(df)
    assert not bad
    cats = {r["category"]: r["bov_count"] for r in valid}
    assert cats == {"2W": 100, "3W": 200, "4W": 50, "BUS": 10, "OTHER": 5}


def test_unpivot_state_class_hyphenated_headers_and_sql_cols() -> None:
    # Original CSV headers including '2-3N' and '2-3T'
    df_csv = pd.DataFrame(
        [
            {
                "row_number": 1,
                "state": "Uttar Pradesh",
                "state_code": "UP",
                "2-3N": "3",
                "2-3T": "7",
                "2WN": "1000",
                "3WT": "5000",
                "OTH": "12",
                "extracted_at": "2026-12-11 23:16:45 UTC+05:30",
            }
        ]
    )
    valid_csv, bad_csv = unpivot_state_class(df_csv)
    assert not bad_csv
    codes_csv = {r["vehicle_class_code"]: r["bov_count"] for r in valid_csv}
    assert codes_csv == {"2-3N": 3, "2-3T": 7, "2WN": 1000, "3WT": 5000, "OTH": 12}

    # SQL raw column names ('cls_2_3n', 'cls_2_3t')
    df_sql = pd.DataFrame(
        [
            {
                "row_number": 1,
                "state": "Uttar Pradesh",
                "state_code": "UP",
                "cls_2_3n": "4",
                "cls_2_3t": "8",
                "cls_oth": "9",
                "extracted_at": "2026-12-11 23:16:45 UTC+05:30",
            }
        ]
    )
    valid_sql, bad_sql = unpivot_state_class(df_sql)
    assert not bad_sql
    codes_sql = {r["vehicle_class_code"]: r["bov_count"] for r in valid_sql}
    assert codes_sql == {"2-3N": 4, "2-3T": 8, "OTH": 9}
    assert normalise_rto_code("", "Canning ARTO") == "UNSPEC_CANNING_ARTO"


def test_real_vahan_loaded_and_reconciled() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        rto_cnt = conn.execute(text("SELECT COUNT(*) FROM core.rto;")).scalar_one()
        low_conf_with_dist = conn.execute(
            text(
                "SELECT COUNT(*) FROM core.rto "
                "WHERE lower(mapping_confidence) = 'low' AND district_id IS NOT NULL;"
            )
        ).scalar_one()
        yearly_cnt = conn.execute(
            text("SELECT COUNT(*) FROM core.ev_registrations_yearly;")
        ).scalar_one()
        partial_years = {
            r[0]
            for r in conn.execute(
                text("SELECT DISTINCT year FROM core.ev_registrations_yearly WHERE is_partial;")
            ).fetchall()
        }
        cat_sum = conn.execute(
            text("SELECT SUM(count) FROM core.ev_registrations_by_category;")
        ).scalar_one()
        sc_cnt = conn.execute(
            text("SELECT COUNT(*) FROM core.ev_registrations_state_class;")
        ).scalar_one()
        view_sum = conn.execute(
            text("SELECT SUM(ev_count) FROM core.v_ev_by_district;")
        ).scalar_one()
        # Per-state + category exact roll-up check on core.v_ev_by_district
        mismatched_states = conn.execute(
            text(
                """
                WITH cat_state AS (
                    SELECT r.state_id, e.category, SUM(e.count) AS tot
                    FROM core.ev_registrations_by_category e
                    JOIN core.rto r ON r.rto_id = e.rto_id
                    GROUP BY r.state_id, e.category
                ),
                view_state AS (
                    SELECT state_id, category, SUM(ev_count) AS tot
                    FROM core.v_ev_by_district
                    GROUP BY state_id, category
                )
                SELECT COUNT(*)
                FROM cat_state c
                FULL OUTER JOIN view_state v
                  ON c.state_id = v.state_id AND c.category = v.category
                WHERE COALESCE(c.tot, -1) != COALESCE(v.tot, -1);
                """
            )
        ).scalar_one()
        recon_cnt = conn.execute(
            text("SELECT COUNT(*) FROM core.data_quality_runs WHERE report->>'pipeline' = 'vahan';")
        ).scalar_one()

    assert rto_cnt == 1372
    assert low_conf_with_dist == 0  # Low-confidence RTOs must stay NULL
    assert yearly_cnt == 17836
    assert partial_years == {2026}
    assert cat_sum == 6_429_726
    assert view_sum == 6_429_726
    assert mismatched_states == 0
    assert sc_cnt == 684
    assert recon_cnt >= 1
    assert DEFAULT_RECON_MD.exists()


def test_vahan_rerun_is_idempotent() -> None:
    from pathlib import Path

    vdir = Path(__file__).resolve().parents[2] / "EV-Population" / "vahan"
    res = run_vahan_pipeline(
        f1_path=vdir / "ev_rto_bov_yearly.csv",
        f2_path=vdir / "ev_rto_bov_master.csv",
        f3_path=vdir / "ev_state_totals.csv",
        f4_path=vdir / "rto_district_mapping.csv",
    )
    assert res["skipped"] is True
    assert res["status"] == "skipped"
