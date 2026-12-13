"""U-03, U-04, U-05: Demand arithmetic, Erlang-C closed-form, and monotonicity tests."""

from __future__ import annotations

import pandas as pd
import pytest
from hypothesis import given
from hypothesis import strategies as st

from evplan.config import load_config
from evplan.config.models import VehicleParamConfig
from evplan.demand import (
    demand_uncertainty_ranges,
    effective_capacity,
    erlang_c,
    linear_unit_capacity,
    public_energy_demand,
    rho_star,
)


def test_u03_exact_pitch_pdf_arithmetic_table() -> None:
    cfg = load_config()
    reg_df = pd.DataFrame(
        [
            {"state_code": "CITY_X", "category": "2W", "registrations": 40_000},
            {"state_code": "CITY_X", "category": "3W", "registrations": 8_000},
            {"state_code": "CITY_X", "category": "4W", "registrations": 6_000},
            {"state_code": "CITY_X", "category": "BUS", "registrations": 200},
        ]
    )
    overrides = {
        "2W": VehicleParamConfig(
            daily_km=30.0,
            daily_km_cv=0.2,
            kwh_per_km=0.035,
            kwh_per_km_cv=0.1,
            charge_eff=1.0,
            group="LEV",
            session_energy_kwh=2.5,
            home_share_prior=0.85,
            home_energy_share=1.0,
        ),
        "3W": VehicleParamConfig(
            daily_km=80.0,
            daily_km_cv=0.2,
            kwh_per_km=0.080,
            kwh_per_km_cv=0.1,
            charge_eff=1.0,
            group="LEV",
            session_energy_kwh=6.0,
            home_share_prior=0.60,
            home_energy_share=1.0,
        ),
        "4W": VehicleParamConfig(
            daily_km=40.0,
            daily_km_cv=0.2,
            kwh_per_km=0.130,
            kwh_per_km_cv=0.1,
            charge_eff=1.0,
            group="LMV",
            session_energy_kwh=22.0,
            home_share_prior=0.65,
            home_energy_share=1.0,
        ),
        "BUS": VehicleParamConfig(
            daily_km=180.0,
            daily_km_cv=0.2,
            kwh_per_km=0.900,
            kwh_per_km_cv=0.1,
            charge_eff=1.0,
            group="HD",
            session_energy_kwh=120.0,
            home_share_prior=0.90,
            home_energy_share=1.0,
        ),
    }
    res = public_energy_demand(
        reg_df, cfg, kappa_day=1.0, vehicle_overrides=overrides, include_charge_eff=False
    )
    assert res["total_energy_kwh_day"].sum() == pytest.approx(156_800.0)
    assert res["public_demand_kwh_day"].sum() == pytest.approx(40_940.0)

    # Check uncertainty range ordering P10 <= P50 <= P90
    unc = demand_uncertainty_ranges(reg_df, cfg, n_draws=200, seed=cfg.params.seed)
    assert float(unc["demand_p10_kwh_day"].iloc[0]) <= float(unc["demand_p50_kwh_day"].iloc[0])
    assert float(unc["demand_p50_kwh_day"].iloc[0]) <= float(unc["demand_p90_kwh_day"].iloc[0])


def test_u04_erlang_c_closed_form_and_30kw_capacity() -> None:
    # Closed-form checks: C(1, A) = A; C(2, A) = A^2 / (2 + A)
    for a in [0.1, 0.4, 0.75]:
        assert erlang_c(1, a) == pytest.approx(a, rel=1e-9)
    for a in [0.2, 0.8, 1.4]:
        expected_2 = (a * a) / (2.0 + a)
        assert erlang_c(2, a) == pytest.approx(expected_2, rel=1e-9)

    # METHODOLOGY §3.2 check: P=30, eta=0.95, rho*=0.6, phi_pk=0.10 -> 171 kWh/day per unit
    q_single = effective_capacity(30.0, 0.95, 1, phi_pk=0.10, rho_override=0.60)
    assert q_single == pytest.approx(171.0)

    cfg = load_config()
    q_dc30 = linear_unit_capacity("DC_30", cfg)
    assert q_dc30 > 0.0


@given(
    n=st.integers(min_value=1, max_value=12),
    rho=st.floats(min_value=0.0, max_value=0.98),
    eps=st.floats(min_value=0.01, max_value=0.50),
)
def test_u05_erlang_c_bounds_and_rho_star_monotonicity(n: int, rho: float, eps: float) -> None:
    c_val = erlang_c(n, float(n) * rho)
    assert 0.0 <= c_val <= 1.0
    r_n = rho_star(n, eps)
    r_next = rho_star(n + 1, eps)
    assert 0.0 < r_n <= r_next < 1.0
