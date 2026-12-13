"""U-07, U-08, U-09, S-01: Spatial decay, directed road routing, river barrier, and H3 tests."""

from __future__ import annotations

import networkx as nx
import numpy as np
import pandas as pd
import pytest
from scipy import sparse

from evplan.config import load_config
from evplan.gap.access import compute_coverage_from_tau
from evplan.spatial import (
    ZERO_TIME_EPS_MIN,
    assign_cell_demand,
    build_cells,
    build_road_graph,
    decay,
    travel_times,
    utm_crs_for_point,
)
from evplan.synth import make_city, make_india


def test_u07_decay_piecewise_and_pitch_example() -> None:
    # Pitch PDF §6.1 / TESTING.md U-07
    assert decay(2.0, family="linear", tau0_min=3.0, tau1_min=10.0) == pytest.approx(1.0)
    assert decay(6.0, family="linear", tau0_min=3.0, tau1_min=10.0) == pytest.approx(
        4.0 / 7.0, abs=1e-4
    )
    assert decay(9.0, family="linear", tau0_min=3.0, tau1_min=10.0) == pytest.approx(
        1.0 / 7.0, abs=1e-4
    )
    assert decay(10.0, family="linear", tau0_min=3.0, tau1_min=10.0) == pytest.approx(0.0)
    assert decay(15.0, family="linear", tau0_min=3.0, tau1_min=10.0) == pytest.approx(0.0)

    # 4 neighbourhoods with demands [400, 300, 200, 100], travel times [2, 6, 9, unreachable]
    tau = sparse.csr_matrix(([2.0, 6.0, 9.0], ([0, 1, 2], [0, 0, 0])), shape=(4, 1))
    demands = np.array([400.0, 300.0, 200.0, 100.0])
    cov_h, cov_c, _ = compute_coverage_from_tau(
        tau, demands, family="linear", tau0_min=3.0, tau1_min=10.0
    )
    assert cov_h[3] == 0.0
    assert cov_c == pytest.approx(0.60, abs=1e-3)


def test_u08_directed_network_matches_nx_and_river_barrier_zero_credit() -> None:
    cfg = load_config()
    # River-split test: node 0 (south) and node 1 (north) are 1 km apart straight-line,
    # connected only via a long 25 km bridge detour (node 0 -> 2 -> 1) > tau1_min=10 min.
    nodes_df = pd.DataFrame(
        {
            "node_id": [0, 1, 2],
            "lat": [20.000, 20.009, 20.120],
            "lon": [78.000, 78.000, 78.120],
        }
    )
    edges_df = pd.DataFrame(
        {
            "u": [0, 2],
            "v": [2, 1],
            "key": [0, 0],
            "highway": ["residential", "residential"],
            "length_m": [12500.0, 12500.0],
            "speed_kph": [25.0, 25.0],
            "oneway": [True, True],
        }
    )
    rg = build_road_graph(edges_df, nodes_df, cfg)
    tau = travel_times(rg, cell_nodes=[0, 1], facility_nodes=[1], tau1_min=10.0)
    # Cell 0 cannot reach facility at node 1 within 10 min despite 1 km straight-line
    assert tau[0, 0] == 0.0
    # Cell 1 is co-located at node 1 -> ZERO_TIME_EPS_MIN -> full credit 1.0
    assert tau[1, 0] == pytest.approx(ZERO_TIME_EPS_MIN)
    cov_h, _, _ = compute_coverage_from_tau(tau, np.array([500.0, 500.0]))
    assert cov_h[0] == 0.0
    assert cov_h[1] == 1.0

    # Cross-check csgraph shortest path vs NetworkX on make_city()
    city = make_city(seed=20261212, size="XS")
    rg_city = build_road_graph(city.edges, city.nodes, cfg)
    c_nodes = city.nodes["node_id"].tolist()[:10]
    f_nodes = city.nodes["node_id"].tolist()[-4:]
    tau_city = travel_times(rg_city, c_nodes, f_nodes, tau1_min=30.0)
    for ci, cn in enumerate(c_nodes):
        for fi, fn in enumerate(f_nodes):
            nx_t = nx.shortest_path_length(rg_city.nx_graph, cn, fn, weight="weight")
            sp_t = tau_city[ci, fi]
            if nx_t <= 30.0:
                if cn == fn:
                    assert sp_t == pytest.approx(ZERO_TIME_EPS_MIN)
                else:
                    assert sp_t == pytest.approx(nx_t, rel=1e-6)


def test_u09_and_s01_h3_cells_and_demand_conservation() -> None:
    bundle = make_india(seed=20261212)
    cities = bundle.admin_boundaries[bundle.admin_boundaries["level"] == "city"].head(2).copy()
    cells = build_cells(
        cities,
        resolution=8,
        pois_gdf=bundle.extra["pois"],
        provenance="SYNTH",
    )
    assert not cells.empty
    assert set(cells["region_code"].unique()) == set(cities["code"].unique())
    assert utm_crs_for_point(19.07, 72.87) == "EPSG:32643"

    # Give synthetic positive population so pop_proportional is non-trivial
    cells["pop"] = np.linspace(100.0, 1000.0, len(cells))
    cells["ntl_resid"] = np.linspace(0.5, 5.0, len(cells))
    reg_dem = pd.DataFrame(
        [
            {"region_code": c, "group": g, "demand_kwh_day": 1000.0 * (idx + 1)}
            for idx, c in enumerate(cities["code"].tolist())
            for g in ["LEV", "LMV"]
        ]
    )
    for model in ["pop_proportional", "log_linear"]:
        assigned = assign_cell_demand(
            cells,
            reg_dem,
            model=model,
            dirichlet_xi=50.0,
            seed=42,  # type: ignore[arg-type]
        )
        sums = assigned.groupby(["region_code", "group"])["demand_kwh_day"].sum().reset_index()
        merged = reg_dem.merge(sums, on=["region_code", "group"], suffixes=("_target", "_actual"))
        assert np.allclose(
            merged["demand_kwh_day_target"], merged["demand_kwh_day_actual"], rtol=1e-9
        )
