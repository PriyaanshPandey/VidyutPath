"""M-01: Exact closed-form E2SFCA oracle tests (METHODOLOGY §4.2, TESTING.md)."""

from __future__ import annotations

import numpy as np
import pytest
from scipy import sparse

from evplan.gap.access import compute_e2sfca


def test_m01_e2sfca_two_facility_hand_calculation() -> None:
    # 3 cells with demand [100, 200, 100]; 2 facilities with supply [120, 90]
    # Decay matrix a[h, j]:
    # cell 0 -> fac 0 (1.0), fac 1 (0.0)
    # cell 1 -> fac 0 (0.5), fac 1 (0.5)
    # cell 2 -> fac 0 (0.0), fac 1 (1.0)
    a_csr = sparse.csr_matrix(
        [
            [1.0, 0.0],
            [0.5, 0.5],
            [0.0, 1.0],
        ],
        dtype=float,
    )
    d = np.array([100.0, 200.0, 100.0])
    s = np.array([120.0, 90.0])

    # Hand calc:
    # catchment_0 = 100*1.0 + 200*0.5 = 200 -> R_0 = 120 / 200 = 0.60
    # catchment_1 = 200*0.5 + 100*1.0 = 200 -> R_1 = 90 / 200 = 0.45
    # Acc_0 = 1.0*0.60 = 0.60
    # Acc_1 = 0.5*0.60 + 0.5*0.45 = 0.525
    # Acc_2 = 1.0*0.45 = 0.45
    # g_acc (theta=1.0) = (100*(1-0.60) + 200*(1-0.525) + 100*(1-0.45)) / 400
    #                   = (40 + 95 + 55) / 400 = 190 / 400 = 0.475
    r_j, acc_h, g_acc = compute_e2sfca(a_csr, d, s, theta_acc=1.0)
    assert r_j[0] == pytest.approx(0.60)
    assert r_j[1] == pytest.approx(0.45)
    assert acc_h[0] == pytest.approx(0.60)
    assert acc_h[1] == pytest.approx(0.525)
    assert acc_h[2] == pytest.approx(0.45)
    assert g_acc == pytest.approx(0.475)
