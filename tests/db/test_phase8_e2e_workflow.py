"""Phase 8 E2E tests: full proposal -> MHI allocation -> worker shortlist/DPR -> completion -> MV refresh & <=50m merge."""

from __future__ import annotations

import csv
import os
import shutil
import uuid
from pathlib import Path

from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.app import create_app
from db.connection import get_engine
from pipeline.dedupe.chargers import deterministic_station_id
from pipeline.extract.chargers import EXPECTED_CHARGER_COLUMNS
from pipeline.refresh.mvs import refresh_planner_materialized_views
from pipeline.run import run_chargers_pipeline
from pipeline.worker import run_worker_until_empty

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env", override=False)

CLIENT = TestClient(create_app(tier="REAL"))


def _login(email: str, password: str) -> dict[str, object]:
    r = CLIENT.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return dict(r.json())


def _hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_phase8_full_end_to_end_workflow_and_capacity_mv() -> None:
    pw_ka = os.environ["DEMO_STATE_KA_PASSWORD"]
    pw_mh = os.environ["DEMO_STATE_MH_PASSWORD"]
    pw_mhi = os.environ["DEMO_MHI_PASSWORD"]

    tok_ka = _login("nodal.ka@urjax.gov.in", pw_ka)
    tok_mh = _login("nodal.mh@urjax.gov.in", pw_mh)
    tok_mhi = _login("mhi.officer@urjax.gov.in", pw_mhi)

    ka_access = str(tok_ka["access_token"])
    mh_access = str(tok_mh["access_token"])
    mhi_access = str(tok_mhi["access_token"])
    ka_state_id = str(tok_ka["user"]["state_id"])  # type: ignore[index]

    eng = get_engine()
    prop_id: str | None = None
    pool_id: str | None = None
    alloc_id: str | None = None
    site_ids: list[str] = []
    station_ids: list[str] = []

    with eng.connect() as conn:
        mv_before = int(
            conn.execute(
                text(
                    "SELECT COALESCE(SUM(station_count), 0) "
                    "FROM core.mv_station_capacity_by_district WHERE state_id = :sid;"
                ),
                {"sid": ka_state_id},
            ).scalar_one()
        )

    try:
        # 1. State KA generates a data-backed proposal from DB + evplan
        p_gen = CLIENT.post(
            "/proposals/generate",
            headers=_hdr(ka_access),
            json={
                "fiscal_year": "2026-27",
                "requested_amount": 15_000_000.0,
                "scenario": "base",
                "alpha": 1.0,
            },
        )
        assert p_gen.status_code == 201, p_gen.text
        pd_data = p_gen.json()
        prop_id = pd_data["proposal_id"]
        assert pd_data["status"] == "draft"
        assert pd_data["payload"]["source"] == "db+evplan"
        assert pd_data["payload"]["gap_analysis"]["demand_kwh_day"] > 0
        assert len(pd_data["payload"]["recommended_districts"]) >= 1
        assert pd_data["payload"]["totals"]["open_sites"] >= 1

        # 2. Submit proposal & verify double-submit returns 409 Conflict
        sub = CLIENT.post(f"/proposals/{prop_id}/submit", headers=_hdr(ka_access))
        assert sub.status_code == 200
        assert sub.json()["status"] == "submitted"
        dbl_sub = CLIENT.post(f"/proposals/{prop_id}/submit", headers=_hdr(ka_access))
        assert dbl_sub.status_code == 409

        # 3. MHI reviews proposals, creates budget pool & allocates -> atomically enqueues shortlist_sites
        mhi_list = CLIENT.get("/mhi/proposals", headers=_hdr(mhi_access))
        assert mhi_list.status_code == 200
        assert any(p["proposal_id"] == prop_id for p in mhi_list.json()["proposals"])

        pool_res = CLIENT.post(
            "/mhi/budget-pool",
            headers=_hdr(mhi_access),
            json={"fiscal_year": "2026-27", "total_amount": 100_000_000.0},
        )
        assert pool_res.status_code == 201
        pool_id = pool_res.json()["pool_id"]

        alloc_res = CLIENT.post(
            "/mhi/allocations",
            headers=_hdr(mhi_access),
            json={
                "pool_id": pool_id,
                "proposal_id": prop_id,
                "state_id": ka_state_id,
                "approved_amount": 12_000_000.0,
            },
        )
        assert alloc_res.status_code == 201, alloc_res.text
        ad = alloc_res.json()
        alloc_id = ad["allocation_id"]
        assert ad["shortlist_job_id"] is not None

        # Proposal transitioned to accepted in same transaction
        assert (
            CLIENT.get(f"/proposals/{prop_id}", headers=_hdr(ka_access)).json()["status"]
            == "accepted"
        )

        # 4. Run worker -> shortlist_sites runs placement -> queues generate_dpr -> builds PDFs
        drained_1 = run_worker_until_empty(engine=eng)
        job_types_1 = [j["job_type"] for j in drained_1]
        assert "shortlist_sites" in job_types_1
        assert "generate_dpr" in job_types_1

        # 5. State checks /state/allocation, /sites, and downloads real PDF DPR
        st_alloc = CLIENT.get("/state/allocation", headers=_hdr(ka_access))
        assert st_alloc.status_code == 200
        assert any(a["allocation_id"] == alloc_id for a in st_alloc.json()["allocations"])

        ka_sites = [
            s
            for s in CLIENT.get("/sites", headers=_hdr(ka_access)).json()
            if s["allocation_id"] == alloc_id
        ]
        assert len(ka_sites) >= 1
        site_ids = [s["site_id"] for s in ka_sites]
        target_site = ka_sites[0]
        target_sid = target_site["site_id"]
        assert target_site["status"] == "shortlisted"
        assert target_site["planned_config"]["total_units"] >= 1
        assert "factor_scores" in target_site["reasoning_scores"]
        assert target_site["dpr_path"] is not None
        pdf_file = REPO_ROOT / str(target_site["dpr_path"])
        assert pdf_file.exists() and pdf_file.read_bytes().startswith(b"%PDF")

        dpr_dl = CLIENT.get(f"/sites/{target_sid}/dpr", headers=_hdr(ka_access))
        assert dpr_dl.status_code == 200
        assert dpr_dl.headers["content-type"].startswith("application/pdf")

        # 6. Security & invalid transition checks on PATCH /sites/{id}/status
        assert CLIENT.patch(
            f"/sites/{target_sid}/status",
            headers=_hdr(mh_access),
            json={"status": "approved"},
        ).status_code in (403, 404)
        assert (
            CLIENT.patch(
                f"/sites/{target_sid}/status",
                headers=_hdr(mhi_access),
                json={"status": "approved"},
            ).status_code
            == 403
        )
        # Skips rejected
        assert (
            CLIENT.patch(
                f"/sites/{target_sid}/status",
                headers=_hdr(ka_access),
                json={"status": "completed"},
            ).status_code
            == 400
        )
        assert (
            CLIENT.patch(
                f"/sites/{target_sid}/status",
                headers=_hdr(ka_access),
                json={"status": "under_construction"},
            ).status_code
            == 400
        )

        # 7. Valid sequential progression: shortlisted -> approved -> under_construction -> completed
        assert (
            CLIENT.patch(
                f"/sites/{target_sid}/status",
                headers=_hdr(ka_access),
                json={"status": "approved"},
            ).status_code
            == 200
        )
        assert (
            CLIENT.patch(
                f"/sites/{target_sid}/status",
                headers=_hdr(ka_access),
                json={"status": "under_construction"},
            ).status_code
            == 200
        )
        comp = CLIENT.patch(
            f"/sites/{target_sid}/status",
            headers=_hdr(ka_access),
            json={"status": "completed", "station_name": "KA Commissioned Phase 8 Hub"},
        )
        assert comp.status_code == 200, comp.text
        comp_d = comp.json()
        assert comp_d["status"] == "completed"
        new_station_id = str(comp_d["station_id"])
        station_ids.append(new_station_id)
        expected_hash = deterministic_station_id(
            comp_d["latitude"], comp_d["longitude"], "URJA-X Nodal Officer"
        )
        assert new_station_id == expected_hash

        # 8. Idempotent re-call PATCH completed must NOT duplicate station or enqueue duplicate job
        comp2 = CLIENT.patch(
            f"/sites/{target_sid}/status",
            headers=_hdr(ka_access),
            json={"status": "completed"},
        )
        assert comp2.status_code == 200
        assert comp2.json()["station_id"] == new_station_id

        with eng.connect() as conn:
            st_row = conn.execute(
                text("SELECT source, status FROM core.stations WHERE station_id = :sid;"),
                {"sid": new_station_id},
            ).one()
            assert st_row == ("nodal_officer", "completed_new")
            cu_cnt = int(
                conn.execute(
                    text("SELECT COUNT(*) FROM core.charger_units WHERE station_id = :sid;"),
                    {"sid": new_station_id},
                ).scalar_one()
            )
            assert cu_cnt >= 1
            recomp_jobs = int(
                conn.execute(
                    text(
                        "SELECT COUNT(*) FROM app.jobs "
                        "WHERE job_type = 'recompute_state' AND payload->>'site_id' = :sid;"
                    ),
                    {"sid": target_sid},
                ).scalar_one()
            )
            assert recomp_jobs == 1

        # 9. Run worker -> recompute_state updates benefit curves & refreshes MVs
        drained_2 = run_worker_until_empty(engine=eng)
        assert [j["job_type"] for j in drained_2] == ["recompute_state"]
        assert drained_2[0]["status"] == "done"

        with eng.connect() as conn:
            mv_after = int(
                conn.execute(
                    text(
                        "SELECT COALESCE(SUM(station_count), 0) "
                        "FROM core.mv_station_capacity_by_district WHERE state_id = :sid;"
                    ),
                    {"sid": ka_state_id},
                ).scalar_one()
            )
            assert mv_after == mv_before + 1
            curve_exists = conn.execute(
                text("SELECT COUNT(*) FROM core.state_benefit_curves WHERE state_id = :sid;"),
                {"sid": ka_state_id},
            ).scalar_one()
            assert curve_exists == 1
    finally:
        with eng.begin() as conn:
            if alloc_id:
                conn.execute(
                    text("DELETE FROM app.jobs WHERE payload->>'allocation_id' = :aid;"),
                    {"aid": alloc_id},
                )
                conn.execute(
                    text("DELETE FROM app.dprs WHERE allocation_id = CAST(:aid AS uuid);"),
                    {"aid": alloc_id},
                )
            if site_ids:
                conn.execute(
                    text("DELETE FROM app.jobs WHERE payload->>'site_id' = ANY(:sids);"),
                    {"sids": site_ids},
                )
                conn.execute(
                    text("DELETE FROM app.audit_log WHERE entity_id = ANY(:sids);"),
                    {"sids": site_ids},
                )
                conn.execute(
                    text("DELETE FROM app.sites WHERE site_id = ANY(CAST(:sids AS uuid[]));"),
                    {"sids": site_ids},
                )
            if station_ids:
                conn.execute(
                    text("DELETE FROM core.station_source_links WHERE station_id = ANY(:sids);"),
                    {"sids": station_ids},
                )
                conn.execute(
                    text("DELETE FROM core.charger_units WHERE station_id = ANY(:sids);"),
                    {"sids": station_ids},
                )
                conn.execute(
                    text("DELETE FROM core.stations WHERE station_id = ANY(:sids);"),
                    {"sids": station_ids},
                )
            if alloc_id:
                conn.execute(
                    text("DELETE FROM app.audit_log WHERE entity_id = :aid;"),
                    {"aid": alloc_id},
                )
                conn.execute(
                    text("DELETE FROM app.allocations WHERE allocation_id = CAST(:aid AS uuid);"),
                    {"aid": alloc_id},
                )
            if pool_id:
                conn.execute(
                    text("DELETE FROM app.audit_log WHERE entity_id = :pid;"),
                    {"pid": pool_id},
                )
                conn.execute(
                    text("DELETE FROM app.budget_pools WHERE pool_id = CAST(:pid AS uuid);"),
                    {"pid": pool_id},
                )
            if prop_id:
                conn.execute(
                    text("DELETE FROM app.audit_log WHERE entity_id = :pid;"),
                    {"pid": prop_id},
                )
                conn.execute(
                    text("DELETE FROM app.proposals WHERE proposal_id = CAST(:pid AS uuid);"),
                    {"pid": prop_id},
                )
            conn.execute(
                text("DELETE FROM core.state_benefit_curves WHERE state_id = :sid;"),
                {"sid": ka_state_id},
            )
        if alloc_id:
            shutil.rmtree(REPO_ROOT / "data_lake" / "dprs" / alloc_id, ignore_errors=True)
        refresh_planner_materialized_views(eng)


