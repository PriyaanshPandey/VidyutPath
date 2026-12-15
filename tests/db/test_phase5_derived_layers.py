"""Tests for Phase 5 derived analytics layers, candidate enrichment, and materialized views."""

from __future__ import annotations

from sqlalchemy import text

from db.connection import get_engine
from pipeline.enrich_candidates import enrich_candidates
from pipeline.load.derived import load_candidate_sites, load_forecasts, load_grid_assets
from pipeline.refresh.mvs import refresh_planner_materialized_views


def test_phase5_source_counts_and_mvs() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        cand_cnt = conn.execute(text("SELECT COUNT(*) FROM core.candidate_sites;")).scalar_one()
        cand_with_state = conn.execute(
            text("SELECT COUNT(*) FROM core.candidate_sites WHERE state_id IS NOT NULL;")
        ).scalar_one()
        cand_with_dist = conn.execute(
            text("SELECT COUNT(*) FROM core.candidate_sites WHERE district_id IS NOT NULL;")
        ).scalar_one()
        grid_cnt = conn.execute(text("SELECT COUNT(*) FROM core.grid_assets;")).scalar_one()
        fc_ann_cnt = conn.execute(text("SELECT COUNT(*) FROM core.forecast_state;")).scalar_one()
        fc_mon_cnt = conn.execute(
            text("SELECT COUNT(*) FROM core.forecast_state_monthly;")
        ).scalar_one()
        fc_hist_cnt = conn.execute(text("SELECT COUNT(*) FROM core.forecast_history;")).scalar_one()
        mv_cap_cnt = conn.execute(
            text("SELECT COUNT(*) FROM core.mv_station_capacity_by_district;")
        ).scalar_one()
        mv_ev_cnt = conn.execute(
            text("SELECT COUNT(*) FROM core.mv_ev_per_charger_by_district;")
        ).scalar_one()

    assert cand_cnt == 7278
    assert cand_with_state == 7278
    assert cand_with_dist == 7278
    assert grid_cnt == 6036
    assert fc_ann_cnt == 1080
    assert fc_mon_cnt == 12765
    assert fc_hist_cnt == 4936
    assert mv_cap_cnt > 600
    assert mv_ev_cnt > 3000


def test_phase5_derived_rerun_is_idempotent() -> None:
    c1 = load_candidate_sites()
    g1 = load_grid_assets()
    f1 = load_forecasts()
    mv1 = refresh_planner_materialized_views()

    c2 = load_candidate_sites()
    g2 = load_grid_assets()
    f2 = load_forecasts()
    mv2 = refresh_planner_materialized_views()

    assert c1 == c2
    assert g1.loaded_rows == g2.loaded_rows == 6036
    assert g2.skipped_extract is True
    assert f1.annual_rows_loaded == f2.annual_rows_loaded == 1080
    assert f1.monthly_rows_loaded == f2.monthly_rows_loaded == 12765
    assert f1.history_rows_loaded == f2.history_rows_loaded == 4936
    assert f2.skipped_extract is True
    assert mv1 == mv2


def test_phase5_spatial_queries_under_100ms() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        did = conn.execute(
            text(
                "SELECT district_id FROM core.districts WHERE name ILIKE '%Mumbai Suburban%' LIMIT 1;"
            )
        ).scalar_one()

        for query in (
            """
            EXPLAIN ANALYZE
            SELECT c.candidate_id, c.poi_type
            FROM core.candidate_sites c
            JOIN core.districts d ON ST_Contains(d.geom, c.geom)
            WHERE d.district_id = :did
            """,
            """
            EXPLAIN ANALYZE
            SELECT g.asset_id, g.asset_type
            FROM core.grid_assets g
            JOIN core.districts d ON ST_Contains(d.geom, g.geom)
            WHERE d.district_id = :did
            """,
        ):
            lines = [str(r[0]) for r in conn.execute(text(query), {"did": did}).fetchall()]
            exec_line = next(ln for ln in lines if ln.startswith("Execution Time:"))
            ms = float(exec_line.split(":")[1].strip().split()[0])
            assert ms < 100.0, f"Query too slow ({ms} ms):\n" + "\n".join(lines)


def test_enrich_candidates_populates_new_candidate() -> None:
    eng = get_engine()
    test_cid = "__TEST_SYNTHETIC_MUMBAI_001__"

    try:
        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO core.candidate_sites (
                        candidate_id, site_name, osm_id, geom, poi_type, bays_max
                    )
                    VALUES (
                        :cid, 'Test Synthetic Point', 0,
                        ST_SetSRID(ST_MakePoint(72.8777, 19.0760), 4326),
                        'parking', 6
                    )
                    ON CONFLICT (candidate_id) DO NOTHING;
                    """
                ),
                {"cid": test_cid},
            )

        summary = enrich_candidates([test_cid], engine=eng)
        assert summary.candidates_updated == 1

        with eng.connect() as conn:
            row = (
                conn.execute(
                    text(
                        """
                    SELECT state_id, district_id, grid_dist_m, spare_kw,
                           pop_density_km2, ntl_radiance, nearest_toll_km,
                           traffic_proxy, region_multiplier
                    FROM core.candidate_sites
                    WHERE candidate_id = :cid;
                    """
                    ),
                    {"cid": test_cid},
                )
                .mappings()
                .one()
            )

        assert row["state_id"] is not None
        assert row["district_id"] is not None
        assert row["grid_dist_m"] is not None and row["grid_dist_m"] > 0
        assert row["spare_kw"] in (45.0, 80.0, 120.0)
        assert row["pop_density_km2"] is not None and row["pop_density_km2"] > 0
        assert row["ntl_radiance"] is not None and row["ntl_radiance"] >= 0
        assert row["nearest_toll_km"] is not None and row["nearest_toll_km"] >= 0
        assert row["traffic_proxy"] is not None and row["traffic_proxy"] >= 0
        assert row["region_multiplier"] is not None and 0.85 <= row["region_multiplier"] <= 1.35
    finally:
        with eng.begin() as conn:
            conn.execute(
                text("DELETE FROM core.candidate_sites WHERE candidate_id = :cid;"),
                {"cid": test_cid},
            )


def test_refresh_planner_materialized_views_concurrently() -> None:
    counts = refresh_planner_materialized_views()
    assert counts["mv_station_capacity_by_district"] > 600
    assert counts["mv_ev_per_charger_by_district"] > 3000
