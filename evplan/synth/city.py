"""Seeded synthetic city road graph (perturbed grid + river barrier + 2 bridges) and OSMnx loader."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np
import pandas as pd


@dataclass
class SyntheticCityGraph:
    """Synthetic city road network with river barrier and validated schemas."""

    nodes: pd.DataFrame
    edges: pd.DataFrame
    graph: nx.MultiDiGraph
    river_y: float
    bridge_columns: tuple[int, int]


def make_city(
    seed: int = 20261212,
    size: str = "S",
) -> SyntheticCityGraph:
    """Create a perturbed street grid split by a river with 2 bridge crossings (P01 §2)."""
    dims = {"XS": 6, "S": 10, "M": 18, "L": 30}.get(size.upper(), 10)
    rng = np.random.default_rng(seed)
    snapshot_date = "2026-12-12"

    base_lat, base_lon = 20.0, 78.0
    step_deg = 0.005  # ~550 m grid spacing
    river_row = dims // 2
    bridge_cols = (1, dims - 2)

    nodes_rows: list[dict[str, Any]] = []
    node_coords: dict[int, tuple[float, float]] = {}

    for r in range(dims):
        for c in range(dims):
            nid = r * dims + c
            jitter_lat = float(rng.uniform(-0.0004, 0.0004))
            jitter_lon = float(rng.uniform(-0.0004, 0.0004))
            lat = base_lat + r * step_deg + jitter_lat
            lon = base_lon + c * step_deg + jitter_lon
            node_coords[nid] = (lat, lon)
            nodes_rows.append(
                {
                    "node_id": nid,
                    "row": r,
                    "col": c,
                    "side": "south" if r < river_row else "north",
                    "lat": lat,
                    "lon": lon,
                    "provenance": "SYNTH",
                    "source": "evplan.synth.make_city",
                    "snapshot_date": snapshot_date,
                }
            )

    def _dist_m(u: int, v: int) -> float:
        lat1, lon1 = node_coords[u]
        lat2, lon2 = node_coords[v]
        dlat = (lat2 - lat1) * 111.0 * 1000.0
        dlon = (lon2 - lon1) * 111.0 * 1000.0 * math.cos(math.radians(0.5 * (lat1 + lat2)))
        return max(10.0, math.hypot(dlat, dlon))

    edges_rows: list[dict[str, Any]] = []
    graph = nx.MultiDiGraph()
    for row_d in nodes_rows:
        graph.add_node(row_d["node_id"], y=row_d["lat"], x=row_d["lon"])

    for r in range(dims):
        for c in range(dims):
            u = r * dims + c
            # Horizontal edge
            if c + 1 < dims:
                v = r * dims + (c + 1)
                hw = "primary" if r in (0, dims - 1) else "residential"
                spd = 45.0 if hw == "primary" else 20.0
                dist = _dist_m(u, v)
                for src, dst in ((u, v), (v, u)):
                    edges_rows.append(
                        {
                            "u": src,
                            "v": dst,
                            "key": 0,
                            "highway": hw,
                            "length_m": dist,
                            "speed_kph": spd,
                            "oneway": False,
                            "provenance": "SYNTH",
                            "source": "evplan.synth.make_city",
                            "snapshot_date": snapshot_date,
                        }
                    )
                    graph.add_edge(src, dst, key=0, highway=hw, length=dist, speed_kph=spd)

            # Vertical edge — blocked by river between river_row - 1 and river_row except at 2 bridges
            if r + 1 < dims:
                crosses_river = r == (river_row - 1)
                if crosses_river and c not in bridge_cols:
                    continue
                v = (r + 1) * dims + c
                hw = "trunk" if crosses_river else "secondary"
                spd = 50.0 if crosses_river else 35.0
                dist = _dist_m(u, v)
                for src, dst in ((u, v), (v, u)):
                    edges_rows.append(
                        {
                            "u": src,
                            "v": dst,
                            "key": 0,
                            "highway": hw,
                            "length_m": dist,
                            "speed_kph": spd,
                            "oneway": False,
                            "provenance": "SYNTH",
                            "source": "evplan.synth.make_city",
                            "snapshot_date": snapshot_date,
                        }
                    )
                    graph.add_edge(src, dst, key=0, highway=hw, length=dist, speed_kph=spd)

    river_y = base_lat + (river_row - 0.5) * step_deg
    return SyntheticCityGraph(
        nodes=pd.DataFrame(nodes_rows),
        edges=pd.DataFrame(edges_rows),
        graph=graph,
        river_y=river_y,
        bridge_columns=bridge_cols,
    )


def load_osm_city(
    place: str,
    *,
    cache_dir: Path | None = None,
    fallback_seed: int = 20261212,
) -> nx.MultiDiGraph | SyntheticCityGraph:
    """Load and cache a real OSM drivable street graph via OSMnx, falling back to `make_city` if offline."""
    import osmnx as ox

    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        safe_name = "".join(ch if ch.isalnum() else "_" for ch in place.lower()).strip("_")
        cache_path = cache_dir / f"{safe_name}.graphml"
        if cache_path.exists():
            return ox.load_graphml(cache_path)
    try:
        g = ox.graph_from_place(place, network_type="drive", simplify=True)
        if cache_dir is not None:
            ox.save_graphml(g, cache_path)
        return g
    except Exception:
        return make_city(seed=fallback_seed, size="S")
