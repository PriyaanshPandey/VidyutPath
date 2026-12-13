"""Seeded synthetic India & city topology tests (P01)."""

from __future__ import annotations

from pathlib import Path

import networkx as nx

from evplan.synth import make_city, make_india


def test_make_india_determinism_and_provenance(tmp_path: Path) -> None:
    b1 = make_india(seed=42, output_dir=tmp_path / "synth_out")
    b2 = make_india(seed=42)
    assert len(b1.admin_boundaries[b1.admin_boundaries["level"] == "state"]) == 5
    assert len(b1.admin_boundaries[b1.admin_boundaries["level"] == "city"]) == 12
    assert set(b1.ev_registrations["provenance"].unique()) == {"SYNTH"}
    assert set(b1.charging_stations["provenance"].unique()) == {"SYNTH"}
    assert b1.ev_registrations.equals(b2.ev_registrations)
    assert (tmp_path / "synth_out" / "manifest.json").exists()


def test_make_city_river_barrier_has_two_bridges() -> None:
    city = make_city(seed=20261212, size="S")
    assert city.nodes["side"].nunique() == 2
    assert len(city.bridge_columns) == 2
    assert nx.is_weakly_connected(city.graph)
    # Crossing river at a non-bridge column requires detour through a bridge
    south_mid = int(
        city.nodes[(city.nodes["row"] == 4) & (city.nodes["col"] == 5)]["node_id"].iloc[0]
    )
    north_mid = int(
        city.nodes[(city.nodes["row"] == 5) & (city.nodes["col"] == 5)]["node_id"].iloc[0]
    )
    assert not city.graph.has_edge(south_mid, north_mid)
    sp = nx.shortest_path_length(city.graph, south_mid, north_mid, weight="length")
    assert sp > 1500.0
