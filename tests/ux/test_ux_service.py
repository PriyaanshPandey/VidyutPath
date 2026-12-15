"""Tests for additive `ux_service` Control Room endpoints, RBAC, and workflow invariants."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ux_service.app import create_ux_app
from ux_service.config import UXSettings


@pytest.fixture()
def ux_client(tmp_path: Path) -> TestClient:
    """Create isolated `TestClient` backed by temp SQLite DB and fast SYNTH/REAL data."""
    root_dir = Path(__file__).resolve().parents[2]
    settings = UXSettings(
        root_dir=root_dir,
        db_path=tmp_path / "ux_test.sqlite",
        jwt_secret="test-secret-for-ux-suite-32bytes-minimum-key",
        cookie_name="vidyut_session",
        idle_timeout_sec=1800,
        demo_mode=True,
        secure_cookie=False,
        financial_year="2026-27",
    )
    app = create_ux_app(root_dir=root_dir, tier="REAL", settings=settings)
    return TestClient(app)


def test_public_control_room_and_sync_stub(ux_client: TestClient) -> None:
    meta = ux_client.get("/ux/meta")
    assert meta.status_code == 200
    m_data = meta.json()
    assert 2026 in m_data["years"]
    assert m_data["horizon_year"] >= 2030
    assert m_data["total_states"] == 36

    nat = ux_client.get("/ux/summary?level=national&year=2026&scenario=base")
    assert nat.status_code == 200
    n_data = nat.json()
    assert n_data["evs"] > 1_000_000
    assert "chargers_by_type" in n_data

    fc_2030 = ux_client.get("/ux/summary?level=national&year=2030&scenario=high")
    assert fc_2030.status_code == 200
    assert fc_2030.json()["evs"] > n_data["evs"]

    geo = ux_client.get("/ux/geo/state?year=2026&scenario=base")
    assert geo.status_code == 200
    assert len(geo.json()["features"]) == 36

    sync = ux_client.post("/ux/sync")
    assert sync.status_code == 202
    assert sync.json()["enabled"] is False


def test_role_guards_enforce_403_for_public_and_cross_state(ux_client: TestClient) -> None:
    # Signed-out public requests on officer endpoints MUST return 403
    assert ux_client.get("/ux/proposals").status_code == 403
    assert (
        ux_client.post(
            "/ux/allocations/preview",
            json={"budget_inr_cr": 500.0},
        ).status_code
        == 403
    )

    # Sign in as MH State Officer
    r_login = ux_client.post(
        "/ux/auth/login",
        json={"username": "state_mh", "password": "VidyutState@2026"},
    )
    assert r_login.status_code == 200
    assert r_login.json()["user"]["iso_code"] == "MH"

    # MH officer cannot open Karnataka workspace, write KA proposal, or access Central allocate
    assert ux_client.get("/ux/state-plans/KA").status_code == 403
    assert (
        ux_client.post(
            "/ux/proposals",
            json={"state_code": "KA", "ask_inr_cr": 120.0},
        ).status_code
        == 403
    )
    assert (
        ux_client.post("/ux/allocations/preview", json={"budget_inr_cr": 500.0}).status_code == 403
    )


def test_end_to_end_proposal_allocation_plan_and_override_workflow(ux_client: TestClient) -> None:
    # 1. MH Officer creates draft -> inspects doc -> submits
    assert (
        ux_client.post(
            "/ux/auth/login",
            json={"username": "state_mh", "password": "VidyutState@2026"},
        ).status_code
        == 200
    )
    draft = ux_client.post(
        "/ux/proposals",
        json={
            "state_code": "MH",
            "scope_mode": "ALL_DISTRICTS",
            "ask_inr_cr": 180.0,
            "narrative_summary": "Close expressway & urban fast-charging gaps across Maharashtra.",
        },
    )
    assert draft.status_code == 201
    prop_id = draft.json()["proposal"]["id"]

    sub = ux_client.post(f"/ux/proposals/{prop_id}/submit")
    assert sub.status_code == 200
    assert sub.json()["proposal"]["reference_no"].startswith("MH/EVI/")
    assert sub.json()["proposal"]["status"] == "SUBMITTED"
    assert len(sub.json()["doc_hash"]) == 64

    doc = ux_client.get(f"/ux/proposals/{prop_id}/document")
    assert doc.status_code == 200
    assert len(doc.json()["document"]["district_table"]) > 0

    # 2. Central Officer logs in -> sees MH proposal -> previews & confirms ₹500 Cr allocation
    ux_client.post("/ux/auth/logout")
    assert (
        ux_client.post(
            "/ux/auth/login",
            json={"username": "central_mhi", "password": "VidyutCentral@2026"},
        ).status_code
        == 200
    )
    inbox = ux_client.get("/ux/proposals").json()["proposals"]
    assert any(p["iso_code"] == "MH" and p["status"] == "SUBMITTED" for p in inbox)

    prev = ux_client.post(
        "/ux/allocations/preview",
        json={"budget_inr_cr": 500.0, "alpha": 1.0, "respect_proposal_caps": True},
    )
    assert prev.status_code == 200
    p_data = prev.json()
    assert p_data["invariants"]["sum_le_budget"] is True
    assert p_data["invariants"]["each_le_ask"] is True

    conf = ux_client.post(
        "/ux/allocations",
        json={"budget_inr_cr": 500.0, "alpha": 1.0, "respect_proposal_caps": True},
    )
    assert conf.status_code == 200

    # 3. MH Officer logs back in -> confirms site plan -> performs site status + replacement override
    ux_client.post("/ux/auth/logout")
    ux_client.post(
        "/ux/auth/login",
        json={"username": "state_mh", "password": "VidyutState@2026"},
    )
    sp_res = ux_client.get("/ux/state-plans/MH")
    assert sp_res.status_code == 200
    sites = sp_res.json()["options"]["ranked_sites"]
    assert len(sites) > 0
    first_site = sites[0]

    cf_plan = ux_client.post(
        "/ux/state-plans/MH/confirm",
        json={"selected_districts": [], "selected_site_ids": [first_site["site_id"]]},
    )
    assert cf_plan.status_code == 200
    assert cf_plan.json()["confirmed_sites"] == 1

    ov_check = ux_client.post(
        "/ux/overrides/check",
        json={
            "state_code": "MH",
            "city_id": first_site["city_id"],
            "district_name": first_site["district_name"],
            "original_site_id": first_site["site_id"],
            "new_lat": first_site["lat"] + 0.01,
            "new_lon": first_site["lon"] + 0.01,
            "orig_lat": first_site["lat"],
            "orig_lon": first_site["lon"],
            "orig_marginal_kwh": first_site["marginal_sigma_kwh"],
        },
    )
    assert ov_check.status_code == 200
    assert "delta_served_kwh" in ov_check.json()

    ov_sub = ux_client.post(
        f"/ux/sites/{first_site['site_id']}/override",
        json={
            "state_code": "MH",
            "city_id": first_site["city_id"],
            "district_name": first_site["district_name"],
            "original_site_id": first_site["site_id"],
            "new_lat": first_site["lat"] + 0.01,
            "new_lon": first_site["lon"] + 0.01,
            "orig_lat": first_site["lat"],
            "orig_lon": first_site["lon"],
            "orig_marginal_kwh": first_site["marginal_sigma_kwh"],
            "reason_category": "land",
            "reason_note": "Parcel encumbered; shifted 1.4km along highway shoulder.",
        },
    )
    assert ov_sub.status_code == 200
    assert ov_sub.json()["flagged_central"] is True


def test_relocate_mode_budget_guard_and_reset(ux_client: TestClient) -> None:
    # Login as KA State Officer, submit small ask, Central allocates ₹20 Cr
    assert (
        ux_client.post(
            "/ux/auth/login",
            json={"username": "state_ka", "password": "VidyutState@2026"},
        ).status_code
        == 200
    )
    p_res = ux_client.post(
        "/ux/proposals",
        json={
            "state_code": "KA",
            "scope_mode": "ALL_DISTRICTS",
            "ask_inr_cr": 150.0,
            "narrative_summary": "Karnataka zero-disparity EV charging plan.",
        },
    )
    assert p_res.status_code == 201
    prop_id = p_res.json()["proposal"]["id"]
    assert ux_client.post(f"/ux/proposals/{prop_id}/submit").status_code == 200

    ux_client.post("/ux/auth/logout")
    assert (
        ux_client.post(
            "/ux/auth/login",
            json={"username": "central_mhi", "password": "VidyutCentral@2026"},
        ).status_code
        == 200
    )
    assert (
        ux_client.post(
            "/ux/allocations",
            json={
                "budget_inr_cr": 200.0,
                "alpha": 1.0,
                "respect_proposal_caps": True,
                "state_overrides_cr": {"KA": 5.0},
            },
        ).status_code
        == 200
    )

    ux_client.post("/ux/auth/logout")
    assert (
        ux_client.post(
            "/ux/auth/login",
            json={"username": "state_ka", "password": "VidyutState@2026"},
        ).status_code
        == 200
    )
    sp = ux_client.get("/ux/state-plans/KA").json()
    assert sp["allocated_inr_cr"] == pytest.approx(5.0, abs=0.05)
    sites = sp["options"]["ranked_sites"]
    assert len(sites) >= 2

    # Trying to confirm all sites exceeding ₹5 Cr allocation should return 400
    all_ids = [s["site_id"] for s in sites]
    total_spend_cr = sum(s["spend_inr"] for s in sites) / 1e7
    if total_spend_cr > 5.05:
        over = ux_client.post(
            "/ux/state-plans/KA/confirm",
            json={"selected_districts": [], "selected_site_ids": all_ids},
        )
        assert over.status_code == 400

    # Confirm top open sites within budget
    open_ids = [s["site_id"] for s in sites if s["is_open"]]
    assert len(open_ids) >= 1
    ok_conf = ux_client.post(
        "/ux/state-plans/KA/confirm",
        json={"selected_districts": [], "selected_site_ids": open_ids[:1]},
    )
    assert ok_conf.status_code == 200

    # Relocate mode keeps status "Planned" and persists coordinates into state-plans
    target = next(s for s in sites if s["site_id"] == open_ids[0])
    new_lat = round(target["lat"] + 0.005, 5)
    new_lon = round(target["lon"] + 0.005, 5)
    reloc = ux_client.post(
        f"/ux/sites/{target['site_id']}/override",
        json={
            "state_code": "KA",
            "city_id": target["city_id"],
            "district_name": target["district_name"],
            "original_site_id": target["site_id"],
            "new_lat": new_lat,
            "new_lon": new_lon,
            "orig_lat": target["lat"],
            "orig_lon": target["lon"],
            "orig_marginal_kwh": target["marginal_sigma_kwh"],
            "reason_category": "land",
            "reason_note": "Moved to municipal parking parcel",
            "mode": "relocate",
        },
    )
    assert reloc.status_code == 200

    tracked = ux_client.get("/ux/sites/KA").json()["sites"]
    t_row = next(t for t in tracked if t["site_id"] == target["site_id"])
    assert t_row["status"] == "Planned"
    assert t_row["lat"] == pytest.approx(new_lat, abs=1e-4)

    sp_after = ux_client.get("/ux/state-plans/KA").json()
    s_after = next(s for s in sp_after["options"]["ranked_sites"] if s["site_id"] == target["site_id"])
    assert s_after["is_relocated"] is True
    assert s_after["lat"] == pytest.approx(new_lat, abs=1e-4)

    # Reset restores original location
    rst = ux_client.delete(f"/ux/sites/{target['site_id']}/override")
    assert rst.status_code == 200
    sp_reset = ux_client.get("/ux/state-plans/KA").json()
    s_reset = next(s for s in sp_reset["options"]["ranked_sites"] if s["site_id"] == target["site_id"])
    assert not s_reset.get("is_relocated")
    assert s_reset["lat"] == pytest.approx(target["lat"], abs=1e-4)
