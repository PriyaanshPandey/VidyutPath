"""Candidate site generation, feasibility filtering, and dominance pruning (METHODOLOGY §5)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.spatial import cKDTree

from evplan.config.models import RunConfig
from evplan.spatial.h3_cells import snap_points_to_nodes

EARTH_RADIUS_KM = 6371.0
M_PER_KM = 1000.0


def _to_ecef_km(lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
    rlat = np.radians(lats)
    rlon = np.radians(lons)
    cos_lat = np.cos(rlat)
    return np.column_stack(
        [
            EARTH_RADIUS_KM * cos_lat * np.cos(rlon),
            EARTH_RADIUS_KM * cos_lat * np.sin(rlon),
            EARTH_RADIUS_KM * np.sin(rlat),
        ]
    )


def _map_poi_parcel_type(category: Any) -> str:
    txt = str(category or "").lower()
    if "fuel" in txt or "petrol" in txt:
        return "fuel_pump"
    if "mall" in txt or "supermarket" in txt or "shop" in txt:
        return "mall"
    if "parking" in txt:
        return "parking"
    return "default"


def generate_candidates(
    cfg: RunConfig,
    *,
    pois_df: pd.DataFrame | None = None,
    parcels_df: pd.DataFrame | None = None,
    grid_assets_df: pd.DataFrame | None = None,
    cells_df: pd.DataFrame | None = None,
    cell_unmet_demand: np.ndarray | None = None,
    road_nodes_df: pd.DataFrame | None = None,
    top_demand_seeds: int = 15,
    provenance: str = "OBS",
    snapshot_date: str = "2026-12-12",
) -> pd.DataFrame:
    """Generate candidate sites from POIs, parcels, substations, and high-unmet demand seeds (METHODOLOGY §5)."""
    rows: list[dict[str, Any]] = []

    def _add_row(
        *,
        site_id: str,
        source_kind: str,
        lat: float,
        lon: float,
        parcel_type: str,
        bays_max: int,
        area_m2: float,
        available: bool,
        road_access: bool,
        grid_known: bool,
        p_grid: float,
        spare_kw: float,
        needs_land_verif: bool,
    ) -> None:
        rows.append(
            {
                "site_id": site_id,
                "cand_source": source_kind,
                "lat": float(lat),
                "lon": float(lon),
                "parcel_type": parcel_type,
                "area_m2": float(area_m2),
                "bays_max": int(bays_max),
                "available": bool(available),
                "road_access": bool(road_access),
                "grid_known": bool(grid_known),
                "grid_dist_m": math.nan,
                "p_grid": float(p_grid),
                "spare_kw": float(spare_kw),
                "needs_land_verification": bool(needs_land_verif),
                "provenance": provenance,
                "source": f"evplan.sites.{source_kind}",
                "snapshot_date": snapshot_date,
            }
        )

    if pois_df is not None and not pois_df.empty:
        for idx, r in pois_df.reset_index(drop=True).iterrows():
            ptype = _map_poi_parcel_type(r.get("category", "default"))
            _add_row(
                site_id=f"POI_{r.get('poi_id', idx)}",
                source_kind="poi",
                lat=float(r["lat"]),
                lon=float(r["lon"]),
                parcel_type=ptype,
                bays_max=6 if ptype == "fuel_pump" else 8,
                area_m2=250.0,
                available=True,
                road_access=True,
                grid_known=False,
                p_grid=0.7,
                spare_kw=45.0 if ptype in {"fuel_pump", "mall"} else 0.0,
                needs_land_verif=False,
            )

    if parcels_df is not None and not parcels_df.empty:
        for idx, r in parcels_df.reset_index(drop=True).iterrows():
            _add_row(
                site_id=str(r.get("site_id", f"PARCEL_{idx}")),
                source_kind="parcel",
                lat=float(r["lat"]),
                lon=float(r["lon"]),
                parcel_type=str(r.get("parcel_type", "parking")),
                bays_max=int(r.get("bays_max", 6)),
                area_m2=float(r.get("area_m2", 300.0)),
                available=bool(r.get("available", True)),
                road_access=bool(r.get("road_access", True)),
                grid_known=bool(r.get("grid_known", False)),
                p_grid=float(r.get("p_grid", 0.7)),
                spare_kw=float(r.get("spare_kw", 0.0)),
                needs_land_verif=False,
            )

    if grid_assets_df is not None and not grid_assets_df.empty:
        subs = grid_assets_df[
            grid_assets_df["type"].astype(str).str.lower().isin(["substation", "transformer"])
        ]
        for idx, r in subs.reset_index(drop=True).iterrows():
            if pd.isna(r.get("lat")) or pd.isna(r.get("lon")):
                continue
            comp = bool(r.get("completeness_flag", False))
            _add_row(
                site_id=f"SUB_{r.get('asset_id', idx)}",
                source_kind="substation",
                lat=float(r["lat"]),
                lon=float(r["lon"]),
                parcel_type="substation",
                bays_max=8,
                area_m2=350.0,
                available=True,
                road_access=True,
                grid_known=comp,
                p_grid=0.95 if comp else 0.75,
                spare_kw=float(r.get("capacity_kva") or 150.0) * 0.25 if comp else 45.0,
                needs_land_verif=True,
            )

    if cells_df is not None and not cells_df.empty and top_demand_seeds > 0:
        scores = (
            np.asarray(cell_unmet_demand, dtype=float)
            if cell_unmet_demand is not None
            else cells_df["pop"].to_numpy(dtype=float)
        )
        top_idx = np.argsort(-scores)[: min(top_demand_seeds, len(cells_df))]
        for idx in top_idx:
            crow = cells_df.iloc[int(idx)]
            _add_row(
                site_id=f"SEED_{crow['h3_id']}",
                source_kind="demand_seed",
                lat=float(crow["lat"]),
                lon=float(crow["lon"]),
                parcel_type="demand_seed",
                bays_max=6,
                area_m2=200.0,
                available=True,
                road_access=True,
                grid_known=False,
                p_grid=0.5,
                spare_kw=0.0,
                needs_land_verif=True,
            )

    cand_df = pd.DataFrame(rows)
    if cand_df.empty:
        return cand_df

    # Compute nearest grid distance when grid assets with coordinates are supplied
    if grid_assets_df is not None and {"lat", "lon"}.issubset(grid_assets_df.columns):
        g_valid = grid_assets_df.dropna(subset=["lat", "lon"])
        if not g_valid.empty:
            g_tree = cKDTree(
                _to_ecef_km(g_valid["lat"].to_numpy(float), g_valid["lon"].to_numpy(float))
            )
            c_xyz = _to_ecef_km(cand_df["lat"].to_numpy(float), cand_df["lon"].to_numpy(float))
            dists_km, _ = g_tree.query(c_xyz, k=1)
            cand_df["grid_dist_m"] = dists_km * M_PER_KM
            cand_df["grid_known"] = True

    # Unknown grid defaults to 0 m line assumption with grid_known=False flag (A-10)
    cand_df["grid_dist_m"] = cand_df["grid_dist_m"].fillna(0.0)

    if road_nodes_df is not None and not road_nodes_df.empty:
        cand_df["node_id"] = snap_points_to_nodes(
            cand_df["lat"].to_numpy(float),
            cand_df["lon"].to_numpy(float),
            road_nodes_df,
        )
        # Compute snap distance in meters (S-03 check)
        node_lookup = road_nodes_df.set_index("node_id")[["lat", "lon"]]
        snapped_coords = node_lookup.loc[cand_df["node_id"]]
        c_xyz = _to_ecef_km(cand_df["lat"].to_numpy(float), cand_df["lon"].to_numpy(float))
        n_xyz = _to_ecef_km(
            snapped_coords["lat"].to_numpy(float), snapped_coords["lon"].to_numpy(float)
        )
        cand_df["road_snap_dist_m"] = np.linalg.norm(c_xyz - n_xyz, axis=1) * M_PER_KM
    else:
        cand_df["node_id"] = None
        cand_df["road_snap_dist_m"] = 0.0

    # Attach region cost multiplier default
    if "region_multiplier" not in cand_df.columns:
        cand_df["region_multiplier"] = 1.0
    return cand_df


def filter_candidates(
    candidates_df: pd.DataFrame,
    existing_stations_df: pd.DataFrame | None,
    cfg: RunConfig,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Apply hard feasibility filters (road, spacing, land, grid with A-10 unknown rule).

    Missing grid data (`grid_known=False`) is NEVER rejected as far; it is kept and flagged.
    Returns `(filtered_df, attrition_counts)`.
    """
    if candidates_df.empty:
        return candidates_df.copy(), {"initial": 0, "kept": 0}

    df = candidates_df.copy()
    attrition: dict[str, int] = {"initial": int(len(df))}

    # 1. Road access
    road_ok = df["road_access"].astype(bool)
    attrition["dropped_no_road"] = int((~road_ok).sum())
    df = df.loc[road_ok].copy()

    # 2. Land / bays availability
    land_ok = df["available"].astype(bool) & (df["bays_max"].astype(int) >= 1)
    attrition["dropped_no_land"] = int((~land_ok).sum())
    df = df.loc[land_ok].copy()

    # 3. Minimum spacing to existing chargers (S-02)
    min_sp_m = float(cfg.params.spatial.min_candidate_spacing_m)
    if (
        existing_stations_df is not None
        and not existing_stations_df.empty
        and not df.empty
        and min_sp_m > 0
    ):
        ex_tree = cKDTree(
            _to_ecef_km(
                existing_stations_df["lat"].to_numpy(float),
                existing_stations_df["lon"].to_numpy(float),
            )
        )
        c_xyz = _to_ecef_km(df["lat"].to_numpy(float), df["lon"].to_numpy(float))
        dists_km, _ = ex_tree.query(c_xyz, k=1)
        sp_ok = (dists_km * M_PER_KM) >= min_sp_m
        attrition["dropped_too_close_existing"] = int((~sp_ok).sum())
        df = df.loc[sp_ok].copy()
    else:
        attrition["dropped_too_close_existing"] = 0

    # 4. Grid feasibility (A-10: unknown grid data stays in, flagged)
    p_min = float(cfg.costs.min_grid_feasibility_prob)
    grid_ok = (~df["grid_known"].astype(bool)) | (df["p_grid"].astype(float) >= p_min)
    attrition["dropped_grid_infeasible"] = int((~grid_ok).sum())
    df = df.loc[grid_ok].copy()
    df["grid_unknown_flag"] = ~df["grid_known"].astype(bool)
    attrition["kept"] = int(len(df))
    return df.reset_index(drop=True), attrition


