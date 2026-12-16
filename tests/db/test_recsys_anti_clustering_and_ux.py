"""End-to-end tests for RecSys v2 anti-clustering, 100%-disparity proposal, and UX v2 wiring."""

from __future__ import annotations

import math
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from evplan.recsys.optimizer_v2 import run_state_placement_v2
from evplan.recsys.proposal_v2 import build_zero_disparity_proposal
from ux_service.app import create_ux_app
from ux_service.config import UXSettings


def _min_pairwise_m(pts: list[tuple[float, float]]) -> float:
    if len(pts) < 2:
        return float("inf")
    best = float("inf")
    for i in range(len(pts)):
        lat1, lon1 = pts[i]
        cos_l = math.cos(math.radians(lat1))
        for j in range(i + 1, len(pts)):
            d = math.hypot((lat1 - pts[j][0]) * 111320.0, (lon1 - pts[j][1]) * 111320.0 * cos_l)
            if d < best:
                best = d
    return best


def test_zero_disparity_proposal_kerala_invariants() -> None:
    """Pre-sanction 100%-disparity proposal uses real candidates_v2 cleanly with zero spillover."""
    res = build_zero_disparity_proposal("KL", horizon_year=2027, scenario="base")
    assert res.total_need_inr_cr > 20.0
    assert len(res.proposed_sites) > 100
    assert len(res.candidate_pool) >= 200
    assert res.policy_gaps_closed > 400

    # No synthetic centroid fallbacks & no adjacent-state district spillover
    site_ids = [s.site_id for s in res.proposed_sites]
    assert not any("HUB01" in sid for sid in site_ids)
    dist_names = {s.district for s in res.proposed_sites}
    assert len(dist_names) == 14
    for bad_dist in ("Kanniyakumari", "Coimbatore", "Dakshina Kannada", "Mysore"):
        assert bad_dist not in dist_names

    # Minimum spacing respected across all proposed pins & conservation across district needs
    min_d = _min_pairwise_m([(s.lat, s.lon) for s in res.proposed_sites])
    assert min_d >= 1150.0
    assert sum(d.full_need_inr_cr for d in res.districts) == pytest.approx(res.total_need_inr_cr, abs=0.35)


def test_post_sanction_anti_clustering_and_equity_kerala() -> None:
    """Post-sanction optimizer spreads ₹19.9 Cr fairly across Kerala districts with >=1.2 km spacing."""
    res = run_state_placement_v2("KL", 199_000_000.0, horizon_year=2027, scenario="base", persist=False)
    assert res.total_spend_inr <= 199_000_000.0 + 1.0
    assert len(res.sites) >= 80
    assert res.stage_a_sites > 0 and res.stage_b_sites >= 30

    by_dist = Counter(s.district for s in res.sites)
    assert len(by_dist) >= 12, f"Expected >=12 funded districts, got {len(by_dist)}: {dict(by_dist)}"

    spend_by_dist = {d["district_name"]: float(d["estimated_spend_inr"]) for d in res.recommended_districts}
    max_share = max(spend_by_dist.values()) / max(1.0, res.total_spend_inr)
    assert max_share <= 0.25, f"Over-concentrated district share: {max_share:.3f}"

    min_d = _min_pairwise_m([(s.lat, s.lon) for s in res.sites])
    assert min_d >= 1190.0, f"Pairwise distance too small: {min_d:.1f}m"


def test_post_sanction_anti_clustering_small_state_goa() -> None:
    """Small (<5 district) state Goa balances North/South Goa and reaches interior (east of 73.90 E)."""
    res = run_state_placement_v2("GA", 36_400_000.0, horizon_year=2027, scenario="base", persist=False)
    assert res.total_spend_inr <= 36_400_000.0 + 1.0
    assert len(res.sites) >= 8

    by_dist = Counter(s.district for s in res.sites)
    assert set(by_dist.keys()) == {"North Goa", "South Goa"}, f"Expected both Goa districts, got {dict(by_dist)}"

    ng_east = [s for s in res.sites if s.district == "North Goa" and s.lon > 73.90]
    assert len(ng_east) >= 1, "North Goa sites must reach interior east of 73.90 E"

    min_d = _min_pairwise_m([(s.lat, s.lon) for s in res.sites])
    assert min_d >= 1190.0, f"Goa pairwise distance too small: {min_d:.1f}m"


