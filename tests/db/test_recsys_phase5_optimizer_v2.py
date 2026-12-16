"""Tests for Phase 5: Compliance-First + Efficiency Optimizer v2 (`evplan.recsys.optimizer_v2`)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scipy import sparse
from sqlalchemy import text

from api.planner_engine import run_state_placement, run_state_placement_v2
from db.connection import get_engine
from evplan.config.loader import load_config
from evplan.placement.models import PlacementInstance, PlacementParams
from evplan.recsys.optimizer_v2 import (
    CorridorCandidate,
    _assign_segment_aligned_mix,
    _types_dataframe_v2,
    compare_greedy_vs_milp,
    solve_corridor_chainage_dp,
    solve_urban_grid_set_cover,
)
from evplan.recsys.schemas import RecommendedSite, load_recsys_policy
from evplan.spatial import make_decay_fn


def test_urban_grid_set_cover_known_optimum_and_diversity() -> None:
    """Weighted set cover must pick multi-gap hub + isolated cover, respect min_sep_m and budget."""
    gaps = {"G1", "G2", "G3"}
    cands = [
        {"candidate_id": "C_HUB", "compliance_cost_inr": 2_500_000.0, "x_m": 0.0, "y_m": 0.0, "score": 0.8},
        {"candidate_id": "C_G1", "compliance_cost_inr": 1_800_000.0, "x_m": 200.0, "y_m": 0.0, "score": 0.7},
        {"candidate_id": "C_G2", "compliance_cost_inr": 1_800_000.0, "x_m": 3000.0, "y_m": 0.0, "score": 0.6},
        {"candidate_id": "C_G3", "compliance_cost_inr": 1_500_000.0, "x_m": 6000.0, "y_m": 0.0, "score": 0.9},
        # Duplicate near C_G3 within 100 m (< min_sep_m=500m) — lower gain/INR and blocked once C_G3 opens
        {"candidate_id": "C_G3_NEAR", "compliance_cost_inr": 1_700_000.0, "x_m": 6100.0, "y_m": 0.0, "score": 0.5},
    ]
    c2g = {
        "C_HUB": {"G1", "G2"},
        "C_G1": {"G1"},
        "C_G2": {"G2"},
        "C_G3": {"G3"},
        "C_G3_NEAR": {"G3"},
    }
    sel, spend, cov, uncov = solve_urban_grid_set_cover(
        uncovered_gap_ids=gaps,
        candidates=cands,
        cand_to_gaps=c2g,
        budget_inr=5_000_000.0,
        min_sep_m=500.0,
    )
    sel_ids = {r["candidate_id"] for r in sel}
    assert sel_ids == {"C_HUB", "C_G3"}
    assert spend == pytest.approx(4_000_000.0)
    assert cov == {"G1", "G2", "G3"}
    assert uncov == set()

    # Pre-existing site near (6050, 0) blocks both C_G3 and C_G3_NEAR under min_sep_m=500m
    sel_blk, _, _, uncov_blk = solve_urban_grid_set_cover(
        uncovered_gap_ids=gaps,
        candidates=cands,
        cand_to_gaps=c2g,
        budget_inr=5_000_000.0,
        min_sep_m=500.0,
        already_selected_xy=[(6050.0, 0.0)],
    )
    assert [r["candidate_id"] for r in sel_blk] == ["C_HUB"]
    assert uncov_blk == {"G3"}

    # Tight budget leaves remainder cleanly uncovered
    sel2, spend2, cov2, uncov2 = solve_urban_grid_set_cover(
        uncovered_gap_ids=gaps,
        candidates=cands,
        cand_to_gaps=c2g,
        budget_inr=2_600_000.0,
        min_sep_m=500.0,
    )
    assert [r["candidate_id"] for r in sel2] == ["C_HUB"]
    assert spend2 <= 2_600_000.0
    assert cov2 == {"G1", "G2"}
    assert uncov2 == {"G3"}


def test_corridor_chainage_dp_exact_optimum_and_partial_budget() -> None:
    """1D DP over corridor chainage must find global min-cost full cover and report partial gaps."""
    cands = [
        CorridorCandidate("C10", 10.0, 1_000_000.0, 10000.0, 0.0, 0.5, "D1", "highway_spacing", {}),
        CorridorCandidate("C22", 22.0, 300_000.0, 22000.0, 0.0, 0.8, "D1", "highway_spacing", {}),
        CorridorCandidate("C35", 35.0, 1_000_000.0, 35000.0, 0.0, 0.6, "D1", "highway_spacing", {}),
        CorridorCandidate("C44", 44.0, 300_000.0, 44000.0, 0.0, 0.8, "D1", "highway_spacing", {}),
    ]
    res = solve_corridor_chainage_dp(
        start_km=0.0,
        end_km=60.0,
        max_spacing_km=25.0,
        candidates=cands,
        budget_inr=2_000_000.0,
    )
    # 0 -> 22 (22<=25) -> 44 (22<=25) -> 60 (16<=25): optimal cost = 600,000 INR
    assert res.fully_covered is True
    assert res.selected_ids == ["C22", "C44"]
    assert res.total_cost_inr == pytest.approx(600_000.0)
    assert res.uncovered_km == pytest.approx(0.0)

    # Budget allows only 1 site -> budget respected, uncovered gap reported accurately
    res_part = solve_corridor_chainage_dp(
        start_km=0.0,
        end_km=60.0,
        max_spacing_km=25.0,
        candidates=cands,
        budget_inr=350_000.0,
    )
    assert res_part.total_cost_inr <= 350_000.0
    assert len(res_part.selected_ids) == 1
    assert res_part.uncovered_km > 0.0


def test_synthetic_milp_optimality_gap_and_segment_charger_mix() -> None:
    """Verify LazyGreedy vs HiGHS MILP gap check and segment-aligned charger mixes."""
    cfg = load_config()
    policy = load_recsys_policy()
    types_df = _types_dataframe_v2(cfg, policy.optimizer_v2.stage_b.charger_mix_types)

    cells_df = pd.DataFrame(
        {
            "cell_id": ["H1", "H2", "H3", "H4"],
            "lat": [19.07, 19.08, 19.12, 19.14],
            "lon": [72.87, 72.88, 72.90, 72.91],
            "pop": [12000.0, 9000.0, 8000.0, 6000.0],
            "d_LEV": [400.0, 350.0, 200.0, 150.0],
            "d_LMV": [300.0, 280.0, 450.0, 400.0],
            "d_HD": [80.0, 50.0, 150.0, 120.0],
            "region_group": ["urban", "urban", "urban", "urban"],
        }
    )
    cands_df = pd.DataFrame(
        {
            "site_id": ["S1", "S2", "S3"],
            "site_name": ["Mall 1", "Fuel Pump 2", "Parking 3"],
            "parcel_type": ["mall", "fuel_pump", "parking"],
            "lat": [19.075, 19.10, 19.13],
            "lon": [72.875, 72.89, 72.905],
            "grid_dist_m": [150.0, 250.0, 400.0],
            "spare_kw": [120.0, 60.0, 30.0],
            "bays_max": [8, 8, 8],
            "region_multiplier": [1.0, 1.0, 1.0],
        }
    )
    tau = sparse.csr_matrix(
        np.array(
            [
                [1.0, 5.0, 10.0],
                [1.5, 4.0, 9.0],
                [8.0, 3.0, 2.0],
                [10.0, 4.5, 1.0],
            ],
            dtype=float,
        )
    )
    inst = PlacementInstance(
        cells=cells_df,
        existing=pd.DataFrame(columns=["station_id", "lat", "lon", "S_LEV", "S_LMV", "S_HD"]),
        candidates=cands_df,
        types=types_df,
        tau=tau,
        decay=make_decay_fn(family=cfg.params.spatial.decay_family, tau0_min=5.0, tau1_min=20.0),
        budget=5_000_000.0,
        params=PlacementParams(
            eps_cov=cfg.policy.eps_cov,
            eps_eq=cfg.policy.eps_eq,
            tau0_min=5.0,
            tau1_min=20.0,
            cost_multiplier=1.0,
            seed=42,
            region_id="SYNTH_D1",
        ),
        cfg=cfg,
    )
    rep = compare_greedy_vs_milp(
        inst,
        district_id="SYNTH_D1",
        district_name="Synthetic District",
        time_limit_s=10.0,
        seed=42,
    )
    assert rep.milp_o1_sigma >= rep.greedy_o1_sigma - 1e-4
    assert rep.greedy_spend_inr <= inst.budget + 1.0
    assert rep.milp_spend_inr <= inst.budget + 1.0
    assert rep.optimality_gap_pct >= 0.0

    # Highway site upgrades slow AC mix to DC_60 when affordable
    cand_hw = {
        "poi_type": "rest_area_food",
        "grid_dist_m": 200.0,
        "spare_kw": 80.0,
        "region_multiplier": 0.95,
    }
    mix_hw, kw_hw, gt_hw, _, cost_hw = _assign_segment_aligned_mix(
        base_mix={"AC_7_4": 1},
        region_type="highway",
        poi_type="rest_area_food",
        w_2w3w=0.2,
        w_4w=0.7,
        w_hd=0.1,
        cand_row=cand_hw,
        remaining_budget_for_site=5_000_000.0,
        cfg=cfg,
        policy=policy,
    )
    assert "DC_60" in mix_hw
    assert kw_hw >= 60.0
    assert gt_hw == "SPARE_KW_COVERED"
    assert cost_hw <= 5_000_000.0


def test_live_state_optimizer_v2_idempotent_reproducible_and_v1_callable() -> None:
    """Verify DB-backed v2 run respects budget, hard filters, scenarios, reproducibility, and keeps v1 alive."""
    eng = get_engine()
    run_id_test = "TEST_V2_OPT_GA_2030"
    run_id_2027 = "TEST_V2_OPT_GA_2027_LOW"

    try:
        res1 = run_state_placement_v2(
            "Goa",
            80_000_000.0,
            horizon_year=2030,
            scenario="base",
            seed=42,
            run_id=run_id_test,
            persist=True,
            engine=eng,
        )
        res2 = run_state_placement_v2(
            "Goa",
            80_000_000.0,
            horizon_year=2030,
            scenario="base",
            seed=42,
            run_id=run_id_test,
            persist=True,
            engine=eng,
        )
        res_2027 = run_state_placement_v2(
            "Goa",
            40_000_000.0,
            horizon_year=2027,
            scenario="low",
            seed=42,
            run_id=run_id_2027,
            persist=True,
            engine=eng,
        )

        assert res1.runtime_seconds < 60.0
        assert res1.total_spend_inr <= res1.budget_inr + 1.0
        assert res_2027.total_spend_inr <= res_2027.budget_inr + 1.0
        assert len(res1.sites) == len(res2.sites) > 0
        assert [s.site_id for s in res1.sites] == [s.site_id for s in res2.sites]
        assert res1.pilot_milp_gap is not None
        assert all(isinstance(s, RecommendedSite) for s in res1.sites)

        # Confirm persisted rows match selected sites & EVERY selected site passed Phase 1/4 hard filters
        with eng.connect() as conn:
            cnt_db = conn.execute(
                text("SELECT count(*) FROM core.recommendations WHERE run_id = :rid;"),
                {"rid": run_id_test},
            ).scalar_one()
            assert int(cnt_db) == len(res1.sites)

            excl_hits = conn.execute(
                text(
                    """
                    SELECT count(*)
                    FROM core.recommendations r
                    JOIN core.site_scores ss ON ss.candidate_id = r.site_id AND ss.horizon_year = r.horizon_year
                    WHERE r.run_id = :rid AND ss.exclusion_reason IS NOT NULL;
                    """
                ),
                {"rid": run_id_test},
            ).scalar_one()
            assert int(excl_hits) == 0

            # Confirm v1 run_state_placement remains intact and callable
            v1_res = run_state_placement(res1.state_id, 50_000_000.0, engine=eng)
            assert v1_res.state_id == res1.state_id
    finally:
        with eng.begin() as conn:
            conn.execute(
                text("DELETE FROM core.recommendation_runs WHERE run_id IN (:r1, :r2);"),
                {"r1": run_id_test, "r2": run_id_2027},
            )
