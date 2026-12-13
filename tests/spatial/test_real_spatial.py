"""Real-India H3 covariate & OSM highway routing integration tests (P02)."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd

from evplan.config import load_config
from evplan.spatial import (
    build_cells,
    load_real_highway_graph_bbox,
    snap_points_to_nodes,
    travel_times,
)


def test_real_india_district_h3_rasters_and_osm_graph() -> None:
    cfg = load_config()
    districts = gpd.read_file(
        Path(cfg.data_sources.admin_boundaries_dir) / "india_districts.geojson"
    )
    # Pick smallest-area district deterministically from real ADM2 data for fast unit test
    dist_metric = districts.to_crs(cfg.params.spatial.crs_metric)
    districts["area_m2"] = dist_metric.geometry.area
    sample_dist = districts.sort_values("area_m2").iloc[2:3].copy()
    sample_dist["code"] = sample_dist["shapeID"].astype(str)

    minx, miny, maxx, maxy = sample_dist.total_bounds
    bbox = (float(minx), float(miny), float(maxx), float(maxy))

    roads_gdf = gpd.read_file(cfg.data_sources.highways_gpkg, bbox=bbox)
    pois_gdf = gpd.read_file(cfg.data_sources.pois_gpkg, bbox=bbox)
    rg = load_real_highway_graph_bbox(cfg.data_sources.highways_gpkg, bbox, cfg)

    cells = build_cells(
        sample_dist,
        resolution=8,
        pop_raster_path=cfg.data_sources.population_tif,
        ntl_raster_path=cfg.data_sources.nightlights_tif,
        roads_gdf=roads_gdf if not roads_gdf.empty else None,
        pois_gdf=pois_gdf if not pois_gdf.empty else None,
        road_nodes_df=rg.nodes_df if not rg.nodes_df.empty else None,
        provenance="OBS",
    )
    assert not cells.empty
    assert (cells["pop"] >= 0.0).all()
    if not rg.nodes_df.empty:
        fac_nodes = snap_points_to_nodes(
            cells["lat"].to_numpy()[:2], cells["lon"].to_numpy()[:2], rg.nodes_df
        )
        tau = travel_times(rg, cells["centroid_node"].tolist(), fac_nodes, tau1_min=15.0)
        assert tau.shape == (len(cells), len(fac_nodes))
        assert tau.nnz > 0
