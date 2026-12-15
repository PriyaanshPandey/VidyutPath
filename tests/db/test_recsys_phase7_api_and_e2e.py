"""Tests for Phase 7: RecSys v2 FastAPI endpoints, DPR export, allocation hook, and supply cache invalidation."""

from __future__ import annotations

import csv
import io
import os
import shutil
import time
from pathlib import Path

from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import text

from api.app import create_app
from db.connection import get_engine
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


def test_recommend_gaps_compliance_and_dpr_exports() -> None:
    """Verify POST /recommend/run, GET /recommend/{run_id}, /export?fmt=csv|geojson|dpr, /gaps, /compliance."""
    t0 = time.perf_counter()
    eng = get_engine()
    run_id: str | None = None

    try:
        r_run = CLIENT.post(
            "/recommend/run",
            json={
                "state": "GA",
                "budget": 60_000_000.0,
                "horizon": 2030,
                "scenario": "base",
                "seed": 42,
                "persist": True,
            },
        )
        assert r_run.status_code == 200, r_run.text
        run_data = r_run.json()
        run_id = str(run_data["run_id"])
        assert run_data["total_sites"] > 0
        assert run_data["total_spend_inr"] <= 60_000_000.0 + 1.0

        r_list = CLIENT.get(f"/recommend/{run_id}")
        assert r_list.status_code == 200, r_list.text
        sites = r_list.json()
        assert len(sites) == run_data["total_sites"]
        assert [s["rank"] for s in sites] == list(range(1, len(sites) + 1))

        # CSV export
        r_csv = CLIENT.get(f"/recommend/{run_id}/export?fmt=csv")
        assert r_csv.status_code == 200
        assert "text/csv" in r_csv.headers["content-type"]
        rows_csv = list(csv.DictReader(io.StringIO(r_csv.text)))
        assert len(rows_csv) == len(sites)
        for col in (
            "site_id",
            "address_text",
            "charger_mix",
            "kw_total",
            "grid_connection_tier",
            "estimated_capex_inr",
            "expected_demand_served_kwh_day",
            "policy_justification",
        ):
            assert col in rows_csv[0]
            assert rows_csv[0][col] != ""

        # GeoJSON export
        r_geo = CLIENT.get(f"/recommend/{run_id}/export?fmt=geojson")
        assert r_geo.status_code == 200
        geo = r_geo.json()
        assert geo["type"] == "FeatureCollection"
        assert len(geo["features"]) == len(sites)
        props0 = geo["features"][0]["properties"]
        for key in ("score", "reason_codes", "charger_mix", "total_cost_inr", "grid_tier", "needs_manual_check"):
            assert key in props0

        # DPR export JSON
        r_dpr = CLIENT.get(f"/recommend/{run_id}/export?fmt=dpr")
        assert r_dpr.status_code == 200
        dpr_rows = r_dpr.json()
        assert len(dpr_rows) == len(sites)
        assert "policy_justification" in dpr_rows[0]

        # Map layers & compliance endpoints
        r_gaps = CLIENT.get("/gaps/GA?horizon=2030&limit=500")
        assert r_gaps.status_code == 200, r_gaps.text
        gaps = r_gaps.json()
        assert gaps["state"] == "Goa"
        assert gaps["demand_hexes"]["type"] == "FeatureCollection"
        assert gaps["gap_hexes"]["type"] == "FeatureCollection"
        assert gaps["policy_gaps"]["type"] == "FeatureCollection"

        r_comp = CLIENT.get("/compliance/GA")
        assert r_comp.status_code == 200, r_comp.text
        comp = r_comp.json()
        assert comp["state"] == "Goa"
        assert comp["latest_recommendation_run"]["run_id"] == run_id

        # Unknown error paths
        assert CLIENT.get("/recommend/NON_EXISTENT_RUN_ID").status_code == 404
        assert CLIENT.get("/gaps/NOT_A_REAL_STATE_XYZ").status_code == 404
        assert (time.perf_counter() - t0) < 90.0
    finally:
        if run_id:
            with eng.begin() as conn:
                conn.execute(text("DELETE FROM core.recommendation_runs WHERE run_id = :rid;"), {"rid": run_id})


