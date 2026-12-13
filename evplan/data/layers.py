"""National GIS map-layer builders (GeoJSON for chargers, boundaries, and EV density)."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd

from evplan.data.ingest import DatasetBundle


def build_national_map_layers(
    bundle: DatasetBundle,
    output_dir: Path | str,
    *,
    simplify_tolerance_deg: float = 0.01,
) -> dict[str, Path]:
    """Generate GeoJSON layers for charging stations and state/district EV density."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Deduplicated chargers GeoJSON
    stns = bundle.charging_stations.copy()
    chargers_gdf = gpd.GeoDataFrame(
        stns,
        geometry=gpd.points_from_xy(stns["lon"], stns["lat"]),
        crs="EPSG:4326",
    )
    chargers_path = out_dir / "chargers.geojson"
    chargers_gdf.to_file(chargers_path, driver="GeoJSON")

    # 2. State-level EV registrations + charger density GeoJSON
    states_gdf = bundle.admin_boundaries[bundle.admin_boundaries["level"] == "state"].copy()
    if simplify_tolerance_deg > 0:
        states_gdf["geometry"] = states_gdf["geometry"].simplify(
            simplify_tolerance_deg, preserve_topology=True
        )

    ev_by_state = (
        bundle.ev_registrations.pivot_table(
            index="state_code", columns="category", values="registrations", aggfunc="sum"
        )
        .fillna(0)
        .reset_index()
    )
    ev_by_state["total_ev"] = ev_by_state[
        [c for c in ["2W", "3W", "4W", "BUS", "LCV"] if c in ev_by_state.columns]
    ].sum(axis=1)

    if "state_code" in stns.columns:
        chg_by_state = (
            stns.groupby("state_code")
            .agg(
                station_count=("station_id", "count"),
                total_connectors=("total_connectors", "sum"),
                total_power_kw=("total_power_kw", "sum"),
            )
            .reset_index()
        )
    else:
        chg_by_state = pd.DataFrame(
            columns=["state_code", "station_count", "total_connectors", "total_power_kw"]
        )

    states_enriched = states_gdf.merge(
        ev_by_state, left_on="code", right_on="state_code", how="left"
    ).merge(chg_by_state, left_on="code", right_on="state_code", how="left")
    for col in ["2W", "3W", "4W", "BUS", "LCV", "total_ev", "station_count", "total_connectors"]:
        if col in states_enriched.columns:
            states_enriched[col] = states_enriched[col].fillna(0).astype(int)
    if "total_power_kw" in states_enriched.columns:
        states_enriched["total_power_kw"] = states_enriched["total_power_kw"].fillna(0.0)
    states_enriched["ev_per_km2"] = (
        states_enriched.get("total_ev", 0) / states_enriched["area_km2"].clip(lower=1e-3)
    ).round(2)

    states_path = out_dir / "states_ev_density.geojson"
    states_enriched.to_file(states_path, driver="GeoJSON")

    return {
        "chargers_geojson": chargers_path,
        "states_ev_density_geojson": states_path,
    }
