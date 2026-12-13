"""A-01, A-02, X-01, X-02: FastAPI 36-state API contract, error handling & end-to-end tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from evplan.api import create_app

CLIENT = TestClient(create_app(tier="REAL"))


def test_a01_health_quality_gaps_maps_and_weights() -> None:
    h = CLIENT.get("/v1/health")
    assert h.status_code == 200
    hd = h.json()
    assert hd["status"] == "ok"
    assert hd["n_states"] == 36
    assert hd["n_existing_stations"] > 20_000

    q = CLIENT.get("/v1/data/quality")
    assert q.status_code == 200
    assert q.json()["tier"] == "REAL"

    g = CLIENT.get("/v1/gaps/states")
    assert g.status_code == 200
    gd = g.json()
    assert gd["n_states"] == 36

    top_state = gd["states"][0]["state_code"]
    cg = CLIENT.get(f"/v1/gaps/states/{top_state}/cities")
    assert cg.status_code == 200
    assert cg.json()["count"] >= 1

    m = CLIENT.get("/v1/map/accessibility")
    assert m.status_code == 200
    assert len(m.json()["features"]) == 36

    ch = CLIENT.get("/v1/map/chargers?limit=50")
    assert ch.status_code == 200
    assert ch.json()["count"] == 50

    w = CLIENT.get("/v1/methods/weights?setting=urban")
    assert w.status_code == 200
    wd = w.json()
    assert abs(sum(wd["h4_final"].values()) - 1.0) < 1e-5


def test_a02_error_status_codes_on_bad_inputs() -> None:
    bad_plan = CLIENT.post("/v1/plans", json={"budget_inr_cr": -50.0})
    assert bad_plan.status_code == 422

    missing_plan = CLIENT.get("/v1/plans/nonexistent_id")
    assert missing_plan.status_code == 404

    missing_state = CLIENT.get("/v1/gaps/states/NO_SUCH_STATE/cities")
    assert missing_state.status_code == 422

    missing_nb = CLIENT.get("/v1/experiments/NB_DOES_NOT_EXIST")
    assert missing_nb.status_code == 404


def test_x01_x02_end_to_end_36state_plan_drilldown_ledger_and_scenarios() -> None:
    p_resp = CLIENT.post(
        "/v1/plans",
        json={
            "budget_inr_cr": 200.0,
            "scenario": "base",
            "alpha": 1.0,
            "state_max_share": 0.35,
            "tier": "REAL",
            "max_cities_per_state": 2,
        },
    )
    assert p_resp.status_code == 200
    plan_data = p_resp.json()
    pid = plan_data["plan_id"]
    assert plan_data["n_states"] == 36
    assert all(plan_data["invariants"].values())
    assert plan_data["n_open_sites"] >= 1

    get_p = CLIENT.get(f"/v1/plans/{pid}")
    assert get_p.status_code == 200

    st_resp = CLIENT.get(f"/v1/plans/{pid}/states")
    assert st_resp.status_code == 200
    states = st_resp.json()["states"]
    assert len(states) == 36

    funded_state = next(s["state_code"] for s in states if s["actual_spend_inr"] > 0)
    d_geo = CLIENT.get(f"/v1/map/districts?state_code={funded_state}&plan_id={pid}")
    assert d_geo.status_code == 200
    assert len(d_geo.json()["features"]) >= 1

    c_resp = CLIENT.get(f"/v1/plans/{pid}/states/{funded_state}/cities")
    assert c_resp.status_code == 200
    funded_city = next(c["city_id"] for c in c_resp.json()["cities"] if c["spend_inr"] > 0)

    s_resp = CLIENT.get(f"/v1/plans/{pid}/cities/{funded_city}/sites")
    assert s_resp.status_code == 200
    sites = s_resp.json()["sites"]
    assert len(sites) >= 1

    exp_resp = CLIENT.get(f"/v1/plans/{pid}/sites/{sites[0]['site_id']}/explain")
    assert exp_resp.status_code == 200
    assert exp_resp.json()["site_cost_inr"] > 0.0

    led_resp = CLIENT.get(f"/v1/plans/{pid}/ledger")
    assert led_resp.status_code == 200
    assert all(led_resp.json()["invariants"].values())

    cmp_resp = CLIENT.post(
        "/v1/scenarios/compare",
        json={
            "budget_inr_cr": 150.0,
            "scenarios": ["low", "high"],
            "alphas": [0.0, 1.0],
            "tier": "REAL",
        },
    )
    assert cmp_resp.status_code == 200
    assert len(cmp_resp.json()["comparisons"]) == 4