def test_pipeline_refresh_merges_within_50m_into_nodal_officer_station(tmp_path: Path) -> None:
    """Incoming refresh station within <=50m merges into nodal_officer record, adds source link, upgrades status='active'."""
    src = f"test_p8_merge_{uuid.uuid4().hex[:8]}"
    nodal_lat, nodal_lon = 18.92200, 72.83470
    nodal_sid = deterministic_station_id(nodal_lat, nodal_lon, "URJA-X Nodal Officer")
    eng = get_engine()

    try:
        with eng.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO core.stations (
                        station_id, name, geom, source, status, missed_refreshes, geocode_quality
                    )
                    VALUES (
                        :sid, 'Nodal Commissioned Colaba',
                        ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                        'nodal_officer', 'completed_new', 0, 'exact'
                    )
                    ON CONFLICT (station_id) DO NOTHING;
                    """
                ),
                {"sid": nodal_sid, "lon": nodal_lon, "lat": nodal_lat},
            )

        # Shift ~22m north (within 50m) with a different external CPO ('Tata Power')
        csv_path = tmp_path / f"{src}.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(list(EXPECTED_CHARGER_COLUMNS))
            w.writerow(
                [
                    "Tata Power",
                    "Private",
                    "Maharashtra",
                    "Mumbai",
                    "Colaba",
                    "Regal Hub Phase 8",
                    "18.92220",
                    "72.83470",
                    "CCS-II",
                    "60",
                    "60",
                    "2",
                ]
            )

        summary = run_chargers_pipeline(csv_path, source_name=src, mark_missing_from_source=False)
        assert summary.status == "completed"

        with eng.connect() as conn:
            # Verify ONLY ONE station exists within 100m, keeping nodal_sid and upgrading to 'active'
            nearby = conn.execute(
                text(
                    """
                    SELECT station_id, source, status
                    FROM core.stations
                    WHERE ST_DWithin(
                        geom,
                        ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                        100.0
                    )
                    AND (station_id = :nsid OR source = :src);
                    """
                ),
                {"lon": nodal_lon, "lat": nodal_lat, "nsid": nodal_sid, "src": src},
            ).fetchall()
            assert len(nearby) == 1
            assert nearby[0] == (nodal_sid, src, "active")

            links = conn.execute(
                text("SELECT source FROM core.station_source_links WHERE station_id = :sid;"),
                {"sid": nodal_sid},
            ).fetchall()
            assert src in {str(r[0]) for r in links}
    finally:
        with eng.begin() as conn:
            conn.execute(
                text("DELETE FROM core.charger_units WHERE station_id = :sid;"),
                {"sid": nodal_sid},
            )
            conn.execute(
                text("DELETE FROM core.station_source_links WHERE station_id = :sid;"),
                {"sid": nodal_sid},
            )
            conn.execute(
                text("DELETE FROM core.stations WHERE station_id = :sid OR source = :src;"),
                {"sid": nodal_sid, "src": src},
            )
            conn.execute(
                text(
                    "DELETE FROM staging.dedupe_audit WHERE batch_id IN "
                    "(SELECT batch_id FROM raw.ingest_batches WHERE source_name = :src);"
                ),
                {"src": src},
            )
            conn.execute(
                text("DELETE FROM staging.stations_clean WHERE source_name = :src;"), {"src": src}
            )
            conn.execute(
                text("DELETE FROM core.pipeline_runs WHERE source_file LIKE :pat;"),
                {"pat": f"%{src}%"},
            )
            conn.execute(
                text(
                    "DELETE FROM raw.chargers_csv WHERE batch_id IN "
                    "(SELECT batch_id FROM raw.ingest_batches WHERE source_name = :src);"
                ),
                {"src": src},
            )
            conn.execute(
                text("DELETE FROM raw.ingest_batches WHERE source_name = :src;"), {"src": src}
            )
