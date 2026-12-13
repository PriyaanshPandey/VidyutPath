"""Forecast Engine integration tests: artifact parity, 36-state matching, charger need & API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from evplan.api import create_app
from evplan.config import load_config
from evplan.data import load_all
from evplan.forecast import (
    load_forecast_bundle,
    map_forecast_states_to_adm1,
    predict_charger_needs,
    state_growth_multipliers,
)


def test_forecast_engine_parity_and_charger_need() -> None:
    cfg = load_config()
    bundle = load_all(cfg, tier="REAL", use_cache=True)
    fc = load_forecast_bundle(cfg)

    fc_states = sorted(
        [str(s) for s in fc.forecasts_state["state"].unique() if str(s) != "All India"]
    )
    mapping = map_forecast_states_to_adm1(fc_states, bundle.admin_boundaries)
    assert len(mapping) == 36

    m2026 = state_growth_multipliers(fc, bundle.admin_boundaries, target_year=2026, pathway="base")
    assert all(abs(v - 1.0) < 1e-9 for v in m2026.values())

    needs_df = predict_charger_needs(bundle, fc, cfg, target_year=2030, pathway="base")
    assert len(needs_df) == 36
    assert needs_df["growth_multiplier"].max() < 20.0
    assert int(needs_df["needed_total_chargers"].sum()) > 1000 * 100
    assert set(needs_df["provenance"]) == {"FCST/MODEL"}


def test_forecast_api_endpoints_and_2030_plan() -> None:
    app = create_app(tier="REAL")
    with TestClient(app) as client:
        ov = client.get("/v1/forecast/overview")
        assert ov.status_code == 200
        ov_d = ov.json()
        assert len(ov_d["states"]) == 37
        assert ov_d["national_summary"]["total_states_forecasted"] == 36

        st = client.get("/v1/forecast/state?state=All%20India&target_year=2030&pathway=base")
        assert st.status_code == 200
        st_d = st.json()
        assert st_d["kpis"]["target_stock"] > st_d["kpis"]["last_actual_stock"]
        assert len(st_d["history"]) > 100
        assert len(st_d["forecast"]) > 100

        nd = client.get("/v1/forecast/charger-need?target_year=2030&pathway=optimistic")
        assert nd.status_code == 200
        nd_d = nd.json()
        assert nd_d["totals"]["projected_demand_kwh_day"] > nd_d["totals"]["present_demand_kwh_day"]

        p_res = client.post(
            "/v1/plans",
            json={
                "budget_inr_cr": 250.0,
                "scenario": "base",
                "alpha": 1.0,
                "state_max_share": 0.35,
                "tier": "REAL",
                "max_cities_per_state": 3,
                "target_year": 2030,
                "forecast_pathway": "base",
            },
        )
        assert p_res.status_code == 200
        p_d = p_res.json()
        assert p_d["target_year"] == 2030
        assert all(p_d["invariants"].values())
