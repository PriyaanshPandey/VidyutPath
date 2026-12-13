"""U-06, M-02, and real-India present-data gap tests (METHODOLOGY §4.3, §4.4)."""

from __future__ import annotations

import numpy as np
from hypothesis import given
from hypothesis import strategies as st
from scipy import sparse

from evplan.config import load_config
from evplan.data import load_all
from evplan.demand import public_energy_demand, station_effective_supply
from evplan.gap import effective_service, gap_vector, requirement


@given(
    demand=st.floats(min_value=1.0, max_value=1e7),
    supply=st.floats(min_value=0.0, max_value=1e7),
)
def test_u06_g_cap_bounds_and_zero_when_sufficient(demand: float, supply: float) -> None:
    cfg = load_config()
    gv = gap_vector(
        ev_population=1000.0,
        energy_demand_kwh_day=demand,
        existing_effective_supply_kwh_day=supply,
        cov_c=0.80,
        g_acc=0.20,
        cfg=cfg,
    )
    assert 0.0 <= gv["g_cap"] <= 1.0
    if supply >= demand:
        assert gv["g_cap"] == 0.0


def test_m02_flow_lp_analytic_oracle_and_planted_flag_detection() -> None:
    cfg = load_config()
    # Cell 0: d=100, connected to J0 (a=1.0) and J1 (a=0.5)
    # Cell 1: d=100, connected only to J1 (a=0.8)
    # Supply: S_0 = 60, S_1 = 120
    # Optimal flow:
    #   Cell 0 takes 60 from J0 (a=1.0 -> 60) + up to 40 from J1 (a=0.5)
    #   Cell 1 wants 100 from J1 (a=0.8), so J1 prioritizes Cell 1 (100 -> 80) + remaining 20 to Cell 0 (20*0.5 = 10)
    #   Analytic Sigma_0 = 60*1.0 + 100*0.8 + 20*0.5 = 150.0
    a_csr = sparse.csr_matrix([[1.0, 0.5], [0.0, 0.8]], dtype=float)
    res = effective_service(np.array([100.0, 100.0]), np.array([60.0, 120.0]), a_csr)
    assert res.status == "OPTIMAL"
    assert np.isclose(res.sigma_0, 150.0, atol=1e-6)
    assert np.isclose(res.unmet_demand, 50.0, atol=1e-6)
    assert np.isclose(res.g_eff, 0.25, atol=1e-6)

    # Planted test: capacity-sufficient (S >= D) yet spatially deficient (Cov < 0.75) -> 100% detection
    planted = [
        {"d": 1000.0, "s": 1200.0, "cov": 0.40, "expected": True},
        {"d": 1000.0, "s": 1000.0, "cov": 0.60, "expected": True},
        {"d": 1000.0, "s": 500.0, "cov": 0.40, "expected": False},  # capacity deficient too
        {"d": 1000.0, "s": 1200.0, "cov": 0.90, "expected": False},  # both sufficient
    ]
    for case in planted:
        gv = gap_vector(
            ev_population=500.0,
            energy_demand_kwh_day=float(case["d"]),
            existing_effective_supply_kwh_day=float(case["s"]),
            cov_c=float(case["cov"]),
            g_acc=0.20,
            cfg=cfg,
        )
        assert gv["capacity_sufficient_spatially_deficient"] is case["expected"]

    req = requirement(1000.0, 400.0, 150.0, coverage_additional_units=6)
    assert req["energy_required_units"] == 4.0
    assert req["final_required_units"] == 6.0


def test_real_india_36_state_present_demand_and_gap() -> None:
    cfg = load_config()
    bundle = load_all(cfg, tier="REAL", save_snapshot=False)
    dem = public_energy_demand(bundle.ev_registrations, cfg, region_col="state_code")
    sup = station_effective_supply(bundle.charging_stations, bundle.charger_units, cfg)

    state_dem = dem.groupby("state_code")["public_demand_kwh_day"].sum()
    state_sup = sup.groupby("state_code")["effective_supply_kwh_day"].sum()

    assert len(state_dem) == 36
    assert float(state_dem.sum()) > 0.0
    assert float(state_sup.sum()) > 0.0
