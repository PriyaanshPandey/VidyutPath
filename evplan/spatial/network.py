"""Directed road graph construction and sparse SciPy csgraph travel-time matrices (METHODOLOGY §4.1, §5)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
from scipy import sparse
from scipy.sparse import csgraph

from evplan.config.models import RunConfig

MIN_PER_HOUR = 60.0
M_PER_KM = 1000.0
ZERO_TIME_EPS_MIN = 1e-6


@dataclass
class RoadGraph:
    """Directed road graph indexed for fast multi-source csgraph Dijkstra."""

    node_ids: list[Any]
    node_to_idx: dict[Any, int]
    nodes_df: pd.DataFrame
    edges_df: pd.DataFrame
    adj_csr: sparse.csr_matrix
    nx_graph: nx.DiGraph
    scc_share: float
    n_components: int


def _edge_speed_kph(highway: Any, cfg: RunConfig, explicit_speed: Any = None) -> float:
    if explicit_speed is not None and pd.notna(explicit_speed) and float(explicit_speed) > 0.0:
        base = float(explicit_speed)
    else:
        hw_str = str(highway).lower().strip()
        speeds = cfg.params.spatial.road_speeds_kph
        base = float(speeds.get(hw_str, speeds.get("default", 25.0)))
    return max(1.0, base * float(cfg.params.spatial.congestion_multiplier))


def build_road_graph(
    edges_df: pd.DataFrame,
    nodes_df: pd.DataFrame,
    cfg: RunConfig,
) -> RoadGraph:
    """Build a directed sparse adjacency graph (weights = minutes) and SCC diagnostics."""
    node_ids = nodes_df["node_id"].tolist()
    node_to_idx = {nid: idx for idx, nid in enumerate(node_ids)}
    n = len(node_ids)

    rows: list[int] = []
    cols: list[int] = []
    times_min: list[float] = []
    nx_g = nx.DiGraph()
    for nid, lat, lon in zip(nodes_df["node_id"], nodes_df["lat"], nodes_df["lon"], strict=False):
        nx_g.add_node(nid, lat=float(lat), lon=float(lon))

    has_speed = "speed_kph" in edges_df.columns
    for _, erow in edges_df.iterrows():
        u = erow["u"]
        v = erow["v"]
        if u not in node_to_idx or v not in node_to_idx:
            continue
        length_m = max(1.0, float(erow["length_m"]))
        spd_kph = _edge_speed_kph(
            erow.get("highway", "default"),
            cfg,
            erow["speed_kph"] if has_speed else None,
        )
        t_min = max(ZERO_TIME_EPS_MIN, (length_m / M_PER_KM) / spd_kph * MIN_PER_HOUR)
        ui, vi = node_to_idx[u], node_to_idx[v]
        rows.append(ui)
        cols.append(vi)
        times_min.append(t_min)
        if not nx_g.has_edge(u, v) or t_min < float(nx_g[u][v]["weight"]):
            nx_g.add_edge(u, v, weight=t_min, length_m=length_m)

    # Keep minimum travel time for parallel edges via COO -> CSR min-merge or explicit dict
    edge_min: dict[tuple[int, int], float] = {}
    for r, c, w in zip(rows, cols, times_min, strict=False):
        prev = edge_min.get((r, c))
        if prev is None or w < prev:
            edge_min[(r, c)] = w

    if edge_min:
        rr, cc = zip(*edge_min.keys(), strict=False)
        ww = list(edge_min.values())
        adj = sparse.csr_matrix((ww, (rr, cc)), shape=(n, n), dtype=float)
    else:
        adj = sparse.csr_matrix((n, n), dtype=float)

    n_comp, labels = csgraph.connected_components(adj, directed=True, connection="strong")
    if n > 0 and len(labels) > 0:
        counts = np.bincount(labels)
        scc_share = float(int(np.max(counts)) / n)
    else:
        scc_share = 0.0

    return RoadGraph(
        node_ids=node_ids,
        node_to_idx=node_to_idx,
        nodes_df=nodes_df.reset_index(drop=True),
        edges_df=edges_df.reset_index(drop=True),
        adj_csr=adj,
        nx_graph=nx_g,
        scc_share=scc_share,
        n_components=int(n_comp),
    )


def travel_times(
    road_graph: RoadGraph,
    cell_nodes: list[Any],
    facility_nodes: list[Any],
    *,
    tau1_min: float,
) -> sparse.csr_matrix:
    """Compute sparse travel-time matrix tau[h, f] via reversed multi-source csgraph Dijkstra.

    Runs Dijkstra from each facility node on `adj_csr.T` with cutoff `tau1_min`.
    Co-located cell & facility pairs (`tau == 0`) are stored as `ZERO_TIME_EPS_MIN`
    so they stay structural nonzeros in CSR while unreachable pairs remain absent (credit 0).
    """
    n_cells = len(cell_nodes)
    n_fac = len(facility_nodes)
    if n_cells == 0 or n_fac == 0:
        return sparse.csr_matrix((n_cells, n_fac), dtype=float)

    valid_cell_pos: list[int] = []
    valid_cell_node_idx: list[int] = []
    for pos, nid in enumerate(cell_nodes):
        if nid in road_graph.node_to_idx:
            valid_cell_pos.append(pos)
            valid_cell_node_idx.append(road_graph.node_to_idx[nid])

    if not valid_cell_node_idx:
        return sparse.csr_matrix((n_cells, n_fac), dtype=float)

    adj_rev = road_graph.adj_csr.T.tocsr()

    # Deduplicate facility node indices for fast batch csgraph Dijkstra
    unique_fac_nodes: list[int] = []
    fac_to_unique: dict[int, int] = {}
    fac_valid_cols: list[tuple[int, int]] = []
    for f_col, fnid in enumerate(facility_nodes):
        if fnid not in road_graph.node_to_idx:
            continue
        nidx = road_graph.node_to_idx[fnid]
        if nidx not in fac_to_unique:
            fac_to_unique[nidx] = len(unique_fac_nodes)
            unique_fac_nodes.append(nidx)
        fac_valid_cols.append((f_col, fac_to_unique[nidx]))

    if not unique_fac_nodes:
        return sparse.csr_matrix((n_cells, n_fac), dtype=float)

    dist_mat = csgraph.dijkstra(
        adj_rev,
        directed=True,
        indices=unique_fac_nodes,
        limit=float(tau1_min),
    )
    if dist_mat.ndim == 1:
        dist_mat = dist_mat[np.newaxis, :]

    sub_dist = dist_mat[:, valid_cell_node_idx].T  # shape (len(valid_cells), len(unique_fac))

    out_rows: list[int] = []
    out_cols: list[int] = []
    out_vals: list[float] = []
    c_pos_arr = np.asarray(valid_cell_pos, dtype=int)

    for f_col, u_col in fac_valid_cols:
        col_vals = sub_dist[:, u_col]
        reach = np.isfinite(col_vals) & (col_vals <= float(tau1_min))
        if np.any(reach):
            matched_rows = c_pos_arr[reach]
            matched_vals = np.maximum(col_vals[reach], ZERO_TIME_EPS_MIN)
            out_rows.extend(matched_rows.tolist())
            out_cols.extend([f_col] * len(matched_rows))
            out_vals.extend(matched_vals.tolist())

    return sparse.csr_matrix((out_vals, (out_rows, out_cols)), shape=(n_cells, n_fac), dtype=float)


def load_real_highway_graph_bbox(
    highways_gpkg: Path | str,
    bbox: tuple[float, float, float, float],
    cfg: RunConfig,
) -> RoadGraph:
    """Build a directed RoadGraph from real OSM highways GPKG inside a (minx, miny, maxx, maxy) bbox."""
    gdf = gpd.read_file(highways_gpkg, bbox=bbox)
    if gdf.empty:
        return build_road_graph(
            pd.DataFrame(columns=["u", "v", "key", "highway", "length_m", "oneway"]),
            pd.DataFrame(columns=["node_id", "lat", "lon"]),
            cfg,
        )

    gdf_4326 = gdf.to_crs("EPSG:4326").explode(index_parts=False)
    gdf_metric = gdf_4326.to_crs(cfg.params.spatial.crs_metric)

    node_map: dict[tuple[float, float], int] = {}
    nodes_list: list[dict[str, Any]] = []
    edges_list: list[dict[str, Any]] = []

    def _get_node(lon: float, lat: float) -> int:
        key = (round(lon, 5), round(lat, 5))
        if key not in node_map:
            nid = len(node_map)
            node_map[key] = nid
            nodes_list.append({"node_id": nid, "lat": float(lat), "lon": float(lon)})
        return node_map[key]

    for geom_4326, geom_m, hw in zip(
        gdf_4326.geometry,
        gdf_metric.geometry,
        gdf_4326.get("highway", pd.Series(["primary"] * len(gdf_4326))),
        strict=False,
    ):
        if geom_4326 is None or geom_4326.is_empty:
            continue
        coords = list(geom_4326.coords)
        if len(coords) < 2:
            continue
        u = _get_node(coords[0][0], coords[0][1])
        v = _get_node(coords[-1][0], coords[-1][1])
        length_m = max(10.0, float(geom_m.length))
        hw_str = str(hw) if pd.notna(hw) else "primary"
        edges_list.append(
            {"u": u, "v": v, "key": 0, "highway": hw_str, "length_m": length_m, "oneway": False}
        )
        edges_list.append(
            {"u": v, "v": u, "key": 0, "highway": hw_str, "length_m": length_m, "oneway": False}
        )

    return build_road_graph(pd.DataFrame(edges_list), pd.DataFrame(nodes_list), cfg)
