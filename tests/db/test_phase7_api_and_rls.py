"""Phase 7 tests: JWT auth, RBAC, PostgreSQL RLS direct-SQL enforcement, workflow/audit, and /v1/ shapes."""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from api.app import create_app
from db.connection import get_engine

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env", override=False)

CLIENT = TestClient(create_app(tier="REAL"))


def _login(email: str, password: str) -> dict[str, object]:
    r = CLIENT.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return dict(r.json())


def _hdr(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_openapi_swagger_and_public_core_endpoints() -> None:
    docs = CLIENT.get("/docs")
    assert docs.status_code == 200
    spec = CLIENT.get("/openapi.json")
    assert spec.status_code == 200
    paths = set(spec.json()["paths"].keys())
    expected_paths = {
        "/auth/login",
        "/auth/refresh",
        "/stations",
        "/stations/{station_id}",
        "/ev/summary",
        "/proposals",
        "/proposals/{proposal_id}/submit",
        "/mhi/proposals",
        "/mhi/budget-pool",
        "/mhi/allocations",
        "/state/allocation",
        "/sites",
        "/sites/{site_id}/status",
        "/data/quality",
        "/v1/health",
        "/v1/forecast/state",
    }
    assert expected_paths <= paths

    st_list = CLIENT.get("/stations?state=Maharashtra&limit=5&offset=0")
    assert st_list.status_code == 200
    sd = st_list.json()
    assert sd["total"] > 1000
    assert len(sd["stations"]) == 5

    first_sid = sd["stations"][0]["station_id"]
    st_one = CLIENT.get(f"/stations/{first_sid}")
    assert st_one.status_code == 200
    assert st_one.json()["station_id"] == first_sid

    st_gj = CLIENT.get("/stations?bbox=72.75,18.90,73.00,19.30&format=geojson&limit=10")
    assert st_gj.status_code == 200
    gj = st_gj.json()
    assert gj["type"] == "FeatureCollection"
    assert len(gj["features"]) >= 1

    ev_sum = CLIENT.get("/ev/summary?state=Maharashtra&district=Mumbai%20Suburban")
    assert ev_sum.status_code == 200
    ed = ev_sum.json()
    assert ed["total_evs"] > 10_000
    assert len(ed["by_category"]) >= 1

    dq = CLIENT.get("/data/quality")
    assert dq.status_code == 200
    assert dq.json()["report_path"] == "data/quality/latest_data_quality_report.json"


def test_v1_endpoints_preserve_exact_json_shapes() -> None:
    mh_id = CLIENT.get("/v1/gaps/states").json()["states"][0]["state_code"]

    checks: list[tuple[str, set[str]]] = [
        (
            "/v1/health",
            {
                "status",
                "version",
                "snapshot_id",
                "snapshot_date",
                "n_states",
                "n_existing_stations",
                "n_valid_charger_units",
            },
        ),
        (
            "/v1/data/quality",
            {
                "tier",
                "snapshot_id",
                "snapshot_date",
                "quality_report",
                "quarantine_counts",
                "dedup_conflicts",
            },
        ),
        ("/v1/gaps/states", {"n_states", "states"}),
        (f"/v1/gaps/states/{mh_id}/cities", {"state_code", "count", "cities"}),
        ("/v1/map/chargers?limit=2", {"count", "stations"}),
        ("/v1/map/traffic", {"count", "plazas"}),
        ("/v1/map/accessibility", {"type", "features"}),
        (f"/v1/map/districts?state_code={mh_id}", {"type", "features"}),
        (
            "/v1/forecast/overview",
            {
                "states",
                "national_summary",
                "state_metrics",
                "leaderboard",
                "geo_coverage",
                "best_params",
            },
        ),
        (
            "/v1/forecast/state?state=All%20India&target_year=2030&pathway=base",
            {
                "state",
                "target_year",
                "pathway",
                "kpis",
                "history",
                "forecast",
                "annual_table",
                "districts",
            },
        ),
        (
            "/v1/forecast/charger-need?target_year=2030&pathway=base",
            {"target_year", "pathway", "totals", "states"},
        ),
    ]
    for url, req_keys in checks:
        resp = CLIENT.get(url)
        assert resp.status_code == 200, f"{url} returned {resp.status_code}: {resp.text}"
        assert req_keys <= set(resp.json().keys()), f"Missing keys on {url}"

    st_row_keys = {
        "state_code",
        "state_name",
        "active_evs",
        "demand_kwh_day",
        "existing_stations",
        "existing_supply_kwh_day",
        "supply_LEV",
        "supply_LMV",
        "supply_HD",
        "unmet_kwh_day",
        "g_cap",
        "demand_LEV",
        "demand_LMV",
        "demand_HD",
        "provenance",
    }
    assert st_row_keys <= set(CLIENT.get("/v1/gaps/states").json()["states"][0].keys())


def test_auth_refresh_rbac_rls_and_workflow_end_to_end() -> None:
    pw_mhi = os.environ["DEMO_MHI_PASSWORD"]
    pw_mh = os.environ["DEMO_STATE_MH_PASSWORD"]
    pw_ka = os.environ["DEMO_STATE_KA_PASSWORD"]
    pw_admin = os.environ["DEMO_ADMIN_PASSWORD"]

    tok_mhi = _login("mhi.officer@urjax.gov.in", pw_mhi)
    tok_mh = _login("nodal.mh@urjax.gov.in", pw_mh)
    tok_ka = _login("nodal.ka@urjax.gov.in", pw_ka)
    tok_adm = _login("admin@urjax.gov.in", pw_admin)

    mh_access = str(tok_mh["access_token"])
    ka_access = str(tok_ka["access_token"])
    mhi_access = str(tok_mhi["access_token"])
    adm_access = str(tok_adm["access_token"])

    mh_state_id = str(tok_mh["user"]["state_id"])  # type: ignore[index]
    ka_state_id = str(tok_ka["user"]["state_id"])  # type: ignore[index]

    # Refresh token flow + wrong-type rejections
    assert CLIENT.get("/proposals", headers=_hdr(str(tok_mh["refresh_token"]))).status_code == 401
    assert CLIENT.post("/auth/refresh", json={"refresh_token": mh_access}).status_code == 401
    ref = CLIENT.post("/auth/refresh", json={"refresh_token": tok_mh["refresh_token"]})
    assert ref.status_code == 200
    assert ref.json()["access_token"]

    eng = get_engine()
    created_prop_ids: list[str] = []
    created_pool_ids: list[str] = []
    created_alloc_ids: list[str] = []
    created_site_ids: list[str] = []
    created_station_ids: list[str] = []
    created_user_ids: list[str] = []

    try:
        # 1. State KA creates a draft proposal
        ka_prop = CLIENT.post(
            "/proposals",
            headers=_hdr(ka_access),
            json={
                "fiscal_year": "2026-27",
                "requested_amount": 1500000.0,
                "payload": {"test": True},
            },
        )
        assert ka_prop.status_code == 201, ka_prop.text
        ka_pid = ka_prop.json()["proposal_id"]
        created_prop_ids.append(ka_pid)

        # 2. State MH CANNOT read, edit, or submit State KA's proposal (API level -> 403/404)
        assert CLIENT.get(f"/proposals/{ka_pid}", headers=_hdr(mh_access)).status_code in (403, 404)
        assert CLIENT.patch(
            f"/proposals/{ka_pid}",
            headers=_hdr(mh_access),
            json={"requested_amount": 999.0},
        ).status_code in (403, 404)
        assert CLIENT.post(f"/proposals/{ka_pid}/submit", headers=_hdr(mh_access)).status_code in (
            403,
            404,
        )
        assert (
            CLIENT.get(
                f"/state/allocation?state_id={ka_state_id}", headers=_hdr(mh_access)
            ).status_code
            == 403
        )

        # 3. Direct SQL under PostgreSQL RLS as State MH cannot read or modify State KA's proposal
        with eng.begin() as conn:
            conn.execute(text("SET LOCAL ROLE urjax_app;"))
            conn.execute(text("SELECT set_config('app.current_role', 'state', true);"))
            conn.execute(
                text("SELECT set_config('app.current_state_id', :sid, true);"),
                {"sid": mh_state_id},
            )
            seen = conn.execute(
                text(
                    "SELECT proposal_id FROM app.proposals WHERE proposal_id = CAST(:pid AS uuid);"
                ),
                {"pid": ka_pid},
            ).fetchall()
            assert seen == []

            upd = conn.execute(
                text(
                    "UPDATE app.proposals SET requested_amount = 1 WHERE proposal_id = CAST(:pid AS uuid);"
                ),
                {"pid": ka_pid},
            )
            assert upd.rowcount == 0

            with pytest.raises(ProgrammingError):
                conn.execute(
                    text(
                        """
                        INSERT INTO app.proposals (
                            proposal_id, state_id, fiscal_year, requested_amount, status, payload
                        )
                        VALUES (
                            CAST(:pid AS uuid), :ka_sid, '2026-27', 100, 'draft', '{}'::jsonb
                        );
                        """
                    ),
                    {"pid": str(uuid.uuid4()), "ka_sid": ka_state_id},
                )

        # 4. MHI can see ALL states' proposals, CANNOT create or edit a state's draft proposal
        mhi_props = CLIENT.get("/mhi/proposals", headers=_hdr(mhi_access))
        assert mhi_props.status_code == 200
        mhi_d = mhi_props.json()
        assert len(mhi_d["by_state"]) >= 2
        assert any(p["proposal_id"] == ka_pid for p in mhi_d["proposals"])

        assert (
            CLIENT.post(
                "/proposals",
                headers=_hdr(mhi_access),
                json={"fiscal_year": "2026-27", "requested_amount": 500.0, "payload": {}},
            ).status_code
            == 403
        )
        assert (
            CLIENT.patch(
                f"/proposals/{ka_pid}",
                headers=_hdr(mhi_access),
                json={"requested_amount": 1.0},
            ).status_code
            == 403
        )
        assert (
            CLIENT.post(f"/proposals/{ka_pid}/submit", headers=_hdr(mhi_access)).status_code == 403
        )

        # Direct SQL RLS also blocks MHI modifying a draft proposal
        with eng.begin() as conn:
            conn.execute(text("SET LOCAL ROLE urjax_app;"))
            conn.execute(text("SELECT set_config('app.current_role', 'mhi', true);"))
            conn.execute(text("SELECT set_config('app.current_state_id', '', true);"))
            upd_mhi = conn.execute(
                text(
                    "UPDATE app.proposals SET status = 'accepted' WHERE proposal_id = CAST(:pid AS uuid);"
                ),
                {"pid": ka_pid},
            )
            assert upd_mhi.rowcount == 0

        # 5. KA edits & submits proposal -> MHI creates pool & allocation -> KA checks allocation & creates/completes site
        upd_ok = CLIENT.patch(
            f"/proposals/{ka_pid}",
            headers=_hdr(ka_access),
            json={"requested_amount": 2000000.0},
        )
        assert upd_ok.status_code == 200
        assert upd_ok.json()["requested_amount"] == 2000000.0

        sub_ok = CLIENT.post(f"/proposals/{ka_pid}/submit", headers=_hdr(ka_access))
        assert sub_ok.status_code == 200
        assert sub_ok.json()["status"] == "submitted"

        pool_res = CLIENT.post(
            "/mhi/budget-pool",
            headers=_hdr(mhi_access),
            json={"fiscal_year": "2026-27", "total_amount": 10000000.0},
        )
        assert pool_res.status_code == 201
        pool_id = pool_res.json()["pool_id"]
        created_pool_ids.append(pool_id)

        alloc_res = CLIENT.post(
            "/mhi/allocations",
            headers=_hdr(mhi_access),
            json={
                "pool_id": pool_id,
                "proposal_id": ka_pid,
                "state_id": ka_state_id,
                "approved_amount": 1800000.0,
            },
        )
        assert alloc_res.status_code == 201
        alloc_id = alloc_res.json()["allocation_id"]
        created_alloc_ids.append(alloc_id)

        ka_alloc = CLIENT.get("/state/allocation", headers=_hdr(ka_access))
        assert ka_alloc.status_code == 200
        assert ka_alloc.json()["total_approved_amount"] >= 1800000.0

        site_res = CLIENT.post(
            "/sites",
            headers=_hdr(ka_access),
            json={"allocation_id": alloc_id, "latitude": 12.9716, "longitude": 77.5946},
        )
        assert site_res.status_code == 201
        site_id = site_res.json()["site_id"]
        created_site_ids.append(site_id)

        # MH cannot mutate KA's site
        assert CLIENT.patch(
            f"/sites/{site_id}/status",
            headers=_hdr(mh_access),
            json={"status": "approved"},
        ).status_code in (403, 404)

        # KA transitions site step-by-step: shortlisted -> approved -> under_construction -> completed
        assert (
            CLIENT.patch(
                f"/sites/{site_id}/status",
                headers=_hdr(ka_access),
                json={"status": "approved"},
            ).status_code
            == 200
        )
        assert (
            CLIENT.patch(
                f"/sites/{site_id}/status",
                headers=_hdr(ka_access),
                json={"status": "under_construction"},
            ).status_code
            == 200
        )
        comp_res = CLIENT.patch(
            f"/sites/{site_id}/status",
            headers=_hdr(ka_access),
            json={"status": "completed", "station_name": "Test Bengaluru Completed Hub"},
        )
        assert comp_res.status_code == 200
        cd = comp_res.json()
        assert cd["status"] == "completed"
        assert cd["station_id"] is not None
        created_station_ids.append(cd["station_id"])

        # 6. Admin user creation + disable check
        assert CLIENT.get("/admin/users", headers=_hdr(mh_access)).status_code == 403
        temp_email = f"temp_{uuid.uuid4().hex[:8]}@urjax.gov.in"
        u_res = CLIENT.post(
            "/admin/users",
            headers=_hdr(adm_access),
            json={
                "email": temp_email,
                "password": "Temp_User_Pass_123!",
                "role": "state",
                "state_id": mh_state_id,
                "full_name": "Temp Test User",
            },
        )
        assert u_res.status_code == 201
        temp_uid = u_res.json()["user_id"]
        created_user_ids.append(temp_uid)

        dis_res = CLIENT.patch(
            f"/admin/users/{temp_uid}",
            headers=_hdr(adm_access),
            json={"is_active": False},
        )
        assert dis_res.status_code == 200
        assert (
            CLIENT.post(
                "/auth/login",
                json={"email": temp_email, "password": "Temp_User_Pass_123!"},
            ).status_code
            == 401
        )

        # 7. Verify writes were audited in app.audit_log
        with eng.connect() as conn:
            audit_actions = {
                str(r[0])
                for r in conn.execute(
                    text(
                        "SELECT DISTINCT action FROM app.audit_log "
                        "WHERE entity_id = ANY(:eids) OR action = 'login';"
                    ),
                    {"eids": [ka_pid, pool_id, alloc_id, site_id, temp_uid]},
                ).fetchall()
            }
            assert {
                "login",
                "create_proposal",
                "update_proposal",
                "submit_proposal",
                "create_budget_pool",
                "create_allocation",
                "create_site",
                "update_site_status",
                "create_user",
                "update_user",
            } <= audit_actions
    finally:
        with eng.begin() as conn:
            eids = (
                created_prop_ids
                + created_pool_ids
                + created_alloc_ids
                + created_site_ids
                + created_user_ids
            )
            if eids:
                conn.execute(
                    text("DELETE FROM app.audit_log WHERE entity_id = ANY(:eids);"), {"eids": eids}
                )
            if created_site_ids:
                conn.execute(
                    text("DELETE FROM app.sites WHERE site_id = ANY(CAST(:sids AS uuid[]));"),
                    {"sids": created_site_ids},
                )
            if created_station_ids:
                conn.execute(
                    text("DELETE FROM core.stations WHERE station_id = ANY(:sids);"),
                    {"sids": created_station_ids},
                )
            if created_alloc_ids:
                conn.execute(
                    text("DELETE FROM app.jobs WHERE payload->>'allocation_id' = ANY(:aids);"),
                    {"aids": created_alloc_ids},
                )
            if created_site_ids:
                conn.execute(
                    text("DELETE FROM app.jobs WHERE payload->>'site_id' = ANY(:sids);"),
                    {"sids": created_site_ids},
                )
            if created_alloc_ids:
                conn.execute(
                    text(
                        "DELETE FROM app.allocations WHERE allocation_id = ANY(CAST(:aids AS uuid[]));"
                    ),
                    {"aids": created_alloc_ids},
                )
            if created_pool_ids:
                conn.execute(
                    text(
                        "DELETE FROM app.budget_pools WHERE pool_id = ANY(CAST(:pids AS uuid[]));"
                    ),
                    {"pids": created_pool_ids},
                )
            if created_prop_ids:
                conn.execute(
                    text(
                        "DELETE FROM app.proposals WHERE proposal_id = ANY(CAST(:prids AS uuid[]));"
                    ),
                    {"prids": created_prop_ids},
                )
            if created_user_ids:
                conn.execute(
                    text("DELETE FROM app.audit_log WHERE user_id = ANY(CAST(:uids AS uuid[]));"),
                    {"uids": created_user_ids},
                )
                conn.execute(
                    text("DELETE FROM app.users WHERE user_id = ANY(CAST(:uids AS uuid[]));"),
                    {"uids": created_user_ids},
                )
