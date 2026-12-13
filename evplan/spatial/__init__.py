"""Spatial CRS helpers, H3 cell building, road graph routing, and distance decay (METHODOLOGY §4.1, §5)."""

from evplan.spatial.crs import to_metric, to_storage, utm_crs_for_geometry, utm_crs_for_point
from evplan.spatial.decay import DecayFamily, DecayFn, decay, decay_matrix, make_decay_fn
from evplan.spatial.h3_cells import (
    DownscaleModel,
    assign_cell_demand,
    build_cells,
    fit_downscale_weights,
    snap_points_to_nodes,
)
from evplan.spatial.network import (
    ZERO_TIME_EPS_MIN,
    RoadGraph,
    build_road_graph,
    load_real_highway_graph_bbox,
    travel_times,
)

__all__ = [
    "DecayFamily",
    "DecayFn",
    "DownscaleModel",
    "RoadGraph",
    "ZERO_TIME_EPS_MIN",
    "assign_cell_demand",
    "build_cells",
    "build_road_graph",
    "decay",
    "decay_matrix",
    "fit_downscale_weights",
    "load_real_highway_graph_bbox",
    "make_decay_fn",
    "snap_points_to_nodes",
    "to_metric",
    "to_storage",
    "travel_times",
    "utm_crs_for_geometry",
    "utm_crs_for_point",
]
