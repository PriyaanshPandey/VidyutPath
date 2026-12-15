"""Phase 4 RecSys tests: determinism, AHP CR < 0.10, demand monotonicity, exclusion flags, and DB scores."""

from __future__ import annotations

import json
import math

import pytest
from sqlalchemy import text

from db.connection import get_engine
from evplan.recsys.schemas import load_scoring_weights_v2
from evplan.recsys.scoring import compute_ahp_weights, score_candidate_monotonic


def test_ahp_consistency_ratios_and_regional_weights_valid() -> None:
    w_cfg = load_scoring_weights_v2()
    for reg, mat in w_cfg.ahp_pairwise_matrices.items():
        w_vec, cr = compute_ahp_weights(mat)
        assert cr < w_cfg.scoring_blend.ahp_max_consistency_ratio, f"{reg} CR={cr}"
        assert math.isclose(float(w_vec.sum()), 1.0, abs_tol=1e-6)

    for reg in ("metro", "urban", "rural", "highway"):
        vec = w_cfg.region_scoring_weights[reg]
        assert vec.operator_prior <= 0.15


def test_scoring_determinism_and_demand_monotonicity() -> None:
    w_cfg = load_scoring_weights_v2()
    w = w_cfg.region_scoring_weights["urban"].model_dump()
    bounds = {
        "demand_served_potential": (0.0, 10000.0),
        "gap_relief": (0.0, 10.0),
        "policy_gap_closed": (0.0, 1.0),
        "traffic_exposure": (0.0, 10.0),
        "dwell_suitability": (0.0, 1.0),
        "grid_readiness": (0.0, 1.0),
        "site_accessibility": (0.0, 1.0),
        "operator_prior": (0.0, 1.0),
    }
    base_raw = {
        "demand_served_potential": 1500.0,
        "gap_relief": 3.5,
        "policy_gap_closed": 0.75,
        "traffic_exposure": 2.0,
        "dwell_suitability": 0.85,
        "grid_readiness": 0.65,
        "site_accessibility": 0.80,
        "operator_prior": 0.50,
    }
    s1_a, c1 = score_candidate_monotonic(raw_components=base_raw, clip_bounds=bounds, weights=w)
    s1_b, c1_b = score_candidate_monotonic(raw_components=base_raw, clip_bounds=bounds, weights=w)
    assert s1_a == s1_b and c1 == c1_b

    higher_dem = dict(base_raw, demand_served_potential=4500.0, gap_relief=6.0)
    s2, _ = score_candidate_monotonic(raw_components=higher_dem, clip_bounds=bounds, weights=w)
    assert s2 > s1_a

    maxed_dem = dict(base_raw, demand_served_potential=25000.0)
    s3, _ = score_candidate_monotonic(raw_components=maxed_dem, clip_bounds=bounds, weights=w)
    assert s3 >= s1_a


def test_live_core_site_scores_populated_for_all_candidates() -> None:
    eng = get_engine()
    with eng.connect() as conn:
        exists = conn.execute(text("SELECT to_regclass('core.site_scores');")).scalar_one()
        if exists is None:
            pytest.skip("core.site_scores not migrated yet")

        n_cands = int(
            conn.execute(text("SELECT COUNT(*) FROM core.candidate_sites_v2;")).scalar_one()
        )
        n_2030 = int(
            conn.execute(
                text("SELECT COUNT(*) FROM core.site_scores WHERE horizon_year = 2030;")
            ).scalar_one()
        )
        if n_2030 == 0:
            pytest.skip("core.site_scores empty; run python -m evplan.recsys.scoring")

        assert n_2030 == n_cands

        bad_scores = int(
            conn.execute(
                text(
                    "SELECT COUNT(*) FROM core.site_scores WHERE score < 0 OR score > 1 OR jsonb_array_length(reason_codes) <> 3;"
                )
            ).scalar_one()
        )
        assert bad_scores == 0

        # Both eligible & excluded candidates preserved cleanly
        elig = int(
            conn.execute(
                text(
                    "SELECT COUNT(*) FROM core.site_scores WHERE horizon_year = 2030 AND exclusion_reason IS NULL;"
                )
            ).scalar_one()
        )
        excl = int(
            conn.execute(
                text(
                    "SELECT COUNT(*) FROM core.site_scores WHERE horizon_year = 2030 AND exclusion_reason IS NOT NULL;"
                )
            ).scalar_one()
        )
        assert elig > 10000 and excl > 0

        # Sample top candidate in Maharashtra 2030 inspects clean JSONB structure
        top_row = (
            conn.execute(
                text(
                    """
                    SELECT ss.candidate_id, ss.score, ss.region_type, ss.components, ss.reason_codes, ss.score_rank_in_state
                    FROM core.site_scores ss
                    JOIN core.candidate_sites_v2 c ON c.candidate_id = ss.candidate_id
                    WHERE ss.horizon_year = 2030
                      AND c.state = 'Maharashtra'
                      AND ss.exclusion_reason IS NULL
                    ORDER BY ss.score_rank_in_state ASC
                    LIMIT 1;
                    """
                )
            )
            .mappings()
            .fetchone()
        )
        assert top_row is not None
        assert int(top_row["score_rank_in_state"]) == 1
        comps = (
            top_row["components"]
            if isinstance(top_row["components"], dict)
            else json.loads(str(top_row["components"]))
        )
        assert len(comps) == 8
        assert "operator_prior" in comps