def prune_dominated(
    candidates_df: pd.DataFrame,
    a_cand_csr: sparse.csr_matrix,
    base_costs: np.ndarray,
) -> tuple[pd.DataFrame, np.ndarray, list[int]]:
    """Dominance pruning (METHODOLOGY §5): drop i if i' strictly dominates i on coverage, cost, and bays.

    Returns `(kept_df, kept_indices, dropped_indices)`.
    """
    n = len(candidates_df)
    if n <= 1:
        return candidates_df.copy(), np.arange(n, dtype=int), []

    a_csc = a_cand_csr.tocsc()
    bays = candidates_df["bays_max"].to_numpy(dtype=int)
    spare_kw = candidates_df["spare_kw"].to_numpy(dtype=float)

    # Precompute non-zero cell sets & column vectors for fast containment checks
    col_cells: list[set[int]] = []
    for col in range(n):
        start, end = a_csc.indptr[col], a_csc.indptr[col + 1]
        col_cells.append(set(a_csc.indices[start:end].tolist()))

    # Sort candidates by cost ascending so cheaper candidates are checked as dominators first
    order = np.argsort(base_costs)
    dominated = np.zeros(n, dtype=bool)
    dropped: list[int] = []

    for pos_i in range(n):
        i = int(order[pos_i])
        if dominated[i]:
            continue
        cells_i = col_cells[i]
        if not cells_i:
            # Zero-reach candidate is dominated by any reachable candidate (or useless)
            continue
        col_i = a_csc[:, i].toarray().ravel()
        for pos_j in range(pos_i):
            j = int(order[pos_j])
            if dominated[j]:
                continue
            if base_costs[j] > base_costs[i]:
                continue
            if bays[j] < bays[i] or spare_kw[j] < spare_kw[i]:
                continue
            if not cells_i.issubset(col_cells[j]):
                continue
            col_j = a_csc[:, j].toarray().ravel()
            if np.all(col_j >= col_i - 1e-12):
                dominated[i] = True
                dropped.append(i)
                break

    kept_idx = np.where(~dominated)[0]
    return candidates_df.iloc[kept_idx].reset_index(drop=True), kept_idx, dropped
