"""Seeded synthetic India fixture generator (P01, DATA_DICTIONARY D1-D15, CONTEXT §7)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import box

from evplan.config import RunConfig, load_config
from evplan.data.dedup import dedupe_stations
from evplan.data.ingest import DatasetBundle
from evplan.data.schemas import validate_table

SQ_M_PER_SQ_KM = 1000.0 * 1000.0


def make_india(
    seed: int = 20261212,
    cfg: RunConfig | None = None,
    *,
    output_dir: Path | None = None,
) -> DatasetBundle:
    """Generate a deterministic 5-state, 12-city synthetic India DatasetBundle tagged SYNTH."""
    run_cfg = cfg or load_config()
    rng = np.random.default_rng(seed)
    snapshot_date = "2026-12-12"

    # 5 non-overlapping synthetic states inside (74..84, 16..24)
    state_specs = [
        ("SYN_S1", "State Alpha", 74.0, 16.0, 77.0, 20.0, 1.0, 0.85, 3, "urban"),
        ("SYN_S2", "State Beta", 77.0, 16.0, 80.5, 20.0, 1.2, 0.65, 3, "urban"),
        ("SYN_S3", "State Gamma", 80.5, 16.0, 84.0, 20.0, 0.9, 0.45, 2, "peri_urban"),
        ("SYN_S4", "State Delta", 74.0, 20.0, 79.0, 24.0, 1.1, 0.55, 2, "urban"),
        ("SYN_S5", "State Epsilon", 79.0, 20.0, 84.0, 24.0, 0.8, 0.30, 2, "rural"),
    ]

    bnd_rows: list[dict[str, Any]] = []
    city_meta: list[dict[str, Any]] = []
    city_counter = 1

    for s_code, s_name, x0, y0, x1, y1, cost_mult, urban_share, n_cities, reg_type in state_specs:
        s_poly = box(x0, y0, x1, y1)
        bnd_rows.append(
            {
                "level": "state",
                "code": s_code,
                "name": s_name,
                "parent_code": None,
                "region_type": reg_type,
                "cost_multiplier": cost_mult,
                "urban_share": urban_share,
                "geometry": s_poly,
                "provenance": "SYNTH",
                "source": "evplan.synth.make_india",
                "snapshot_date": snapshot_date,
            }
        )
        dx = (x1 - x0) / n_cities
        for idx in range(n_cities):
            cx0 = x0 + idx * dx + 0.05
            cx1 = x0 + (idx + 1) * dx - 0.05
            cy0 = y0 + 0.1
            cy1 = y1 - 0.1
            c_code = f"SYN_C{city_counter:02d}"
            c_name = f"City {city_counter:02d}"
            city_counter += 1
            c_poly = box(cx0, cy0, cx1, cy1)
            c_reg_type = (
                "rural"
                if reg_type == "rural"
                else ("peri_urban" if idx == n_cities - 1 and n_cities > 2 else "urban")
            )
            bnd_rows.append(
                {
                    "level": "city",
                    "code": c_code,
                    "name": c_name,
                    "parent_code": s_code,
                    "region_type": c_reg_type,
                    "cost_multiplier": cost_mult,
                    "urban_share": urban_share,
                    "geometry": c_poly,
                    "provenance": "SYNTH",
                    "source": "evplan.synth.make_india",
                    "snapshot_date": snapshot_date,
                }
            )
            city_meta.append(
                {
                    "state_code": s_code,
                    "city_code": c_code,
                    "x0": cx0,
                    "y0": cy0,
                    "x1": cx1,
                    "y1": cy1,
                    "urban_share": urban_share,
                    "region_type": c_reg_type,
                }
            )

    bnd_gdf = gpd.GeoDataFrame(bnd_rows, crs="EPSG:4326")
    bnd_metric = bnd_gdf.to_crs(run_cfg.params.spatial.crs_metric)
    bnd_gdf["area_km2"] = (bnd_metric.geometry.area / SQ_M_PER_SQ_KM).clip(lower=1e-3)
    bnd_gdf, _ = validate_table("admin_boundaries", bnd_gdf, expected_crs="EPSG:4326")

    # D1 EV registrations (base + yearly 2020..2026)
    cats = ["2W", "3W", "4W", "BUS"]
    base_scale = {"2W": 18000, "3W": 6500, "4W": 3200, "BUS": 140}
    reg_rows: list[dict[str, Any]] = []
    yearly_rows: list[dict[str, Any]] = []
    for cm in city_meta:
        adopt_mult = 0.5 + 1.5 * float(cm["urban_share"]) + rng.uniform(-0.15, 0.25)
        for cat in cats:
            n_base = max(10, int(base_scale[cat] * adopt_mult))
            reg_rows.append(
                {
                    "state_code": cm["state_code"],
                    "region_code": cm["city_code"],
                    "category": cat,
                    "fuel_class": "BEV",
                    "year": 2026,
                    "registrations": n_base,
                    "provenance": "SYNTH",
                    "source": "evplan.synth.make_india",
                    "snapshot_date": snapshot_date,
                }
            )
        # Annual totals 2020..2026
        total_c = sum(r["registrations"] for r in reg_rows[-len(cats) :])
        for yr_idx, yr in enumerate(range(2020, 2027)):
            frac = 0.04 * (1.45**yr_idx)
            yearly_rows.append(
                {
                    "state_code": cm["state_code"],
                    "region_code": cm["city_code"],
                    "year": yr,
                    "registrations": int(total_c * min(1.0, frac)),
                    "provenance": "SYNTH",
                    "source": "evplan.synth.make_india",
                    "snapshot_date": snapshot_date,
                }
            )

    ev_reg = pd.DataFrame(reg_rows)
    ev_reg, _ = validate_table("ev_registrations", ev_reg)
    ev_yearly = pd.DataFrame(yearly_rows)

    # D2 forecasts low/base/high 2027..2030
    fcst_rows: list[dict[str, Any]] = []
    state_cat_2026 = ev_reg.groupby(["state_code", "category"])["registrations"].sum().reset_index()
    for _, row in state_cat_2026.iterrows():
        for scen, mult in [("low", 1.12), ("base", 1.24), ("high", 1.38)]:
            cum = int(row["registrations"])
            for yr in range(2027, 2031):
                cum = int(cum * mult)
                fcst_rows.append(
                    {
                        "state_code": row["state_code"],
                        "category": row["category"],
                        "year": yr,
                        "scenario": scen,
                        "registrations_cumulative": cum,
                        "provenance": "SYNTH",
                        "source": "evplan.synth.make_india",
                        "snapshot_date": snapshot_date,
                    }
                )
    ev_forecast = pd.DataFrame(fcst_rows)
    ev_forecast, _ = validate_table("ev_forecast", ev_forecast)

    # D3 charging stations with 3 synthetic operators & planted duplicates
    operators = ["VoltGrid", "ChargeBharat", "SunEV"]
    raw_stn_rows: list[dict[str, Any]] = []
    unit_rows: list[dict[str, Any]] = []
    stn_idx = 0
    for cm in city_meta:
        n_unique = 12
        for u in range(n_unique):
            lat = float(rng.uniform(cm["y0"] + 0.05, cm["y1"] - 0.05))
            lon = float(rng.uniform(cm["x0"] + 0.05, cm["x1"] - 0.05))
            op = operators[(stn_idx + u) % len(operators)]
            true_id = f"TRUE_{cm['city_code']}_{u:03d}"
            stn_id = f"SYN_STN_{stn_idx:05d}"
            kw = float(rng.choice([7.4, 30.0, 60.0]))
            cnt = int(rng.integers(1, 5))
            raw_stn_rows.append(
                {
                    "station_id": stn_id,
                    "station_name": f"{op} Hub {cm['city_code']} Sector {u}",
                    "canonical_true_id": true_id,
                    "state_code": cm["state_code"],
                    "region_code": cm["city_code"],
                    "lat": lat,
                    "lon": lon,
                    "operator": op,
                    "access": "public",
                    "status": "operational",
                    "uptime": 0.90,
                    "power_kw": kw,
                    "total_connectors": cnt,
                    "total_power_kw": kw * cnt,
                    "provenance": "SYNTH",
                    "source": "evplan.synth.make_india",
                    "snapshot_date": snapshot_date,
                }
            )
            unit_rows.append(
                {
                    "unit_id": f"SYN_UNIT_{stn_idx:05d}",
                    "station_id": stn_id,
                    "charger_type": "DC_30"
                    if kw == 30.0
                    else ("DC_60" if kw == 60.0 else "AC_7_4"),
                    "power_kw": kw,
                    "connector": "CCS2" if kw >= 30.0 else "Type2",
                    "count": cnt,
                    "provenance": "SYNTH",
                    "source": "evplan.synth.make_india",
                    "snapshot_date": snapshot_date,
                }
            )
            stn_idx += 1

            # Plant deliberate duplicate within 15-35 m with name variant on ~25% of stations
            if u % 4 == 0:
                d_lat = lat + float(rng.uniform(-0.00018, 0.00018))
                d_lon = lon + float(rng.uniform(-0.00018, 0.00018))
                dup_id = f"SYN_STN_{stn_idx:05d}"
                raw_stn_rows.append(
                    {
                        "station_id": dup_id,
                        "station_name": f"{op} Hub {cm['city_code']} Sec-{u}",
                        "canonical_true_id": true_id,
                        "state_code": cm["state_code"],
                        "region_code": cm["city_code"],
                        "lat": d_lat,
                        "lon": d_lon,
                        "operator": op,
                        "access": "public",
                        "status": "operational",
                        "uptime": 0.90,
                        "power_kw": kw,
                        "total_connectors": 1,
                        "total_power_kw": kw,
                        "provenance": "SYNTH",
                        "source": "evplan.synth.make_india",
                        "snapshot_date": snapshot_date,
                    }
                )
                stn_idx += 1

    raw_stations = pd.DataFrame(raw_stn_rows)
    dedup_stations, conflicts = dedupe_stations(
        raw_stations,
        distance_m=run_cfg.params.spatial.dedup_distance_m,
        name_score_min=run_cfg.params.spatial.dedup_name_score_min,
    )
    dedup_stations, _ = validate_table("charging_stations", dedup_stations)
    charger_units = pd.DataFrame(unit_rows)
    charger_units, _ = validate_table("charger_units", charger_units)

    # D8 POIs, D9 Grid Assets (with missing-data zones), D10 Parcels, D11 Traffic
    poi_rows: list[dict[str, Any]] = []
    grid_rows: list[dict[str, Any]] = []
    parcel_rows: list[dict[str, Any]] = []
    traffic_rows: list[dict[str, Any]] = []
    for idx_c, cm in enumerate(city_meta):
        for p in range(15):
            plat = float(rng.uniform(cm["y0"] + 0.03, cm["y1"] - 0.03))
            plon = float(rng.uniform(cm["x0"] + 0.03, cm["x1"] - 0.03))
            cat = str(rng.choice(["fuel", "mall", "parking", "market", "office"]))
            poi_rows.append(
                {
                    "poi_id": f"SYN_POI_{idx_c:02d}_{p:03d}",
                    "category": cat,
                    "lat": plat,
                    "lon": plon,
                    "dwell_minutes_prior": 45.0 if cat == "mall" else 20.0,
                    "provenance": "SYNTH",
                    "source": "evplan.synth.make_india",
                    "snapshot_date": snapshot_date,
                }
            )
            grid_known = bool((idx_c % 4) != 3)  # 25% of cities simulate missing grid zone
            parcel_rows.append(
                {
                    "site_id": f"SYN_SITE_{idx_c:02d}_{p:03d}",
                    "lat": plat,
                    "lon": plon,
                    "parcel_type": "fuel_pump"
                    if cat == "fuel"
                    else ("mall" if cat == "mall" else "parking"),
                    "area_m2": float(rng.uniform(120.0, 600.0)),
                    "bays_max": int(rng.integers(2, 10)),
                    "road_access": True,
                    "grid_known": grid_known,
                    "p_grid": float(rng.uniform(0.6, 0.98)) if grid_known else 0.5,
                    "spare_kw": float(rng.uniform(40.0, 300.0)) if grid_known else 0.0,
                    "provenance": "SYNTH",
                    "source": "evplan.synth.make_india",
                    "snapshot_date": snapshot_date,
                }
            )
        for g in range(5):
            grid_rows.append(
                {
                    "asset_id": f"SYN_SUB_{idx_c:02d}_{g:02d}",
                    "type": "substation",
                    "voltage_kv": float(rng.choice([11.0, 33.0, 132.0])),
                    "capacity_kva": float(rng.uniform(500.0, 5000.0)) if (idx_c % 4) != 3 else None,
                    "completeness_flag": bool((idx_c % 4) != 3),
                    "lat": float(rng.uniform(cm["y0"] + 0.05, cm["y1"] - 0.05)),
                    "lon": float(rng.uniform(cm["x0"] + 0.05, cm["x1"] - 0.05)),
                    "provenance": "SYNTH",
                    "source": "evplan.synth.make_india",
                    "snapshot_date": snapshot_date,
                }
            )
        traffic_rows.append(
            {
                "segment_id": f"SYN_SEG_{idx_c:02d}",
                "lat": 0.5 * (cm["y0"] + cm["y1"]),
                "lon": 0.5 * (cm["x0"] + cm["x1"]),
                "aadt": float(rng.uniform(8000.0, 45000.0)),
                "provenance": "SYNTH",
                "source": "evplan.synth.make_india",
                "snapshot_date": snapshot_date,
            }
        )

    pois_df, _ = validate_table("pois", pd.DataFrame(poi_rows))
    grid_df, _ = validate_table("grid_assets", pd.DataFrame(grid_rows))
    parcels_df, _ = validate_table("land_parcels", pd.DataFrame(parcel_rows))
    traffic_df, _ = validate_table("traffic_aadt", pd.DataFrame(traffic_rows))

    bundle = DatasetBundle(
        tier="SYNTH",
        snapshot_id=f"synth_india_{seed}",
        snapshot_date=snapshot_date,
        admin_boundaries=bnd_gdf,
        ev_registrations=ev_reg,
        ev_registrations_yearly=ev_yearly,
        charging_stations=dedup_stations,
        charger_units=charger_units,
        traffic_aadt=traffic_df,
        dedup_conflicts=conflicts,
        extra={
            "raw_stations_with_truth": raw_stations,
            "ev_forecast": ev_forecast,
            "pois": pois_df,
            "grid_assets": grid_df,
            "land_parcels": parcels_df,
        },
    )

    if output_dir is not None:
        _write_synth_fixtures(bundle, output_dir, seed)

    return bundle


def _write_synth_fixtures(bundle: DatasetBundle, output_dir: Path, seed: int) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    bundle.admin_boundaries.to_parquet(output_dir / "admin_boundaries.parquet", index=False)
    bundle.ev_registrations.to_parquet(output_dir / "ev_registrations.parquet", index=False)
    bundle.ev_registrations_yearly.to_parquet(
        output_dir / "ev_registrations_yearly.parquet", index=False
    )
    bundle.charging_stations.to_parquet(output_dir / "charging_stations.parquet", index=False)
    bundle.charger_units.to_parquet(output_dir / "charger_units.parquet", index=False)
    bundle.traffic_aadt.to_parquet(output_dir / "traffic_aadt.parquet", index=False)
    for name, df in bundle.extra.items():
        if isinstance(df, pd.DataFrame):
            df.to_parquet(output_dir / f"{name}.parquet", index=False)
    manifest = {
        "snapshot_id": bundle.snapshot_id,
        "tier": "SYNTH",
        "seed": seed,
        "generated_at": datetime.now(UTC).isoformat(),
    }
    (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
