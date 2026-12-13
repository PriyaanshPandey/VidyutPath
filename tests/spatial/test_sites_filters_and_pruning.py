"""S-02, S-03, E-02: Candidate site generation, spacing filters, road snap, and dominance pruning tests."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import sparse

from evplan.config import load_config
from evplan.sites import filter_candidates, generate_candidates, prune_dominated
from evplan.synth import make_city, make_india


def test_s02_s03_e02_candidate_generation_filtering_and_pruning() -> None:
    cfg = load_config()
    bundle = make_india(seed=20261212)
    city = make_city(seed=20261212, size="S")

    # Place POIs & grid assets around the synthetic city nodes
    pois = pd.DataFrame(
        {
            "poi_id": ["P0", "P1", "P2_NO_ROAD"],
            "category": ["fuel", "mall", "parking"],
            "lat": [float(city.nodes["lat"].iloc[0]), float(city.nodes["lat"].iloc[10]), 20.02],
            "lon": [float(city.nodes["lon"].iloc[0]), float(city.nodes["lon"].iloc[10]), 78.02],
        }
    )
    # Test E-02: missing grid data stays in, flagged `grid_unknown_flag=True`
    parcels = pd.DataFrame(
        {
            "site_id": ["PAR_UNKNOWN_GRID", "PAR_LOW_PGRID", "PAR_NO_ROAD"],
            "lat": [
                float(city.nodes["lat"].iloc[20]),
                float(city.nodes["lat"].iloc[25]),
                float(city.nodes["lat"].iloc[30]),
            ],
            "lon": [
                float(city.nodes["lon"].iloc[20]),
                float(city.nodes["lon"].iloc[25]),
                float(city.nodes["lon"].iloc[30]),
            ],
            "parcel_type": ["parking", "parking", "parking"],
            "bays_max": [5, 5, 5],
            "available": [True, True, True],
            "road_access": [True, True, False],
            "grid_known": [False, True, True],
            "p_grid": [0.5, 0.05, 0.9],
            "spare_kw": [0.0, 0.0, 50.0],
        }
    )
    cands = generate_candidates(
        cfg,
        pois_df=pois,
        parcels_df=parcels,
        road_nodes_df=city.nodes,
        top_demand_seeds=0,
        provenance="SYNTH",
    )
    assert (cands["road_snap_dist_m"] < 600.0).all()

    # Existing station placed directly on POI P0 -> P0 must be dropped by min spacing filter (S-02)
    existing = pd.DataFrame(
        {"lat": [float(city.nodes["lat"].iloc[0])], "lon": [float(city.nodes["lon"].iloc[0])]}
    )
    kept, attrition = filter_candidates(cands, existing, cfg)
    assert attrition["dropped_no_road"] == 1
    assert attrition["dropped_too_close_existing"] >= 1
    assert attrition["dropped_grid_infeasible"] == 1
    assert "PAR_UNKNOWN_GRID" in kept["site_id"].tolist()
    assert bool(kept.loc[kept["site_id"] == "PAR_UNKNOWN_GRID", "grid_unknown_flag"].iloc[0])

    # Dominance pruning check: candidate 1 strictly dominated by candidate 0
    dom_df = pd.DataFrame(
        {
            "site_id": ["DOMINATOR", "DOMINATED"],
            "bays_max": [8, 4],
            "spare_kw": [50.0, 20.0],
        }
    )
    a_cand = sparse.csr_matrix([[0.9, 0.5], [0.8, 0.4]], dtype=float)
    kept_dom, kept_idx, dropped = prune_dominated(dom_df, a_cand, np.array([1.0e6, 1.5e6]))
    assert dropped == [1]
    assert kept_dom["site_id"].tolist() == ["DOMINATOR"]
    assert len(bundle.charging_stations) > 0