def test_e2e_mhi_allocation_to_nodal_completion_excludes_site_under_90s() -> None:
    """End-to-end <90s demo: MHI allocates -> worker shortlists v2 + DPR -> officer completes -> next run excludes."""
    t0 = time.perf_counter()
    pw_mh = os.environ["DEMO_STATE_MH_PASSWORD"]
    pw_mhi = os.environ["DEMO_MHI_PASSWORD"]

    tok_mh = _login("nodal.mh@urjax.gov.in", pw_mh)
    tok_mhi = _login("mhi.officer@urjax.gov.in", pw_mhi)
    mh_access = str(tok_mh["access_token"])
    mhi_access = str(tok_mhi["access_token"])
    mh_state_id = str(tok_mh["user"]["state_id"])  # type: ignore[index]

    eng = get_engine()
    prop_id: str | None = None
    pool_id: str | None = None
    alloc_id: str | None = None
    rec_run_ids: list[str] = []
    station_ids: list[str] = []

    try:
        # Drain any unrelated stale jobs first so worker picks up ours immediately
        run_worker_until_empty(engine=eng)

        # 1. State submits a modest proposal + MHI creates pool and allocates budget
        r_prop = CLIENT.post(
            "/proposals/generate",
            headers=_hdr(mh_access),
            json={"fiscal_year": "2031-32", "requested_amount": 30_000_000.0},
        )
        assert r_prop.status_code == 201, r_prop.text
        prop_id = str(r_prop.json()["proposal_id"])
        assert CLIENT.post(f"/proposals/{prop_id}/submit", headers=_hdr(mh_access)).status_code == 200

        r_pool = CLIENT.post(
            "/mhi/budget-pool",
            headers=_hdr(mhi_access),
            json={"fiscal_year": "2031-32", "total_amount": 30_000_000.0},
        )
        assert r_pool.status_code == 201, r_pool.text
        pool_id = str(r_pool.json()["pool_id"])

        r_alloc = CLIENT.post(
            "/mhi/allocations",
            headers=_hdr(mhi_access),
            json={"pool_id": pool_id, "proposal_id": prop_id, "state_id": mh_state_id, "approved_amount": 30_000_000.0},
        )
        assert r_alloc.status_code == 201, r_alloc.text
        alloc_id = str(r_alloc.json()["allocation_id"])

        # 2. Worker executes shortlist_sites (v2!) -> app.sites + generate_dpr -> app.dprs PDF
        outcomes = run_worker_until_empty(engine=eng)
        short_out = [o["outcome"] for o in outcomes if o["job_type"] == "shortlist_sites"]
        assert short_out and short_out[0].get("recommendation_run_id")
        first_run_id = str(short_out[0]["recommendation_run_id"])
        rec_run_ids.append(first_run_id)

        r_sites = CLIENT.get("/sites", headers=_hdr(mh_access))
        assert r_sites.status_code == 200
        alloc_sites = [s for s in r_sites.json() if s["allocation_id"] == alloc_id]
        assert len(alloc_sites) > 0
        target_site = alloc_sites[0]
        target_site_id = str(target_site["site_id"])
        completed_cand_id = str(
            target_site["planned_config"].get("v2_candidate_id") or target_site["candidate_id"]
        )

        # Confirm offline DPR PDF was built
        r_pdf = CLIENT.get(f"/sites/{target_site_id}/dpr", headers=_hdr(mh_access))
        assert r_pdf.status_code == 200
        assert r_pdf.content.startswith(b"%PDF-")

        # 3. Nodal officer marks charger placed (shortlisted -> approved -> under_construction -> completed)
        for st_val in ("approved", "under_construction", "completed"):
            r_patch = CLIENT.patch(
                f"/sites/{target_site_id}/status",
                headers=_hdr(mh_access),
                json={"status": st_val},
            )
            assert r_patch.status_code == 200, r_patch.text
        completed_station_id = str(r_patch.json()["station_id"])
        station_ids.append(completed_station_id)

        # Verify core.stations updated
        with eng.connect() as conn:
            st_row = conn.execute(
                text("SELECT status, source FROM core.stations WHERE station_id = :sid;"),
                {"sid": completed_station_id},
            ).fetchone()
            assert st_row is not None and st_row[0] == "completed_new" and st_row[1] == "nodal_officer"

        # 4. Next recommendation run invalidates supply cache and EXCLUDES the placed station's 300 m area!
        r_next = CLIENT.post(
            "/recommend/run",
            json={
                "state": "MH",
                "budget": 30_000_000.0,
                "horizon": 2030,
                "scenario": "base",
                "seed": 42,
                "persist": True,
            },
        )
        assert r_next.status_code == 200, r_next.text
        next_run_id = str(r_next.json()["run_id"])
        rec_run_ids.append(next_run_id)
        assert next_run_id != first_run_id

        next_sites = CLIENT.get(f"/recommend/{next_run_id}").json()
        assert all(str(s["site_id"]) != completed_cand_id for s in next_sites)
        assert (time.perf_counter() - t0) < 90.0
    finally:
        with eng.begin() as conn:
            if alloc_id:
                conn.execute(text("DELETE FROM app.dprs WHERE allocation_id = CAST(:aid AS uuid);"), {"aid": alloc_id})
                conn.execute(text("DELETE FROM app.sites WHERE allocation_id = CAST(:aid AS uuid);"), {"aid": alloc_id})
                conn.execute(text("DELETE FROM app.allocations WHERE allocation_id = CAST(:aid AS uuid);"), {"aid": alloc_id})
            if prop_id:
                conn.execute(text("DELETE FROM app.proposals WHERE proposal_id = CAST(:pid AS uuid);"), {"pid": prop_id})
            if pool_id:
                conn.execute(text("DELETE FROM app.budget_pools WHERE pool_id = CAST(:pid AS uuid);"), {"pid": pool_id})
            if rec_run_ids:
                conn.execute(text("DELETE FROM core.recommendation_runs WHERE run_id = ANY(:rids);"), {"rids": rec_run_ids})
            if station_ids:
                conn.execute(text("DELETE FROM core.station_source_links WHERE station_id = ANY(:sids);"), {"sids": station_ids})
                conn.execute(text("DELETE FROM core.charger_units WHERE station_id = ANY(:sids);"), {"sids": station_ids})
                conn.execute(text("DELETE FROM core.stations WHERE station_id = ANY(:sids);"), {"sids": station_ids})
        if alloc_id:
            shutil.rmtree(REPO_ROOT / "data_lake" / "dprs" / alloc_id, ignore_errors=True)
        from evplan.recsys.service_helpers import invalidate_supply_cache

        invalidate_supply_cache(mh_state_id)
