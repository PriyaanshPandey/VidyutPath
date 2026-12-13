"""Real-data ingestion, boundary matching, quarantine reporting, and Parquet snapshotting (DATA_DICTIONARY D1-D15)."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
from rapidfuzz import fuzz, process

from evplan.config.models import RunConfig
from evplan.data.dedup import dedupe_stations
from evplan.data.schemas import validate_table
from evplan.exceptions import DataValidationError

STOPWORDS = {"of", "and", "the", "ut", "state", "island", "islands"}
SQ_M_PER_SQ_KM = 1000.0 * 1000.0


def _resolve(root_dir: Path, rel_or_abs: str) -> Path:
    p = Path(rel_or_abs)
    return p if p.is_absolute() else (root_dir / p)


def normalize_admin_name(name: Any) -> str:
    """Normalise administrative names without any hardcoded state lookup."""
    txt = str(name or "").lower().replace("&", " and ")
    txt = re.sub(r"[^a-z0-9\s]+", " ", txt)
    tokens = [t for t in txt.split() if t not in STOPWORDS]
    return " ".join(tokens)


def _acronym(norm_name: str) -> str:
    return "".join(tok[0] for tok in norm_name.split() if tok)


def match_admin_names(
    source_names: list[str],
    target_names: list[str],
    *,
    score_cutoff: float = 75.0,
) -> dict[str, str | None]:
    """Algorithmically align admin names across datasets via normalisation, acronyms, and fuzzy match."""
    norm_to_target = {normalize_admin_name(t): t for t in target_names}
    acro_to_target = {_acronym(normalize_admin_name(t)): t for t in target_names}
    compact_to_target = {normalize_admin_name(t).replace(" ", ""): t for t in target_names}
    norm_keys = list(norm_to_target.keys())

    mapping: dict[str, str | None] = {}
    for src in source_names:
        norm = normalize_admin_name(src)
        compact = norm.replace(" ", "")
        if norm in norm_to_target:
            mapping[src] = norm_to_target[norm]
        elif compact in acro_to_target:
            mapping[src] = acro_to_target[compact]
        elif compact in compact_to_target:
            mapping[src] = compact_to_target[compact]
        else:
            best = process.extractOne(norm, norm_keys, scorer=fuzz.token_sort_ratio)
            if best is not None and float(best[1]) >= score_cutoff:
                mapping[src] = norm_to_target[best[0]]
            else:
                mapping[src] = None
    return mapping


@dataclass
class DatasetBundle:
    """Validated collection of canonical D1-D15 tables with provenance and quality metadata."""

    tier: str
    snapshot_id: str
    snapshot_date: str
    admin_boundaries: gpd.GeoDataFrame
    ev_registrations: pd.DataFrame
    ev_registrations_yearly: pd.DataFrame
    charging_stations: pd.DataFrame
    charger_units: pd.DataFrame
    traffic_aadt: pd.DataFrame
    quarantine: dict[str, pd.DataFrame] = field(default_factory=dict)
    dedup_conflicts: pd.DataFrame = field(default_factory=pd.DataFrame)
    quality_report: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)


def _load_real_boundaries(cfg: RunConfig, root_dir: Path, snapshot_date: str) -> gpd.GeoDataFrame:
    bdir = _resolve(root_dir, cfg.data_sources.admin_boundaries_dir)
    states_path = bdir / "india_states.geojson"
    districts_path = bdir / "india_districts.geojson"
    if not states_path.exists() or not districts_path.exists():
        raise DataValidationError(
            "Missing D4 boundary GeoJSON files",
            details={"expected_dir": str(bdir)},
        )

    states_raw = gpd.read_file(states_path).to_crs(cfg.params.spatial.crs_storage)
    states_raw["geometry"] = states_raw["geometry"].make_valid()
    states_metric = states_raw.to_crs(cfg.params.spatial.crs_metric)

    states_gdf = gpd.GeoDataFrame(
        {
            "level": "state",
            "code": states_raw["shapeID"].astype(str),
            "name": states_raw["shapeName"].astype(str),
            "parent_code": None,
            "area_km2": (states_metric.geometry.area / SQ_M_PER_SQ_KM).clip(lower=1e-3),
            "region_type": "urban",
            "provenance": "OBS",
            "source": "geoBoundaries-IND-ADM1",
            "snapshot_date": snapshot_date,
        },
        geometry=states_raw.geometry,
        crs=cfg.params.spatial.crs_storage,
    )

    dist_raw = gpd.read_file(districts_path).to_crs(cfg.params.spatial.crs_storage)
    dist_raw["geometry"] = dist_raw["geometry"].make_valid()
    dist_metric = dist_raw.to_crs(cfg.params.spatial.crs_metric)

    # Spatial join district representative points to parent state code
    dist_pts = gpd.GeoDataFrame(
        {"idx": dist_raw.index},
        geometry=dist_raw.geometry.representative_point(),
        crs=cfg.params.spatial.crs_storage,
    )
    joined = gpd.sjoin(dist_pts, states_gdf[["code", "geometry"]], how="left", predicate="within")
    joined = joined.drop_duplicates(subset=["idx"]).set_index("idx")
    parent_codes = joined.reindex(dist_raw.index)["code"]

    # Nearest fallback for any coastal border sliver (both layers in metric CRS)
    missing_mask = parent_codes.isna()
    if bool(missing_mask.any()):
        nearest = gpd.sjoin_nearest(
            dist_pts.loc[missing_mask].to_crs(cfg.params.spatial.crs_metric),
            states_gdf[["code", "geometry"]].to_crs(cfg.params.spatial.crs_metric),
            how="left",
        ).drop_duplicates(subset=["idx"])
        parent_codes.loc[missing_mask] = nearest.set_index("idx")["code"]

    districts_gdf = gpd.GeoDataFrame(
        {
            "level": "district",
            "code": dist_raw["shapeID"].astype(str),
            "name": dist_raw["shapeName"].astype(str),
            "parent_code": parent_codes.astype(str),
            "area_km2": (dist_metric.geometry.area / SQ_M_PER_SQ_KM).clip(lower=1e-3),
            "region_type": "urban",
            "provenance": "OBS",
            "source": "geoBoundaries-IND-ADM2",
            "snapshot_date": snapshot_date,
        },
        geometry=dist_raw.geometry,
        crs=cfg.params.spatial.crs_storage,
    )

    combined = gpd.GeoDataFrame(
        pd.concat([states_gdf, districts_gdf], ignore_index=True),
        crs=cfg.params.spatial.crs_storage,
    )
    return combined


def _fill_missing_rto_code(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    out = df.copy()
    raw_code = out["rto_code"].fillna("").astype(str).str.strip()
    missing_mask = raw_code == ""
    n_missing = int(missing_mask.sum())
    if n_missing > 0:
        fallback = "UNSPEC_" + out.loc[missing_mask, "rto_name"].fillna("UNKNOWN").astype(
            str
        ).str.replace(r"[^A-Za-z0-9]+", "_", regex=True).str.strip("_")
        raw_code = raw_code.where(~missing_mask, fallback)
    out["rto_code"] = raw_code
    return out, n_missing


def _load_real_vahan(
    cfg: RunConfig,
    root_dir: Path,
    boundaries: gpd.GeoDataFrame,
    snapshot_date: str,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    master_raw = pd.read_csv(
        _resolve(root_dir, cfg.data_sources.vahan_master_csv), keep_default_na=False
    )
    yearly_raw = pd.read_csv(
        _resolve(root_dir, cfg.data_sources.vahan_yearly_csv), keep_default_na=False
    )
    state_totals_df = pd.read_csv(
        _resolve(root_dir, cfg.data_sources.vahan_state_totals_csv), keep_default_na=False
    )
    rto_map_raw = pd.read_csv(
        _resolve(root_dir, cfg.data_sources.vahan_rto_mapping_csv), keep_default_na=False
    )

    master_df, missing_rto_codes = _fill_missing_rto_code(master_raw)
    yearly_df, _ = _fill_missing_rto_code(yearly_raw)
    rto_map_df, _ = _fill_missing_rto_code(rto_map_raw)

    states_df = boundaries[boundaries["level"] == "state"]
    districts_df = boundaries[boundaries["level"] == "district"]
    state_name_to_code = dict(zip(states_df["name"], states_df["code"], strict=False))
    vahan_to_d4 = match_admin_names(
        sorted(master_df["state"].unique().tolist()),
        sorted(states_df["name"].unique().tolist()),
    )

    merged = master_df.merge(
        rto_map_df[["state", "rto_code", "district", "mapping_confidence", "notes"]],
        on=["state", "rto_code"],
        how="left",
    )

    quarantine_rows: list[pd.DataFrame] = []
    low_conf = merged[merged["mapping_confidence"].isin(["low"]) | merged["district"].isna()].copy()
    if not low_conf.empty:
        low_conf["quarantine_reason"] = low_conf["mapping_confidence"].fillna("unmapped_rto")
        quarantine_rows.append(low_conf)

    # Map district name inside matched state to D4 district code where possible
    dist_lookup: dict[tuple[str, str], str] = {}
    for _, drow in districts_df.iterrows():
        dist_lookup[(str(drow["parent_code"]), normalize_admin_name(drow["name"]))] = str(
            drow["code"]
        )

    matched_district_codes: list[str] = []
    for _, row in merged.iterrows():
        d4_state_name = vahan_to_d4.get(str(row["state"]))
        s_code = state_name_to_code.get(d4_state_name or "", str(row["state"]))
        d_norm = normalize_admin_name(row.get("district", ""))
        d_code = dist_lookup.get((s_code, d_norm), str(row["rto_code"]))
        matched_district_codes.append(d_code)
    merged["mapped_region_code"] = matched_district_codes

    cat_map = {
        "two_wheeler": "2W",
        "three_wheeler": "3W",
        "four_wheeler": "4W",
        "bus": "BUS",
    }
    long_parts: list[pd.DataFrame] = []
    for col, cat in cat_map.items():
        part = pd.DataFrame(
            {
                "state_code": merged["state"].map(
                    lambda s: state_name_to_code.get(vahan_to_d4.get(str(s), "") or "", str(s))
                ),
                "state_name": merged["state"].astype(str),
                "region_code": merged["rto_code"].astype(str),
                "district_code": merged["mapped_region_code"].astype(str),
                "district_name": merged["district"].fillna("UNKNOWN").astype(str),
                "mapping_confidence": merged["mapping_confidence"].fillna("unmapped").astype(str),
                "category": cat,
                "fuel_class": "BEV",
                "year": int(cfg.params.base_year),
                "registrations": merged[col].fillna(0).astype(int),
                "provenance": "OBS",
                "source": "VAHAN-BOV",
                "snapshot_date": snapshot_date,
            }
        )
        long_parts.append(part)
    ev_reg = pd.concat(long_parts, ignore_index=True)

    # Yearly series for forecasting backtests (2014..2026)
    year_cols = [c for c in yearly_df.columns if re.fullmatch(r"y\d{4}", str(c))]
    yearly_long = yearly_df.melt(
        id_vars=["state", "rto_code", "rto_name"],
        value_vars=year_cols,
        var_name="year_col",
        value_name="registrations",
    )
    yearly_long["year"] = yearly_long["year_col"].str.slice(1).astype(int)
    yearly_long["state_code"] = yearly_long["state"].map(
        lambda s: state_name_to_code.get(vahan_to_d4.get(str(s), "") or "", str(s))
    )
    yearly_long["region_code"] = yearly_long["rto_code"].astype(str)
    yearly_long["provenance"] = "OBS"
    yearly_long["source"] = "VAHAN-BOV-YEARLY"
    yearly_long["snapshot_date"] = snapshot_date

    # Check state reconciliation against ev_state_totals.csv
    rto_sum_by_state = master_df.groupby("state")["total_bov"].sum()
    tot_by_state = state_totals_df.set_index("state")["total_bov"]
    max_diff = float((rto_sum_by_state - tot_by_state).abs().max())

    vahan_meta = {
        "total_bov": int(pd.to_numeric(master_df["total_bov"], errors="coerce").sum()),
        "states_count": int(master_df["state"].nunique()),
        "rto_count": int(len(master_df)),
        "missing_rto_codes_filled": missing_rto_codes,
        "d4_state_matched": int(sum(1 for v in vahan_to_d4.values() if v is not None)),
        "state_reconciliation_max_diff": max_diff,
        "low_confidence_rtos": int(len(low_conf)),
    }
    quarantine_df = (
        pd.concat(quarantine_rows, ignore_index=True) if quarantine_rows else pd.DataFrame()
    )
    return ev_reg, yearly_long, quarantine_df, vahan_meta


def _infer_charger_type(row: pd.Series, cfg: RunConfig) -> str:
    kw = float(row.get("power_kw", 7.4))
    conn = str(row.get("connector", "")).lower()
    if "lev" in conn or kw <= 5.0:
        return "LEV_AC_3_3"
    if kw < 20.0:
        return "AC_7_4"
    if kw < 45.0:
        return "DC_30"
    if kw < 90.0:
        return "DC_60"
    if kw < 180.0:
        return "DC_120"
    return "HD_DC_240"


def _load_real_chargers(
    cfg: RunConfig,
    root_dir: Path,
    boundaries: gpd.GeoDataFrame,
    snapshot_date: str,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    raw = pd.read_csv(_resolve(root_dir, cfg.data_sources.chargers_csv))
    raw["lat"] = pd.to_numeric(raw["Latitude"], errors="coerce")
    raw["lon"] = pd.to_numeric(raw["Longitude"], errors="coerce")
    raw["power_kw"] = (
        pd.to_numeric(raw["Charger Rating"], errors="coerce").fillna(7.4).clip(lower=0.5)
    )
    raw["conn_count"] = (
        pd.to_numeric(raw["No. of Connector"], errors="coerce").fillna(1).clip(lower=1).astype(int)
    )

    states_df = boundaries[boundaries["level"] == "state"]
    minx, miny, maxx, maxy = states_df.total_bounds
    valid_coord_mask = (
        raw["lat"].notna()
        & raw["lon"].notna()
        & (raw["lon"] >= minx - 0.5)
        & (raw["lon"] <= maxx + 0.5)
        & (raw["lat"] >= miny - 0.5)
        & (raw["lat"] <= maxy + 0.5)
    )

    quarantine_chargers = raw.loc[~valid_coord_mask].copy()
    if not quarantine_chargers.empty:
        quarantine_chargers["quarantine_reason"] = "invalid_or_out_of_bbox_coord"

    clean = raw.loc[valid_coord_mask].reset_index(drop=True).copy()
    clean["station_id"] = [f"REAL_STN_{i:06d}" for i in range(len(clean))]
    clean["station_name"] = clean["Location"].fillna(clean["City/Village"]).fillna("").astype(str)
    clean["operator"] = clean["CPO Name"].fillna("Unknown").astype(str)
    clean["govt_private"] = clean["Govt/Private"].fillna("Unknown").astype(str)
    clean["district_raw"] = clean["District"].fillna("").astype(str)
    clean["city_village"] = clean["City/Village"].fillna("").astype(str)
    conn_lbls = clean["Types of Chargers Installed/ Connector"].fillna("Unknown").astype(str)
    clean["unit_summary"] = [
        f"{int(n_c)}x {c_lbl} ({p_kw:g}kW)"
        for n_c, c_lbl, p_kw in zip(clean["conn_count"], conn_lbls, clean["power_kw"], strict=True)
    ]
    clean["access"] = "public"
    clean["status"] = "operational"
    clean["uptime"] = float(cfg.params.demand.existing_uptime_default)
    clean["total_connectors"] = clean["conn_count"]
    clean["total_power_kw"] = clean["power_kw"] * clean["conn_count"]
    clean["provenance"] = "OBS"
    clean["source"] = "BEE-OCM-India"
    clean["snapshot_date"] = snapshot_date

    # Spatial join stations to state boundary
    pts_gdf = gpd.GeoDataFrame(
        {"station_id": clean["station_id"]},
        geometry=gpd.points_from_xy(clean["lon"], clean["lat"]),
        crs=cfg.params.spatial.crs_storage,
    )
    joined_state = gpd.sjoin(
        pts_gdf, states_df[["code", "name", "geometry"]], how="left", predicate="within"
    ).drop_duplicates(subset=["station_id"])
    clean["state_code"] = (
        clean["station_id"]
        .map(joined_state.set_index("station_id")["code"])
        .fillna("OUTSIDE_BOUNDARY")
        .astype(str)
    )

    deduped_stations, dedup_conflicts = dedupe_stations(
        clean,
        distance_m=cfg.params.spatial.dedup_distance_m,
        name_score_min=cfg.params.spatial.dedup_name_score_min,
    )

    # Map every raw unit row to its canonical deduplicated station_id so multi-gun
    # stations retain all individual charger types & kW ratings.
    raw_to_canonical: dict[str, str] = {}
    for _, srow in deduped_stations[["station_id", "source_ids"]].iterrows():
        canon = str(srow["station_id"])
        for src_id in json.loads(str(srow["source_ids"])):
            raw_to_canonical[str(src_id)] = canon

    units = pd.DataFrame(
        {
            "unit_id": [f"REAL_UNIT_{i:06d}" for i in range(len(clean))],
            "station_id": clean["station_id"].map(raw_to_canonical).astype(str),
            "connector": clean["Types of Chargers Installed/ Connector"]
            .fillna("Unknown")
            .astype(str),
            "power_kw": clean["power_kw"].astype(float),
            "count": clean["conn_count"].astype(int),
            "provenance": "OBS",
            "source": "BEE-OCM-India",
            "snapshot_date": snapshot_date,
        }
    )
    units["charger_type"] = units.apply(lambda r: _infer_charger_type(r, cfg), axis=1)

    meta = {
        "raw_rows": int(len(raw)),
        "quarantined_coords": int(len(quarantine_chargers)),
        "valid_rows": int(len(clean)),
        "deduped_rows": int(len(deduped_stations)),
        "dedup_reduction_pct": round((1.0 - len(deduped_stations) / max(1, len(clean))) * 100.0, 2),
        "outside_state_polygon_count": int((clean["state_code"] == "OUTSIDE_BOUNDARY").sum()),
    }
    return deduped_stations, units, dedup_conflicts, quarantine_chargers, meta


def _load_real_traffic(cfg: RunConfig, root_dir: Path, snapshot_date: str) -> pd.DataFrame:
    df = pd.read_csv(_resolve(root_dir, cfg.data_sources.traffic_csv))
    df["lat"] = pd.to_numeric(df["latitude"], errors="coerce")
    df["lon"] = pd.to_numeric(df["longitude"], errors="coerce")
    df = df.dropna(subset=["lat", "lon"]).reset_index(drop=True)
    return pd.DataFrame(
        {
            "segment_id": [f"IHMCL_{i:04d}" for i in range(len(df))],
            "plaza_name": df["plaza_name_report"].astype(str),
            "lat": df["lat"].astype(float),
            "lon": df["lon"].astype(float),
            "aadt": pd.to_numeric(df["total_cnt"], errors="coerce").fillna(0.0) / 31.0,
            "car_jeep_cnt": pd.to_numeric(df["car_jeep_cnt"], errors="coerce").fillna(0.0),
            "bus_truck_cnt": pd.to_numeric(df["bus_truck_cnt"], errors="coerce").fillna(0.0),
            "provenance": "OBS",
            "source": "IHMCL-FASTag-2026-01",
            "snapshot_date": snapshot_date,
        }
    )


def load_real_india(
    cfg: RunConfig,
    *,
    root_dir: Path | None = None,
    save_snapshot: bool = True,
) -> DatasetBundle:
    """Load, validate, deduplicate, and snapshot all real India datasets."""
    repo_root = root_dir or Path(__file__).resolve().parents[2]
    snapshot_date = datetime.now(UTC).strftime("%Y-%m-%d")

    boundaries = _load_real_boundaries(cfg, repo_root, snapshot_date)
    boundaries_val, bnd_report = validate_table(
        "admin_boundaries", boundaries, expected_crs=cfg.params.spatial.crs_storage
    )

    ev_reg, ev_yearly, q_vahan, vahan_meta = _load_real_vahan(
        cfg, repo_root, boundaries_val, snapshot_date
    )
    ev_reg_val, ev_report = validate_table("ev_registrations", ev_reg)

    stations, units, dedup_conflicts, q_chargers, charger_meta = _load_real_chargers(
        cfg, repo_root, boundaries_val, snapshot_date
    )
    stations_val, stn_report = validate_table("charging_stations", stations)
    units_val, unit_report = validate_table("charger_units", units)

    traffic = _load_real_traffic(cfg, repo_root, snapshot_date)
    traffic_val, traffic_report = validate_table("traffic_aadt", traffic)

    # Check presence of raster/grid/OSM datasets (loaded lazily by spatial/sites modules)
    extra_sources_status: dict[str, dict[str, Any]] = {}
    for key in [
        "population_tif",
        "nightlights_tif",
        "nh_gpkg",
        "highways_gpkg",
        "corridors_gpkg",
        "pois_gpkg",
        "roads_pbf",
        "electricity_points_csv",
        "electricity_lines_geojson",
    ]:
        p = _resolve(repo_root, getattr(cfg.data_sources, key))
        extra_sources_status[key] = {
            "exists": p.exists(),
            "size_mb": round(p.stat().st_size / (1024.0 * 1024.0), 2) if p.exists() else 0.0,
        }

    snapshot_id = f"real_india_{cfg.run_id}"
    quality_report: dict[str, Any] = {
        "snapshot_id": snapshot_id,
        "tier": "REAL",
        "snapshot_date": snapshot_date,
        "tables": {
            "admin_boundaries": bnd_report,
            "ev_registrations": ev_report,
            "charging_stations": stn_report,
            "charger_units": unit_report,
            "traffic_aadt": traffic_report,
        },
        "vahan_summary": vahan_meta,
        "charger_summary": charger_meta,
        "external_rasters_and_gis": extra_sources_status,
        "missing_real_datasets": [
            "D2 ev_forecast (derived from 2014-2026 VAHAN history in P03)",
            "D10 land_parcels (fallback to OSM POIs + demand-seeded road nodes)",
            "D12 cost_catalog & D13 vehicle_params (ASSUM placeholders in config/)",
            "D15 urbanisation_housing (ASSUM Beta priors)",
            "A-13 real charger session/utilisation logs (unavailable)",
        ],
    }

    bundle = DatasetBundle(
        tier="REAL",
        snapshot_id=snapshot_id,
        snapshot_date=snapshot_date,
        admin_boundaries=boundaries_val,
        ev_registrations=ev_reg_val,
        ev_registrations_yearly=ev_yearly,
        charging_stations=stations_val,
        charger_units=units_val,
        traffic_aadt=traffic_val,
        quarantine={"vahan_low_conf": q_vahan, "chargers_invalid": q_chargers},
        dedup_conflicts=dedup_conflicts,
        quality_report=quality_report,
        extra={"vahan_meta": vahan_meta, "charger_meta": charger_meta},
    )

    if save_snapshot:
        _persist_snapshot(cfg, repo_root, bundle)

    return bundle


def _persist_snapshot(cfg: RunConfig, root_dir: Path, bundle: DatasetBundle) -> None:
    snap_dir = _resolve(root_dir, cfg.data_sources.snapshots_dir) / bundle.snapshot_id
    qual_dir = _resolve(root_dir, cfg.data_sources.quality_reports_dir) / bundle.snapshot_id
    snap_dir.mkdir(parents=True, exist_ok=True)
    qual_dir.mkdir(parents=True, exist_ok=True)

    files_written: dict[str, str] = {}
    tables_to_save: dict[str, pd.DataFrame] = {
        "ev_registrations": bundle.ev_registrations,
        "ev_registrations_yearly": bundle.ev_registrations_yearly,
        "charging_stations": bundle.charging_stations,
        "charger_units": bundle.charger_units,
        "traffic_aadt": bundle.traffic_aadt,
        "dedup_conflicts": bundle.dedup_conflicts,
    }
    for name, df in tables_to_save.items():
        fpath = snap_dir / f"{name}.parquet"
        df.to_parquet(fpath, index=False)
        files_written[f"{name}.parquet"] = hashlib.sha256(fpath.read_bytes()).hexdigest()

    bnd_path = snap_dir / "admin_boundaries.parquet"
    bundle.admin_boundaries.to_parquet(bnd_path, index=False)
    files_written["admin_boundaries.parquet"] = hashlib.sha256(bnd_path.read_bytes()).hexdigest()

    manifest = {
        "snapshot_id": bundle.snapshot_id,
        "tier": bundle.tier,
        "snapshot_date": bundle.snapshot_date,
        "run_id": cfg.run_id,
        "sha256": files_written,
    }
    (snap_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (qual_dir / "report.json").write_text(
        json.dumps(bundle.quality_report, indent=2, default=str), encoding="utf-8"
    )


def load_cached_snapshot(
    cfg: RunConfig,
    *,
    root_dir: Path | None = None,
) -> DatasetBundle | None:
    """Load an existing validated Parquet snapshot if available for `cfg.run_id`."""
    repo_root = root_dir or Path(__file__).resolve().parents[2]
    snapshot_id = f"real_india_{cfg.run_id}"
    snap_dir = _resolve(repo_root, cfg.data_sources.snapshots_dir) / snapshot_id
    qual_dir = _resolve(repo_root, cfg.data_sources.quality_reports_dir) / snapshot_id
    manifest_path = snap_dir / "manifest.json"
    report_path = qual_dir / "report.json"
    if not manifest_path.exists() or not report_path.exists():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    return DatasetBundle(
        tier=str(manifest.get("tier", "REAL")),
        snapshot_id=snapshot_id,
        snapshot_date=str(manifest.get("snapshot_date", "")),
        admin_boundaries=gpd.read_parquet(snap_dir / "admin_boundaries.parquet"),
        ev_registrations=pd.read_parquet(snap_dir / "ev_registrations.parquet"),
        ev_registrations_yearly=pd.read_parquet(snap_dir / "ev_registrations_yearly.parquet"),
        charging_stations=pd.read_parquet(snap_dir / "charging_stations.parquet"),
        charger_units=pd.read_parquet(snap_dir / "charger_units.parquet"),
        traffic_aadt=pd.read_parquet(snap_dir / "traffic_aadt.parquet"),
        dedup_conflicts=pd.read_parquet(snap_dir / "dedup_conflicts.parquet"),
        quality_report=report,
        extra={
            "vahan_meta": report.get("vahan_summary", {}),
            "charger_meta": report.get("charger_summary", {}),
        },
    )


def load_all(
    cfg: RunConfig,
    *,
    tier: str = "REAL",
    root_dir: Path | None = None,
    save_snapshot: bool = True,
    use_cache: bool = True,
) -> DatasetBundle:
    """Unified entry point to load REAL India or SYNTH India dataset bundle."""
    if tier.upper() == "REAL":
        if use_cache:
            cached = load_cached_snapshot(cfg, root_dir=root_dir)
            if cached is not None:
                return cached
        return load_real_india(cfg, root_dir=root_dir, save_snapshot=save_snapshot)
    if tier.upper() == "SYNTH":
        from evplan.synth.india import make_india

        return make_india(seed=cfg.params.seed, cfg=cfg)
    raise DataValidationError(f"Unsupported dataset tier: {tier}", details={"tier": tier})