def test_post_sanction_anti_clustering_large_state_maharashtra() -> None:
    """Large state Maharashtra spreads ₹25 Cr broadly across >=30 districts without metro clustering."""
    res = run_state_placement_v2("MH", 250_000_000.0, horizon_year=2027, scenario="base", persist=False)
    assert res.total_spend_inr <= 250_000_000.0 + 1.0
    assert len(res.sites) >= 100

    by_dist = Counter(s.district for s in res.sites)
    assert len(by_dist) >= 30, f"Expected >=30 funded MH districts, got {len(by_dist)}: {dict(by_dist)}"

    spend_by_dist = {d["district_name"]: float(d["estimated_spend_inr"]) for d in res.recommended_districts}
    max_share = max(spend_by_dist.values()) / max(1.0, res.total_spend_inr)
    assert max_share <= 0.25, f"Over-concentrated MH district share: {max_share:.3f}"

    min_d = _min_pairwise_m([(s.lat, s.lon) for s in res.sites])
    assert min_d >= 1190.0, f"MH pairwise distance too small: {min_d:.1f}m"


def test_ux_state_plan_and_policy_gaps_endpoint_returns_recsys_v2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """UX StateWorkspace API endpoints serve RecSys v2 proposal, spread recommendations, chargers, and policy gaps."""
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    root_dir = Path(__file__).resolve().parents[2]
    settings = UXSettings(
        root_dir=root_dir,
        db_path=tmp_path / "ux_v2_test.sqlite",
        jwt_secret="test-secret-for-ux-v2-suite-32bytes-minimum",
        cookie_name="vidyut_session",
        idle_timeout_sec=1800,
        demo_mode=True,
        secure_cookie=False,
        financial_year="2026-27",
    )
    client = TestClient(create_ux_app(root_dir=root_dir, tier="REAL", settings=settings))

    # Chargers & Policy Gaps layer endpoints expose district tags for clean isolation
    ch = client.get("/ux/layers/chargers?state_code=KL")
    assert ch.status_code == 200
    ch_feats = ch.json()["features"]
    assert len(ch_feats) > 500
    assert any(bool(f["properties"].get("d")) for f in ch_feats)

    pg = client.get("/ux/layers/policy-gaps?state_code=KL")
    assert pg.status_code == 200
    assert len(pg.json()["features"]) > 100

    # Log in as Kerala officer -> pre-sanction map has proposed 0%-disparity sites + thinned candidates
    assert (
        client.post("/ux/auth/login", json={"username": "state_kl", "password": "VidyutState@2026"}).status_code
        == 200
    )
    sp_pre = client.get("/ux/state-plans/KL")
    assert sp_pre.status_code == 200
    pre_opts = sp_pre.json()["options"]
    assert pre_opts.get("engine_version") == "recsys_v2"
    pre_sites = pre_opts["ranked_sites"]
    assert any(s.get("site_role") == "proposed" for s in pre_sites)
    assert any(s.get("site_role") == "candidate" for s in pre_sites)

    # Submit proposal, Central allocates ₹19.9 Cr to KL, verify post-sanction distribution
    prop_id = client.post(
        "/ux/proposals",
        json={"state_code": "KL", "scope_mode": "ALL_DISTRICTS", "ask_inr_cr": pre_opts["full_need_inr_cr"]},
    ).json()["proposal"]["id"]
    assert client.post(f"/ux/proposals/{prop_id}/submit").status_code == 200
    client.post("/ux/auth/logout")
    assert (
        client.post("/ux/auth/login", json={"username": "central_mhi", "password": "VidyutCentral@2026"}).status_code
        == 200
    )
    assert (
        client.post(
            "/ux/allocations",
            json={
                "budget_inr_cr": 100.0,
                "alpha": 1.0,
                "respect_proposal_caps": True,
                "state_overrides_cr": {"KL": 19.9},
            },
        ).status_code
        == 200
    )
    client.post("/ux/auth/logout")
    assert (
        client.post("/ux/auth/login", json={"username": "state_kl", "password": "VidyutState@2026"}).status_code
        == 200
    )
    sp_post = client.get("/ux/state-plans/KL")
    assert sp_post.status_code == 200
    post_opts = sp_post.json()["options"]
    assert post_opts.get("engine_version") == "recsys_v2"
    open_sites = [s for s in post_opts["ranked_sites"] if s["is_open"]]
    assert len(open_sites) >= 80
    assert len({s["district_name"] for s in open_sites}) >= 12
