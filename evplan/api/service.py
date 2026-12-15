"""Stateful application service powering All-India 36-state baseline analytics & plan execution."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

from evplan.alloc_state import (
    NationalPlanResult,
    PreparedNationalContext,
    plan,
    prepare_national_context,
    solve_from_prepared,
)
from evplan.config import load_config
from evplan.config.models import RunConfig
from evplan.criteria import (
    compute_h4_weights,
    critic_weights,
    entropy_weights,
    equal_weights,
    roc_weights,
)
from evplan.data import DatasetBundle, load_all
from evplan.demand import (
    aggregate_demand_by_group,
    public_energy_demand,
    station_effective_supply,
)
from evplan.evaluate import explain_site, fairness_report
from evplan.exceptions import DataValidationError
from evplan.forecast import (
    ForecastBundle,
    ForecastPathway,
    load_forecast_bundle,
    predict_charger_needs,
    state_forecast_series,
    state_growth_multipliers,
)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _simplify_coverage(geom: gpd.GeoSeries, tolerance: float) -> gpd.GeoSeries:
    """Simplify polygon boundaries across shared edges so adjacent districts/states never crack."""
    arr = geom.values
    if len(arr) > 1 and shapely.coverage_is_valid(arr):
        return gpd.GeoSeries(
            shapely.coverage_simplify(arr, tolerance), index=geom.index, crs=geom.crs
        )
    return geom.simplify(tolerance, preserve_topology=True)


class PlannerService:
    """Thread-safe in-memory coordinator over real 36-state data and optimized plans."""

    def __init__(self, *, root_dir: Path | None = None, tier: str = "REAL") -> None:
        self.root_dir = root_dir or _repo_root()
        self.cfg: RunConfig = load_config()
        self.tier = tier
        self._bundle: DatasetBundle | None = None
        self._forecast_bundle: ForecastBundle | None = None
        self._state_gaps_df: pd.DataFrame | None = None
        self._state_geojson: dict[str, Any] | None = None
        self._stations_df: pd.DataFrame | None = None
        self._db_units_df: pd.DataFrame | None = None
        self._db_admin_states_gdf: gpd.GeoDataFrame | None = None
        self._plans: dict[str, NationalPlanResult] = {}
        self._prepared: dict[tuple[str, str, int, int, str], PreparedNationalContext] = {}
        self._district_geojson_base: dict[str, dict[str, Any]] = {}
        self._lock = threading.RLock()
        self._plan_lock = threading.Lock()
        self._db_ok: bool | None = None

    def _use_db(self) -> bool:
        if self.tier != "REAL":
            return False
        if self._db_ok is not None:
            return self._db_ok
        try:
            from sqlalchemy import text

            from db.connection import get_engine

            with get_engine().connect() as conn:
                n = int(conn.execute(text("SELECT COUNT(*) FROM core.states;")).scalar_one())
            self._db_ok = n >= 36
        except Exception:
            self._db_ok = False
        return self._db_ok

    def health_summary(self) -> dict[str, Any]:
        if self._use_db():
            from api.v1_db import load_health_counts_from_db

            return load_health_counts_from_db()
        gaps = self.state_gaps()
        b = self.bundle
        return {
            "snapshot_id": b.snapshot_id,
            "snapshot_date": b.snapshot_date,
            "n_states": len(gaps),
            "n_existing_stations": len(b.charging_stations),
            "n_valid_charger_units": len(b.charger_units),
        }

    def data_quality_summary(self) -> dict[str, Any]:
        if self._use_db():
            from api.v1_db import load_v1_quality_payload_from_db

            return load_v1_quality_payload_from_db(tier=self.tier)
        b = self.bundle
        return {
            "tier": b.tier,
            "snapshot_id": b.snapshot_id,
            "snapshot_date": b.snapshot_date,
            "quality_report": b.quality_report,
            "quarantine_counts": {k: len(df) for k, df in b.quarantine.items()},
            "dedup_conflicts": len(b.dedup_conflicts),
        }

    def warm_up(self) -> None:
        """Pre-load real 36-state baseline, forecast artifacts, 15 districts/state curves, and default plan."""
        _ = self.state_gaps()
        _ = self.forecast_bundle
        _ = self.state_accessibility_geojson()
        self.create_or_get_plan(
            budget_inr_cr=250.0,
            scenario=self.cfg.scenarios.default_scenario,
            alpha=float(self.cfg.policy.alpha),
            state_max_share=float(self.cfg.policy.state_max_share),
            tier=self.tier,
            max_cities_per_state=15,
            target_year=2026,
            forecast_pathway="base",
        )

    @property
    def forecast_bundle(self) -> ForecastBundle:
        with self._lock:
            if self._forecast_bundle is None:
                if self._use_db():
                    from api.v1_db import load_forecast_bundle_from_db

                    self._forecast_bundle = load_forecast_bundle_from_db(
                        self.cfg, root_dir=self.root_dir
                    )
                else:
                    self._forecast_bundle = load_forecast_bundle(self.cfg, root_dir=self.root_dir)
            return self._forecast_bundle

    @property
    def bundle(self) -> DatasetBundle:
        with self._lock:
            if self._bundle is None:
                self._bundle = load_all(
                    self.cfg,
                    tier=self.tier,
                    root_dir=self.root_dir,
                    save_snapshot=(self.tier == "REAL"),
                    use_cache=True,
                )
            return self._bundle

    def state_gaps(self) -> pd.DataFrame:
        """Compute full 36-State present demand, existing supply, and unmet gap table."""
        if self._state_gaps_df is not None:
            return self._state_gaps_df

        if self._use_db():
            from api.v1_db import (
                load_ev_registrations_from_db,
                load_states_admin_from_db,
                load_stations_and_units_from_db,
            )

            ev_reg_df = load_ev_registrations_from_db()
            st_df, cu_df = load_stations_and_units_from_db()
            adm_df = load_states_admin_from_db()
            self._db_admin_states_gdf = adm_df
        else:
            b = self.bundle
            ev_reg_df = b.ev_registrations
            st_df = b.charging_stations
            cu_df = b.charger_units
            adm_df = b.admin_boundaries

        dem = public_energy_demand(ev_reg_df, self.cfg)
        dem_st = dem.groupby("state_code", as_index=False).agg(
            active_evs=("active_evs", "sum"),
            demand_kwh_day=("public_demand_kwh_day", "sum"),
        )
        dem_grp = aggregate_demand_by_group(dem, region_col="state_code")
        sup = station_effective_supply(st_df, cu_df, self.cfg)
        meta_cols = [
            c
            for c in [
                "station_id",
                "station_name",
                "operator",
                "govt_private",
                "district_raw",
                "city_village",
                "charger_summary",
                "total_connectors",
                "total_power_kw",
                "access",
                "status",
            ]
            if c in st_df.columns
        ]
        if len(meta_cols) > 1 and not sup.empty:
            missing_meta = ["station_id"] + [
                c for c in meta_cols if c != "station_id" and c not in sup.columns
            ]
            if len(missing_meta) > 1:
                sup = sup.merge(st_df[missing_meta], on="station_id", how="left")
        sup_st = (
            sup.groupby("state_code", as_index=False).agg(
                existing_stations=("station_id", "count"),
                existing_supply_kwh_day=("effective_supply_kwh_day", "sum"),
                supply_LEV=("supply_LEV", "sum"),
                supply_LMV=("supply_LMV", "sum"),
                supply_HD=("supply_HD", "sum"),
            )
            if not sup.empty
            else pd.DataFrame(
                columns=[
                    "state_code",
                    "existing_stations",
                    "existing_supply_kwh_day",
                    "supply_LEV",
                    "supply_LMV",
                    "supply_HD",
                ]
            )
        )
        self._stations_df = sup

        # Ensure EVERY ADM1 state (36 States/UTs in REAL) is represented
        adm = adm_df
        if (
            not adm.empty
            and "level" in adm.columns
            and bool(adm["level"].isin(["state", "ADM1"]).any())
        ):
            adm = adm[adm["level"].isin(["state", "ADM1"])]
        code_col = "code" if "code" in adm.columns else "state_code"
        name_col = "name" if "name" in adm.columns else "state_name"
        if not adm.empty and code_col in adm.columns:
            admin_codes = (
                adm[[code_col]].drop_duplicates(code_col).rename(columns={code_col: "state_code"})
            )
            admin_codes["state_name"] = (
                adm.drop_duplicates(code_col)[name_col].astype(str).values
                if name_col in adm.columns
                else admin_codes["state_code"]
            )
        else:
            admin_codes = pd.DataFrame(
                {
                    "state_code": dem_st["state_code"].astype(str).unique(),
                    "state_name": dem_st["state_code"].astype(str).unique(),
                }
            )
        merged = admin_codes.merge(dem_st, on="state_code", how="left").merge(
            sup_st, on="state_code", how="left"
        )
        for col in [
            "active_evs",
            "demand_kwh_day",
            "existing_stations",
            "existing_supply_kwh_day",
            "supply_LEV",
            "supply_LMV",
            "supply_HD",
        ]:
            if col in merged.columns:
                merged[col] = merged[col].fillna(0.0)
        if "state_name" not in merged.columns:
            merged["state_name"] = merged["state_code"]
        else:
            merged["state_name"] = merged["state_name"].fillna(merged["state_code"])

        merged["unmet_kwh_day"] = np.maximum(
            0.0, merged["demand_kwh_day"] - merged["existing_supply_kwh_day"]
        )
        merged["g_cap"] = np.where(
            merged["demand_kwh_day"] > 0.0,
            np.clip(merged["unmet_kwh_day"] / merged["demand_kwh_day"].clip(lower=1.0), 0.0, 1.0),
            0.0,
        )
        # Attach per-group demand pivot for drill-down inspection
        grp_piv = (
            dem_grp.pivot(index="state_code", columns="group", values="demand_kwh_day")
            .fillna(0.0)
            .reset_index()
        )
        for g in ("LEV", "LMV", "HD"):
            if g not in grp_piv.columns:
                grp_piv[g] = 0.0
        grp_piv = grp_piv[["state_code", "LEV", "LMV", "HD"]].rename(
            columns={"LEV": "demand_LEV", "LMV": "demand_LMV", "HD": "demand_HD"}
        )
        merged = merged.merge(grp_piv, on="state_code", how="left").fillna(0.0)
        merged["provenance"] = "OBS/MODEL"
        self._state_gaps_df = merged.sort_values("demand_kwh_day", ascending=False).reset_index(
            drop=True
        )
        return self._state_gaps_df

    def city_gaps_for_state(self, state_code: str) -> list[dict[str, Any]]:
        """Return RTO / district-level present EV demand breakdown within `state_code`."""
        if self._use_db():
            from api.v1_db import load_ev_registrations_from_db

            ev_all = load_ev_registrations_from_db()
        else:
            ev_all = self.bundle.ev_registrations
        sub = ev_all[ev_all["state_code"].astype(str) == state_code]
        if sub.empty:
            raise DataValidationError(
                f"No EV registrations found for state '{state_code}'",
                details={"state_code": state_code},
            )
        r_col = next(
            (
                c
                for c in ("region_code", "district_name", "district", "rto_code")
                if c in sub.columns
            ),
            "state_code",
        )
        dem = public_energy_demand(sub, self.cfg, region_col=r_col)
        grp_col = next(
            (c for c in ("district_name", "district", "rto_name", r_col) if c in sub.columns),
            r_col,
        )
        rto_meta = (
            sub[[r_col, grp_col]].drop_duplicates(r_col)
            if grp_col != r_col
            else sub[[r_col]].drop_duplicates(r_col)
        )
        agg = dem.groupby(r_col, as_index=False).agg(
            active_evs=("active_evs", "sum"),
            demand_kwh_day=("public_demand_kwh_day", "sum"),
        )
        if grp_col != r_col:
            agg = agg.merge(rto_meta, on=r_col, how="left")
        agg = (
            agg.groupby(grp_col, as_index=False)
            .agg(active_evs=("active_evs", "sum"), demand_kwh_day=("demand_kwh_day", "sum"))
            .rename(columns={grp_col: "city_or_district"})
            .sort_values("demand_kwh_day", ascending=False)
        )
        agg["state_code"] = state_code
        agg["provenance"] = "OBS/MODEL"
        return cast(list[dict[str, Any]], agg.to_dict(orient="records"))

    def state_accessibility_geojson(self) -> dict[str, Any]:
        """Return crisp All-India 36-state GeoJSON enriched with present demand/supply gaps."""
        with self._lock:
            if self._state_geojson is not None:
                return self._state_geojson
            gaps = self.state_gaps()
            if self._use_db():
                from api.v1_db import load_states_admin_from_db

                gdf = (
                    self._db_admin_states_gdf.copy()
                    if self._db_admin_states_gdf is not None
                    else load_states_admin_from_db()
                )
            else:
                gdf = self.bundle.admin_boundaries.copy()
                if (
                    not gdf.empty
                    and "level" in gdf.columns
                    and bool(gdf["level"].isin(["state", "ADM1"]).any())
                ):
                    gdf = gdf[gdf["level"].isin(["state", "ADM1"])].copy()
                if not gdf.empty:
                    if "code" in gdf.columns and "state_code" not in gdf.columns:
                        gdf["state_code"] = gdf["code"].astype(str)
                    gdf["geometry"] = _simplify_coverage(gdf["geometry"], 0.0025)
                    if self.tier == "REAL":
                        cache_gj = (
                            self.root_dir
                            / self.cfg.data_sources.snapshots_dir
                            / "india_states_map.geojson"
                        )
                        cache_gj.parent.mkdir(parents=True, exist_ok=True)
                        gdf[["state_code", "geometry"]].to_file(cache_gj, driver="GeoJSON")
            if not gdf.empty:
                if "code" in gdf.columns and "state_code" not in gdf.columns:
                    gdf["state_code"] = gdf["code"].astype(str)
                merged = gdf.merge(gaps, on="state_code", how="left", suffixes=("", "_gap"))
                num_cols = merged.select_dtypes(include=[np.number]).columns
                merged[num_cols] = merged[num_cols].fillna(0.0)
                self._state_geojson = json.loads(merged.to_json())
            else:
                self._state_geojson = {"type": "FeatureCollection", "features": []}
            return self._state_geojson

    def districts_geojson(
        self,
        state_code: str,
        *,
        plan_id: str | None = None,
    ) -> dict[str, Any]:
        """Return crisp district polygons inside `state_code` enriched with district plan metrics."""
        with self._lock:
            if state_code not in self._district_geojson_base:
                if self._use_db():
                    from api.v1_db import load_districts_geojson_from_db

                    self._district_geojson_base[state_code] = load_districts_geojson_from_db(
                        state_code
                    )
                else:
                    adm = self.bundle.admin_boundaries
                    sub = adm[
                        (adm.get("level", "") == "district")
                        & (adm.get("parent_code", "").astype(str) == state_code)
                    ].copy()
                    if not sub.empty:
                        sub["district_name"] = sub["name"].astype(str)
                        sub["district_code"] = sub["code"].astype(str)
                        sub["geometry"] = _simplify_coverage(sub["geometry"], 0.0008)
                        self._district_geojson_base[state_code] = json.loads(sub.to_json())
                    else:
                        self._district_geojson_base[state_code] = {
                            "type": "FeatureCollection",
                            "features": [],
                        }
        base_gj = self._district_geojson_base[state_code]
        if not plan_id or plan_id not in self._plans:
            return base_gj
        p_res = self._plans[plan_id]
        st_cities = p_res.city_summary[p_res.city_summary["state_code"] == state_code]

        def _nk(val: Any) -> str:
            return re.sub(r"[^a-z0-9]+", "", str(val or "").lower())

        metrics_exact = {
            str(r["district_name"]).strip().lower(): r
            for r in st_cities.to_dict(orient="records")
            if "district_name" in r
        }
        metrics_norm = {
            _nk(r["district_name"]): r
            for r in st_cities.to_dict(orient="records")
            if "district_name" in r
        }
        enriched_feats = []
        for feat in base_gj.get("features", []):
            props = dict(feat.get("properties") or {})
            raw_dn = str(props.get("district_name") or props.get("name") or "").strip()
            m = metrics_exact.get(raw_dn.lower()) or metrics_norm.get(_nk(raw_dn))
            props["spend_inr"] = float(m["spend_inr"]) if m else 0.0
            props["open_sites"] = int(m["open_sites"]) if m else 0
            props["new_units"] = int(m["new_units"]) if m else 0
            props["added_kwh_day"] = float(m["O1_delta_sigma"]) if m else 0.0
            props["existing_stations"] = int(m.get("existing_stations", 0)) if m else 0
            props["city_id"] = str(m["city_id"]) if m else ""
            enriched_feats.append({**feat, "properties": props})
        return {"type": "FeatureCollection", "features": enriched_feats}

    def chargers(
        self,
        *,
        state_code: str | None = None,
        bbox: str | None = None,
        limit: int = 2000,
    ) -> list[dict[str, Any]]:
        """Return existing physical charging stations across India with full CPO/connector detail."""
        if self._stations_df is None:
            _ = self.state_gaps()
        df = self._stations_df if self._stations_df is not None else self.bundle.charging_stations
        if not self._use_db():
            meta_cols = [
                c
                for c in [
                    "station_id",
                    "station_name",
                    "operator",
                    "govt_private",
                    "district_raw",
                    "city_village",
                    "charger_summary",
                    "total_connectors",
                    "total_power_kw",
                    "access",
                    "status",
                ]
                if c in self.bundle.charging_stations.columns
            ]
            if meta_cols and "station_id" in meta_cols:
                missing_cols = ["station_id"] + [
                    c for c in meta_cols if c != "station_id" and c not in df.columns
                ]
                if len(missing_cols) > 1:
                    df = df.merge(
                        self.bundle.charging_stations[missing_cols], on="station_id", how="left"
                    )
        if state_code:
            df = df[df["state_code"].astype(str) == state_code]
        if bbox:
            parts = [p.strip() for p in bbox.split(",")]
            if len(parts) == 4:
                min_lon, min_lat, max_lon, max_lat = (float(x) for x in parts)
                df = df[df["lon"].between(min_lon, max_lon) & df["lat"].between(min_lat, max_lat)]
        keep_cols = [
            c
            for c in [
                "station_id",
                "state_code",
                "station_name",
                "operator",
                "govt_private",
                "district_raw",
                "city_village",
                "charger_summary",
                "total_connectors",
                "total_power_kw",
                "access",
                "lat",
                "lon",
                "effective_supply_kwh_day",
                "supply_LEV",
                "supply_LMV",
                "supply_HD",
                "provenance",
            ]
            if c in df.columns
        ]
        out = df[keep_cols].head(limit).copy()
        for fcol, nd in (
            ("lat", 5),
            ("lon", 5),
            ("effective_supply_kwh_day", 1),
            ("total_power_kw", 1),
        ):
            if fcol in out.columns:
                out[fcol] = pd.to_numeric(out[fcol], errors="coerce").fillna(0.0).round(nd)
        return cast(list[dict[str, Any]], out.to_dict(orient="records"))

    def highways_geojson(self) -> dict[str, Any]:
        """Return simplified National Highways backbone from `EV-Roads/india_nh.gpkg`."""
        cache_path = self.root_dir / self.cfg.data_sources.snapshots_dir / "india_nh_map.geojson"
        if cache_path.exists():
            return cast(dict[str, Any], json.loads(cache_path.read_text(encoding="utf-8")))
        nh_path = self.root_dir / "EV-Roads" / "india_nh.gpkg"
        if not nh_path.exists():
            return {"type": "FeatureCollection", "features": []}
        gdf = pyogrio.read_dataframe(nh_path, where="highway IN ('motorway', 'trunk')")
        if gdf.empty:
            return {"type": "FeatureCollection", "features": []}
        gdf["name"] = gdf["name"].fillna("National Highway").astype(str)
        # Keep substantial segments & dissolve by road name + simplify smoothly
        gdf["geometry"] = gdf["geometry"].simplify(0.015, preserve_topology=True)
        gdf = gdf[gdf.to_crs(epsg=3857).geometry.length >= 2500.0].copy()
        dissolved = gdf[["name", "highway", "geometry"]].dissolve(by="name", as_index=False)
        dissolved["geometry"] = dissolved["geometry"].simplify(0.015, preserve_topology=True)
        gj = json.loads(dissolved[["name", "highway", "geometry"]].to_json())
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(gj), encoding="utf-8")
        return cast(dict[str, Any], gj)

    def traffic_plazas(self) -> list[dict[str, Any]]:
        """Return observed IHMCL FASTag national highway toll plazas (AADT / daily PCU)."""
        if self._use_db():
            from api.v1_db import load_traffic_plazas_from_db

            return load_traffic_plazas_from_db()
        df = self.bundle.traffic_aadt
        if df.empty:
            return []
        keep = [
            c
            for c in [
                "segment_id",
                "plaza_name",
                "lat",
                "lon",
                "aadt",
                "car_jeep_cnt",
                "bus_truck_cnt",
                "provenance",
            ]
            if c in df.columns
        ]
        out = df[keep].copy()
        if "aadt" in out.columns:
            out["aadt"] = pd.to_numeric(out["aadt"], errors="coerce").fillna(0.0).round(0)
        return cast(list[dict[str, Any]], out.to_dict(orient="records"))

    def create_or_get_plan(
        self,
        *,
        budget_inr_cr: float,
        scenario: str,
        alpha: float,
        state_max_share: float,
        tier: str,
        max_cities_per_state: int,
        target_year: int = 2026,
        forecast_pathway: ForecastPathway = "base",
    ) -> tuple[str, NationalPlanResult]:
        """Compute (or fetch cached) 36-state hierarchical optimization plan via prepared ctx."""
        yr = max(2026, int(target_year))
        key_payload = json.dumps(
            {
                "b": round(float(budget_inr_cr), 4),
                "sc": scenario,
                "a": round(float(alpha), 4),
                "cap": round(float(state_max_share), 4),
                "tier": tier,
                "mc": int(max_cities_per_state),
                "yr": yr,
                "fp": str(forecast_pathway) if yr > 2026 else "base",
            },
            sort_keys=True,
        )
        plan_id = hashlib.sha256(key_payload.encode("utf-8")).hexdigest()[:12]
        with self._plan_lock:
            if plan_id not in self._plans:
                pol = self.cfg.policy.model_copy(
                    update={"alpha": float(alpha), "state_max_share": float(state_max_share)}
                )
                fp_key = str(forecast_pathway) if yr > 2026 else "base"
                ctx_key = (scenario, tier, int(max_cities_per_state), yr, fp_key)
                if float(budget_inr_cr) <= 2000.0:
                    fc_tag = f"_y{yr}_{fp_key}" if yr > 2026 else ""
                    exact_pkl = (
                        self.root_dir
                        / self.cfg.data_sources.snapshots_dir
                        / f"prepared_{tier}_{scenario}{fc_tag}_mc{int(max_cities_per_state)}_ref2000.pkl"
                    )
                    if ctx_key in self._prepared or exact_pkl.exists() or yr <= 2026:
                        if ctx_key not in self._prepared:
                            self._prepared[ctx_key] = prepare_national_context(
                                scenario=scenario,
                                tier=tier,  # type: ignore[arg-type]
                                cfg=self.cfg,
                                root_dir=self.root_dir,
                                use_cache=True,
                                max_cities_per_state=max_cities_per_state,
                                reference_budget_cr=2000.0,
                                target_year=yr,
                                forecast_pathway=forecast_pathway,
                            )
                        res = solve_from_prepared(
                            self._prepared[ctx_key],
                            budget_inr_cr=float(budget_inr_cr),
                            policy=pol,
                            alpha_override=float(alpha),
                        )
                    else:
                        # Fast state-demand scaling over cached 2026 baseline curves (<4s across all years)
                        base_key = (scenario, tier, int(max_cities_per_state), 2026, "base")
                        if base_key not in self._prepared:
                            self._prepared[base_key] = prepare_national_context(
                                scenario=scenario,
                                tier=tier,  # type: ignore[arg-type]
                                cfg=self.cfg,
                                root_dir=self.root_dir,
                                use_cache=True,
                                max_cities_per_state=max_cities_per_state,
                                reference_budget_cr=2000.0,
                                target_year=2026,
                                forecast_pathway="base",
                            )
                        base_ctx = self._prepared[base_key]
                        gaps_now = self.state_gaps()
                        pres_map = dict(
                            zip(
                                gaps_now["state_code"].astype(str),
                                gaps_now["active_evs"].astype(float),
                                strict=False,
                            )
                        )
                        mults = state_growth_multipliers(
                            self.forecast_bundle,
                            self._db_admin_states_gdf
                            if self._db_admin_states_gdf is not None
                            else (
                                __import__(
                                    "api.v1_db", fromlist=["load_states_admin_from_db"]
                                ).load_states_admin_from_db()
                                if self._use_db()
                                else self.bundle.admin_boundaries
                            ),
                            target_year=yr,
                            pathway=forecast_pathway,
                            present_evs_by_state=pres_map,
                        )
                        d_scaled = {
                            sc: val * float(mults.get(sc, 1.0))
                            for sc, val in base_ctx.d_states.items()
                        }
                        res = solve_from_prepared(
                            base_ctx,
                            budget_inr_cr=float(budget_inr_cr),
                            policy=pol,
                            alpha_override=float(alpha),
                            d_states_override=d_scaled,
                            target_year_override=yr,
                            forecast_pathway_override=fp_key,
                        )
                else:
                    res = plan(
                        budget_inr_cr=float(budget_inr_cr),
                        scenario=scenario,
                        policy=pol,
                        tier=tier,  # type: ignore[arg-type]
                        cfg=self.cfg,
                        root_dir=self.root_dir,
                        alpha_override=float(alpha),
                        use_cache=True,
                        max_cities_per_state=max_cities_per_state,
                        target_year=yr,
                        forecast_pathway=forecast_pathway,
                    )
                self._plans[plan_id] = res
        return plan_id, self._plans[plan_id]

    def get_plan(self, plan_id: str) -> NationalPlanResult:
        if plan_id not in self._plans:
            raise KeyError(f"Plan '{plan_id}' not found in session store")
        return self._plans[plan_id]

    def sites_for_city(self, plan_id: str, city_id: str) -> list[dict[str, Any]]:
        """Return prioritized recommended sites followed by unchosen candidate sites in `city_id`."""
        res = self.get_plan(plan_id)
        if city_id not in res.city_results:
            raise KeyError(f"City '{city_id}' not found in plan '{plan_id}'")
        c_res = res.city_results[city_id]
        inst = res.city_instances[city_id]
        type_names = inst.types["charger_type"].tolist()
        inr_per_lakh = 100.0 * 1000.0
        rows: list[dict[str, Any]] = []
        for i_idx in range(len(inst.candidates)):
            cand = inst.candidates.iloc[i_idx]
            is_open = c_res.o.get(i_idx, 0) > 0
            mix = {
                cname: int(c_res.n.get((i_idx, k), 0))
                for k, cname in enumerate(type_names)
                if int(c_res.n.get((i_idx, k), 0)) > 0
            }
            trace_sig = sum(inc.delta_sigma for inc in c_res.trace if inc.site_idx == i_idx)
            site_id = str(cand["site_id"])
            sp_inr = (
                float(c_res.ledger.loc[c_res.ledger["entity_id"] == site_id, "amount_inr"].sum())
                if not c_res.ledger.empty and is_open
                else 0.0
            )
            eff_lakh = (trace_sig / max(1.0, sp_inr)) * inr_per_lakh if sp_inr > 0.0 else 0.0
            rows.append(
                {
                    "site_idx": int(i_idx),
                    "site_id": site_id,
                    "site_name": str(cand.get("site_name", site_id.split("::")[-1])),
                    "city_id": city_id,
                    "is_open": bool(is_open),
                    "lat": float(cand["lat"]),
                    "lon": float(cand["lon"]),
                    "parcel_type": str(cand.get("parcel_type", "default")),
                    "grid_tier": int(c_res.grid_tier.get(i_idx, 0)) if is_open else 0,
                    "grid_dist_m": float(cand.get("grid_dist_m", 0.0)),
                    "spare_kw": float(cand.get("spare_kw", 0.0)),
                    "pop_density_km2": float(cand.get("pop_density_km2", 0.0)),
                    "ntl_radiance": float(cand.get("ntl_radiance", 0.0)),
                    "nearest_toll_daily_pcu": float(cand.get("nearest_toll_daily_pcu", 0.0)),
                    "charger_mix": mix,
                    "total_units": sum(mix.values()),
                    "spend_inr": sp_inr,
                    "marginal_sigma_kwh": float(trace_sig),
                    "efficiency_kwh_per_lakh": float(eff_lakh),
                }
            )
        rows.sort(key=lambda r: (not r["is_open"], -r["marginal_sigma_kwh"], r["grid_dist_m"]))
        for rank_i, row in enumerate(rows, start=1):
            row["priority_rank"] = rank_i
        return rows

    def explain_site_by_id(self, plan_id: str, site_id: str) -> dict[str, Any]:
        res = self.get_plan(plan_id)
        for cid, inst in res.city_instances.items():
            matches = inst.candidates.index[
                inst.candidates["site_id"].astype(str) == site_id
            ].tolist()
            if matches:
                i_idx = int(matches[0])
                cand = inst.candidates.iloc[i_idx]
                exp = explain_site(inst, res.city_results[cid], i_idx)
                # Compute normalized 7-factor MCDA profile for clear visual explanation
                all_c = inst.candidates
                g_dists = all_c.get("grid_dist_m", pd.Series([500.0] * len(all_c))).to_numpy(
                    dtype=float
                )
                pop_v = all_c.get("pop_density_km2", pd.Series([500.0] * len(all_c))).to_numpy(
                    dtype=float
                )
                ntl_v = all_c.get("ntl_radiance", pd.Series([5.0] * len(all_c))).to_numpy(
                    dtype=float
                )
                trf_v = all_c.get("nearest_toll_daily_pcu", pd.Series([0.0] * len(all_c))).to_numpy(
                    dtype=float
                )
                factors = {
                    "coverage_gain": min(1.0, float(exp.marginal_sigma_kwh) / 500.0)
                    if exp.marginal_sigma_kwh > 0
                    else 0.35,
                    "demand": float(cand.get("pop_density_km2", 500.0))
                    / max(1.0, float(np.max(pop_v))),
                    "traffic": float(cand.get("nearest_toll_daily_pcu", 0.0))
                    / max(1.0, float(np.max(trf_v))),
                    "public_places": 0.9
                    if str(cand.get("parcel_type", "")) in {"fuel_pump", "parking", "mall"}
                    else 0.45,
                    "readiness": min(1.0, float(cand.get("spare_kw", 60.0)) / 120.0),
                    "grid_proximity": 1.0
                    - min(
                        1.0,
                        float(cand.get("grid_dist_m", 500.0)) / max(500.0, float(np.max(g_dists))),
                    ),
                    "economic_activity": float(cand.get("ntl_radiance", 5.0))
                    / max(1.0, float(np.max(ntl_v))),
                }
                alt_names = {
                    str(inst.candidates.iloc[a.site_idx]["site_id"]): str(
                        inst.candidates.iloc[a.site_idx].get("site_name", a.site_id)
                    )
                    for a in exp.alternatives
                }
                inr_lakh = 100.0 * 1000.0
                ptype_lbl = str(cand.get("parcel_type", "default")).replace("_", " ")
                reasons = [
                    (
                        f"Selected with {', '.join(f'{v}x {k}' for k, v in exp.charger_mix.items())} "
                        f"(Grid Tier {exp.grid_tier}, CapEx ₹{exp.site_cost_inr / inr_lakh:.2f} L)"
                        if exp.is_open
                        else f"Candidate {ptype_lbl} parcel currently outside budget cutoff (estimated cost ₹{exp.site_cost_inr / inr_lakh:.2f} L)"
                    ),
                    f"Grid hookup {int(round(float(cand.get('grid_dist_m', 0.0))))}m from nearest observed substation/transformer (~{int(round(float(cand.get('spare_kw', 0.0))))} kW spare feeder est.)",
                    f"Population & economic pull: {int(round(float(cand.get('pop_density_km2', 0.0)))):,} /km² (WorldPop 1km) and {float(cand.get('ntl_radiance', 0.0)):.1f} nW/cm²/sr (VIIRS)",
                ]
                toll_pcu = float(cand.get("nearest_toll_daily_pcu", 0.0))
                if toll_pcu > 0.0:
                    reasons.append(
                        f"Highway demand capture: {int(round(toll_pcu)):,} PCU/day IHMCL FASTag plaza ({float(cand.get('nearest_toll_km', 0.0)):.1f} km away)"
                    )
                if exp.is_open:
                    reasons.append(
                        f"Marginal impact: +{int(round(exp.marginal_sigma_kwh)):,} kWh/day served demand ({exp.marginal_gain_per_lakh_inr:.1f} kWh/₹1L; LP dual {exp.lp_dual_per_kwh:.3f})"
                    )
                return {
                    "site_id": exp.site_id,
                    "site_name": str(cand.get("site_name", exp.site_id.split("::")[-1])),
                    "city_id": cid,
                    "parcel_type": str(cand.get("parcel_type", "default")),
                    "lat": float(cand["lat"]),
                    "lon": float(cand["lon"]),
                    "is_open": exp.is_open,
                    "charger_mix": exp.charger_mix,
                    "grid_tier": exp.grid_tier,
                    "bays_max": int(cand.get("bays_max", 8)),
                    "grid_dist_m": float(cand.get("grid_dist_m", 0.0)),
                    "spare_kw": float(cand.get("spare_kw", 0.0)),
                    "pop_density_km2": float(cand.get("pop_density_km2", 0.0)),
                    "ntl_radiance": float(cand.get("ntl_radiance", 0.0)),
                    "nearest_toll_km": float(cand.get("nearest_toll_km", 0.0)),
                    "nearest_toll_daily_pcu": toll_pcu,
                    "site_cost_inr": exp.site_cost_inr,
                    "cost_breakdown_inr": exp.cost_breakdown_inr,
                    "marginal_sigma_kwh": exp.marginal_sigma_kwh,
                    "marginal_gain_per_lakh_inr": exp.marginal_gain_per_lakh_inr,
                    "lp_dual_per_kwh": exp.lp_dual_per_kwh,
                    "binding_constraints": exp.binding_constraints,
                    "factor_scores": factors,
                    "recommendation_reasons": reasons,
                    "alternatives": [
                        {
                            "site_id": a.site_id,
                            "site_name": alt_names.get(a.site_id, a.site_id.split("::")[-1]),
                            "estimated_sigma_gain": a.estimated_sigma_gain,
                            "estimated_open_cost_inr": a.estimated_open_cost_inr,
                            "gain_per_lakh_inr": a.gain_per_lakh_inr,
                        }
                        for a in exp.alternatives
                    ],
                }
        raise KeyError(f"Site '{site_id}' not found in plan '{plan_id}'")

    def compare_scenarios(
        self,
        *,
        budget_inr_cr: float,
        scenarios: Sequence[str],
        alphas: Sequence[float],
        tier: str,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for sc in scenarios:
            for al in alphas:
                pid, p_res = self.create_or_get_plan(
                    budget_inr_cr=budget_inr_cr,
                    scenario=sc,
                    alpha=al,
                    state_max_share=self.cfg.policy.state_max_share,
                    tier=tier,
                    max_cities_per_state=2,
                )
                st_df = p_res.state_summary
                ratios = (
                    (st_df["sigma_0_kwh_day"] + st_df["added_served_kwh_day"])
                    / st_df["demand_kwh_day"].clip(lower=1.0)
                ).to_numpy(dtype=float)
                f_rep = fairness_report(
                    ratios,
                    weights=st_df["demand_kwh_day"].to_numpy(dtype=float),
                    epsilon=self.cfg.policy.atkinson_epsilon,
                )
                rows.append(
                    {
                        "plan_id": pid,
                        "scenario": sc,
                        "alpha": float(al),
                        "total_spend_inr": p_res.total_spend_inr,
                        "funded_states": int((st_df["actual_spend_inr"] > 0).sum()),
                        "total_added_kwh_day": float(st_df["added_served_kwh_day"].sum()),
                        "gini_service_ratio": f_rep["gini"],
                        "atkinson_service_ratio": f_rep["atkinson"],
                        "bottom_decile_ratio": f_rep["bottom_decile_acc"],
                    }
                )
        return rows

    def weights_overview(self, setting: str = "urban") -> dict[str, Any]:
        """Compute H4 vs Equal/ROC/Entropy/CRITIC weights from real state/gap indicators."""
        gaps = self.state_gaps()
        criteria = list(self.cfg.weights.criteria_order)
        # Map 36-state real covariates cleanly onto the 7 criteria columns for audit
        feat_df = pd.DataFrame(
            {
                "coverage_gain": gaps["g_cap"].to_numpy(dtype=float),
                "demand": gaps["demand_kwh_day"].to_numpy(dtype=float),
                "traffic": gaps["unmet_kwh_day"].to_numpy(dtype=float),
                "public_places": gaps["existing_stations"].to_numpy(dtype=float) + 1.0,
                "readiness": (gaps["existing_supply_kwh_day"] + 1.0)
                / gaps["demand_kwh_day"].clip(lower=1.0),
                "grid_proximity": np.clip(1.0 - gaps["g_cap"].to_numpy(dtype=float), 0.1, 1.0),
                "economic_activity": gaps["active_evs"].to_numpy(dtype=float),
            }
        )[criteria]
        tables = {s: feat_df for s in self.cfg.weights.ranks_by_setting}
        h4 = compute_h4_weights(tables, setting, self.cfg)
        ranks = self.cfg.weights.ranks_by_setting.get(
            setting, next(iter(self.cfg.weights.ranks_by_setting.values()))
        )
        return {
            "setting": setting,
            "criteria": criteria,
            "h4_final": h4.w_final,
            "h4_prior_roc": h4.w_prior,
            "h4_obj_critic": h4.w_obj,
            "lower_bounds": h4.lower_bounds,
            "upper_bounds": h4.upper_bounds,
            "equal": equal_weights(criteria),
            "roc": roc_weights(ranks, criteria),
            "entropy": entropy_weights(feat_df, criteria),
            "critic": critic_weights(feat_df, criteria),
        }

    def experiment_details(self, nb_id: str) -> dict[str, Any]:
        """Return manifest, available result tables, and PNG figure names for `nb_id`."""
        nb_dir = self.root_dir / self.cfg.data_sources.experiments_results_dir / nb_id
        if not nb_dir.exists():
            raise KeyError(f"Experiment directory '{nb_id}' not found")
        manifest_path = nb_dir / "manifest.json"
        manifest = (
            json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
        )
        figs = (
            sorted([p.name for p in (nb_dir / "figs").glob("*.png")])
            if (nb_dir / "figs").exists()
            else []
        )
        artifacts = sorted(
            [p.name for p in nb_dir.iterdir() if p.is_file() and p.name != "manifest.json"]
        )
        return {"nb_id": nb_id, "manifest": manifest, "figures": figs, "artifacts": artifacts}

    def forecast_overview(self) -> dict[str, Any]:
        """Return national summary, 36-state metrics table, leaderboard & best Optuna params."""
        fb = self.forecast_bundle
        states_list = sorted(
            [str(s) for s in fb.forecasts_state["state"].unique() if str(s) != "All India"]
        )
        return {
            "states": ["All India"] + states_list,
            "national_summary": fb.national_summary,
            "state_metrics": fb.state_metrics.fillna(0.0).to_dict(orient="records"),
            "leaderboard": fb.leaderboard.fillna("").to_dict(orient="records"),
            "geo_coverage": fb.geo_coverage.fillna("").to_dict(orient="records"),
            "best_params": fb.best_params,
        }

    def forecast_state(
        self,
        *,
        state: str = "All India",
        target_year: int = 2030,
        pathway: ForecastPathway = "base",
    ) -> dict[str, Any]:
        """Return full monthly history+forecast series, annual table & district shares for `state`."""
        return state_forecast_series(
            self.forecast_bundle,
            state_name=state,
            target_year=target_year,
            pathway=pathway,
        )

    def forecast_charger_needs(
        self,
        *,
        target_year: int = 2030,
        pathway: ForecastPathway = "base",
    ) -> dict[str, Any]:
        """Return predicted EV stock, energy deficit & AC/DC chargers required across 36 states."""
        if self._use_db():
            from dataclasses import dataclass

            from api.v1_db import (
                load_ev_registrations_from_db,
                load_states_admin_from_db,
                load_stations_and_units_from_db,
            )

            @dataclass
            class _DbNeedsBundle:
                ev_registrations: pd.DataFrame
                charging_stations: pd.DataFrame
                charger_units: pd.DataFrame
                admin_boundaries: gpd.GeoDataFrame

            ev_reg = load_ev_registrations_from_db()
            st_df, cu_df = load_stations_and_units_from_db()
            adm_df = (
                self._db_admin_states_gdf
                if self._db_admin_states_gdf is not None
                else load_states_admin_from_db()
            )
            bnd: Any = _DbNeedsBundle(ev_reg, st_df, cu_df, adm_df)
        else:
            bnd = self.bundle

        df = predict_charger_needs(
            bnd,
            self.forecast_bundle,
            self.cfg,
            target_year=target_year,
            pathway=pathway,
        )
        return {
            "target_year": int(target_year),
            "pathway": pathway,
            "totals": {
                "present_active_evs": int(df["present_active_evs"].sum()),
                "projected_active_evs": int(df["projected_active_evs"].sum()),
                "present_demand_kwh_day": round(float(df["present_demand_kwh_day"].sum()), 1),
                "projected_demand_kwh_day": round(float(df["projected_demand_kwh_day"].sum()), 1),
                "existing_supply_kwh_day": round(float(df["existing_supply_kwh_day"].sum()), 1),
                "projected_deficit_kwh_day": round(float(df["projected_deficit_kwh_day"].sum()), 1),
                "needed_ac_units": int(df["needed_ac_units"].sum()),
                "needed_dc_fast_units": int(df["needed_dc_fast_units"].sum()),
                "needed_total_chargers": int(df["needed_total_chargers"].sum()),
                "needed_power_mw": round(float(df["needed_power_mw"].sum()), 2),
            },
            "states": df.to_dict(orient="records"),
        }
