"""U-11: Heterogeneous cost model, grid tier monotonicity, unknown-grid uncertainty, and Ledger tests."""

from __future__ import annotations

from decimal import Decimal

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from evplan.config import load_config
from evplan.costs import (
    Ledger,
    grid_connection_cost,
    sample_site_cost_uncertainty,
    site_cost,
)
from evplan.exceptions import InvariantViolation


@settings(deadline=None)
@given(
    dist_m=st.floats(min_value=0.0, max_value=5000.0),
    n_units=st.integers(min_value=1, max_value=6),
    reg_mult=st.floats(min_value=0.5, max_value=2.0),
)
def test_u11_cost_decomposition_and_grid_tier_monotonicity(
    dist_m: float, n_units: int, reg_mult: float
) -> None:
    cfg = load_config()
    counts = {"DC_30": n_units}
    bd = site_cost(
        parcel_type="fuel_pump",
        grid_dist_m=dist_m,
        tier=1,
        charger_counts=counts,
        cfg=cfg,
        region_multiplier=reg_mult,
    )
    assert bd.total_inr == pytest.approx(bd.site_inr + bd.grid_inr + bd.equipment_inr)

    # Grid connection cost must be non-decreasing across tiers 0 -> 1 -> 2 -> 3
    tier_costs = [
        grid_connection_cost(tier=t, grid_dist_m=dist_m, costs_cfg=cfg.costs) for t in range(4)
    ]
    assert all(tier_costs[i] <= tier_costs[i + 1] for i in range(3))


def test_u11_ledger_rollup_and_unknown_grid_uncertainty() -> None:
    cfg = load_config()
    ledger = Ledger()
    ledger.add_item(
        level="site", entity_id="S1", parent_id="C1", line_item="site", amount_inr=100_000.0
    )
    ledger.add_item(
        level="site", entity_id="S1", parent_id="C1", line_item="grid", amount_inr=250_000.0
    )
    ledger.add_item(
        level="site", entity_id="S2", parent_id="C1", line_item="equipment", amount_inr=850_000.0
    )
    assert ledger.verify_rollup(Decimal("1200000.00")) == Decimal("1200000.00")

    with pytest.raises(InvariantViolation):
        ledger.verify_rollup(Decimal("999.00"))

    known_draws = sample_site_cost_uncertainty(
        parcel_type="parking",
        grid_dist_m=200.0,
        grid_known=True,
        tier=1,
        charger_counts={"DC_30": 2},
        cfg=cfg,
        seed=42,
    )
    unknown_draws = sample_site_cost_uncertainty(
        parcel_type="parking",
        grid_dist_m=200.0,
        grid_known=False,
        tier=1,
        charger_counts={"DC_30": 2},
        cfg=cfg,
        seed=42,
    )
    assert float(np.std(unknown_draws)) > float(np.std(known_draws))
