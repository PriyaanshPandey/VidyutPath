"""Read-only analytical adapter composing existing `evplan` outputs for the UX Control Room."""

from __future__ import annotations

import json
import math
import os
import re
import threading
from datetime import UTC, datetime
from typing import Any, Literal, cast

import numpy as np
import pandas as pd
from shapely.geometry import Point

from evplan.api.service import PlannerService
from evplan.demand import linear_unit_capacity
from evplan.evaluate import fairness_report
from evplan.sites.real_candidates import build_or_load_real_candidates
from evplan.forecast import (
    ForecastPathway,
    map_forecast_states_to_adm1,
    predict_charger_needs,
    state_forecast_series,
    state_growth_multipliers,
)
from ux_service.config import state_iso_code

CRORE_TO_INR = 100.0 * 100.0 * 1000.0

SCENARIO_TO_PATHWAY: dict[str, ForecastPathway] = {
    "low": "conservative",
    "conservative": "conservative",
    "base": "base",
    "high": "optimistic",
    "optimistic": "optimistic",
}


def _norm_key(val: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(val or "").lower())


def _classify_charger_type(raw_summary: str, power_kw: float) -> str:
    """Classify charger type into the 5 UX Control Room buckets cleanly."""
    s = str(raw_summary or "").lower()
    if "swap" in s or "battery" in s:
        return "other"
    if "dc" in s or "ccs" in s or "chademo" in s or "gb/t" in s or power_kw >= 44.0:
        return "dc_ultra" if power_kw >= 120.0 else "dc_fast"
    if "ac" in s or "type" in s or "bharat ac" in s or power_kw > 0.0:
        return "ac_fast" if power_kw > 11.0 else "ac_slow"
    return "other"


class UXAnalyticsAdapter:
    """Thread-safe read-only adapter over `PlannerService` producing fast Control Room payloads."""

    def __init__(self, planner: PlannerService) -> None:
        self.svc = planner
        self._lock = threading.RLock()
        self._charger_catalog_df: pd.DataFrame | None = None
        self._candidates_df: pd.DataFrame | None = None
        self._state_metrics_cache: dict[tuple[int, str], pd.DataFrame] = {}
        self._district_metrics_cache: dict[tuple[str, int, str], pd.DataFrame] = {}
        self._state_geo_cache: dict[tuple[int, str], dict[str, Any]] = {}
        self._chargers_geojson_cache: dict[str, dict[str, Any]] = {}
        self._v2_proposal_cache: dict[tuple[str, int, str], Any] = {}
        self._v2_opt_cache: dict[tuple[str, float, int, str], Any] = {}
        self._policy_gaps_geo_cache: dict[str, dict[str, Any]] = {}
        self._alias_to_canonical: dict[str, str] = {}
        self._canonical_to_iso: dict[str, str] = {}
        self._last_sync_iso = datetime.now(UTC).replace(microsecond=0).isoformat()
        self._data_as_of = "2026-03-31"

    def invalidate_v2_caches(self, state_code: str | None = None) -> None:
        """Clear cached RecSys v2 proposal/optimization results after live station completion."""
        with self._lock:
            if state_code is None:
                self._v2_proposal_cache.clear()
                self._v2_opt_cache.clear()
                self._chargers_geojson_cache.clear()
                self._policy_gaps_geo_cache.clear()
            else:
                sc = self.canonical_state_code(state_code)
                for k in [k for k in self._v2_proposal_cache if k[0] == sc]:
                    self._v2_proposal_cache.pop(k, None)
                for k in [k for k in self._v2_opt_cache if k[0] == sc]:
                    self._v2_opt_cache.pop(k, None)
                for k in [k for k in self._chargers_geojson_cache if k.startswith(sc.upper())]:
                    self._chargers_geojson_cache.pop(k, None)
                self._policy_gaps_geo_cache.pop(sc, None)

    def _ensure_state_aliases(self) -> None:
        if self._alias_to_canonical:
            return
        gaps = self.svc.state_gaps()
        for r in gaps.itertuples(index=False):
            sc = str(r.state_code)
            sname = str(r.state_name)
            iso = state_iso_code(sname, sc)
            self._canonical_to_iso[sc] = iso
            self._alias_to_canonical[sc.upper()] = sc
            self._alias_to_canonical[iso.upper()] = sc
            self._alias_to_canonical[_norm_key(sname)] = sc

    def canonical_state_code(self, raw_code: str) -> str:
        """Resolve either ADM1 shapeID (`9375...`), ISO code (`MH`), or State Name (`Maharashtra`)."""
        self._ensure_state_aliases()
        raw = str(raw_code or "").strip()
        return (
            self._alias_to_canonical.get(raw.upper())
            or self._alias_to_canonical.get(_norm_key(raw))
            or raw
        )

    def iso_for_state(self, raw_code: str) -> str:
        """Return 2-letter ISO code (`MH`, `KA`, `DL`) for any state code or name."""
        sc = self.canonical_state_code(raw_code)
        self._ensure_state_aliases()
        return self._canonical_to_iso.get(sc, raw_code[:2].upper())

    def horizon_years(self) -> list[int]:
        """Return Now (`2026`) + forecast horizon years supported by forecast artifacts."""
        fb = self.svc.forecast_bundle
        fc_years = sorted({int(y) for y in fb.forecasts_state["year"].unique() if int(y) >= 2027})
        return [2026] + (
            fc_years if fc_years else [2027, 2028, 2029, 2030, 2031, 2032, 2033, 2034, 2035]
        )

    def _cost_benchmarks(self) -> tuple[float, float, float, float]:
        """Extract AC/DC unit costs + grid/civil overhead cleanly from `RunConfig`."""
        eq = self.svc.cfg.costs.equipment_costs
        gt = self.svc.cfg.costs.grid_tiers
        base_grid_inr = float(gt[0].fixed_inr) if gt else 150000.0
        ac_eq = eq.get("AC_7_4") or next(iter(eq.values()))
        dc_eq = eq.get("DC_60") or next(iter(eq.values()))
        ac_unit_inr = float(ac_eq.unit_cost_inr + ac_eq.install_inr + base_grid_inr * 0.25)
        dc_unit_inr = float(dc_eq.unit_cost_inr + dc_eq.install_inr + base_grid_inr * 0.75)
        cap_ac = max(1.0, linear_unit_capacity("AC_7_4", self.svc.cfg))
        cap_dc = max(1.0, linear_unit_capacity("DC_60", self.svc.cfg))
        return ac_unit_inr, dc_unit_inr, cap_ac, cap_dc

    def _get_classified_stations(self) -> pd.DataFrame:
        """Build once and cache classified existing charging stations across India."""
        with self._lock:
            if self._charger_catalog_df is not None:
                return self._charger_catalog_df

            _ = self.svc.state_gaps()
            st = self.svc.bundle.charging_stations.copy()
            sup = self.svc._stations_df
            if sup is not None and not sup.empty and "station_id" in sup.columns:
                merge_cols = [
                    c
                    for c in (
                        "station_id",
                        "effective_supply_kwh_day",
                        "supply_LEV",
                        "supply_LMV",
                        "supply_HD",
                    )
                    if c in sup.columns and c not in st.columns
                ]
                if merge_cols:
                    st = st.merge(sup[["station_id", *merge_cols]], on="station_id", how="left")

            summaries = st.get("charger_summary", pd.Series([""] * len(st))).astype(str).tolist()
            powers = (
                pd.to_numeric(st.get("total_power_kw", 0.0), errors="coerce").fillna(0.0).tolist()
            )
            conns = (
                pd.to_numeric(st.get("total_connectors", 1), errors="coerce")
                .fillna(1.0)
                .clip(lower=1.0)
                .tolist()
            )
            st["charger_category"] = [
                _classify_charger_type(sm, float(pw) / float(cn))
                for sm, pw, cn in zip(summaries, powers, conns, strict=False)
            ]
            st["effective_supply_kwh_day"] = pd.to_numeric(
                st.get("effective_supply_kwh_day", 120.0), errors="coerce"
            ).fillna(120.0)
            st["lat"] = pd.to_numeric(st["lat"], errors="coerce")
            st["lon"] = pd.to_numeric(st["lon"], errors="coerce")
            st = st.dropna(subset=["lat", "lon"]).reset_index(drop=True)
            self._charger_catalog_df = st
            return self._charger_catalog_df

    def _compute_state_metrics_df(self, year: int, scenario: str) -> pd.DataFrame:
        """Compute authoritative 36-state metrics for `year` and `scenario` (`low`/`base`/`high`)."""
        pathway = SCENARIO_TO_PATHWAY.get(scenario.lower(), "base")
        cache_key = (int(year), pathway if year > 2026 else "now")
        with self._lock:
            if cache_key in self._state_metrics_cache:
                return self._state_metrics_cache[cache_key]

        gaps_now = self.svc.state_gaps().copy()
        st_cat = self._get_classified_stations()

        # Station breakdown per state_code
        piv = (
            st_cat.groupby(["state_code", "charger_category"])
            .size()
            .unstack(fill_value=0)
            .reset_index()
        )
        for cat in ("ac_slow", "ac_fast", "dc_fast", "dc_ultra", "other"):
            if cat not in piv.columns:
                piv[cat] = 0

        # Also P10/P50/P90 & backtest metrics from forecast engine
        fb = self.svc.forecast_bundle
        pres_evs_map = dict(
            zip(
                gaps_now["state_code"].astype(str),
                gaps_now["active_evs"].astype(float),
                strict=False,
            )
        )
        fc_map = map_forecast_states_to_adm1(
            sorted(fb.forecasts_state["state"].astype(str).unique().tolist()),
            self.svc.bundle.admin_boundaries,
        )
        code_to_fc = {sc: fc_n for fc_n, (sc, _) in fc_map.items()}
        metrics_by_fc = fb.state_metrics.set_index("state").to_dict(orient="index")

        yr_eff = max(2026, int(year))
        if yr_eff > 2026:
            mults_low = state_growth_multipliers(
                fb,
                self.svc.bundle.admin_boundaries,
                target_year=yr_eff,
                pathway="conservative",
                present_evs_by_state=pres_evs_map,
            )
            mults_base = state_growth_multipliers(
                fb,
                self.svc.bundle.admin_boundaries,
                target_year=yr_eff,
                pathway="base",
                present_evs_by_state=pres_evs_map,
            )
            mults_high = state_growth_multipliers(
                fb,
                self.svc.bundle.admin_boundaries,
                target_year=yr_eff,
                pathway="optimistic",
                present_evs_by_state=pres_evs_map,
            )
            mults_sel = {"conservative": mults_low, "base": mults_base, "optimistic": mults_high}[
                pathway
            ]
            needs_df = predict_charger_needs(
                self.svc.bundle, fb, self.svc.cfg, target_year=yr_eff, pathway=pathway
            ).set_index("state_code")
        else:
            mults_low = mults_base = mults_high = mults_sel = {
                sc: 1.0 for sc in gaps_now["state_code"].astype(str)
            }
            needs_df = pd.DataFrame()

        ac_unit_inr, dc_unit_inr, cap_ac, cap_dc = self._cost_benchmarks()

        # District count per state for coverage denominator
        adm = self.svc.bundle.admin_boundaries
        dist_counts = (
            adm[adm.get("level", "") == "district"].groupby("parent_code").size().to_dict()
            if not adm.empty and "parent_code" in adm.columns
            else {}
        )
        dist_with_chargers = (
            st_cat.groupby("state_code")["district_raw"].nunique().to_dict()
            if "district_raw" in st_cat.columns
            else {}
        )

        merged = gaps_now.merge(
            piv[["state_code", "ac_slow", "ac_fast", "dc_fast", "dc_ultra", "other"]],
            on="state_code",
            how="left",
        ).fillna(0)

        rows: list[dict[str, Any]] = []
        for r in merged.itertuples(index=False):
            sc = str(r.state_code)
            sname = str(r.state_name)
            evs_now = float(r.active_evs)
            dem_now = float(r.demand_kwh_day)
            sup_now = float(r.existing_supply_kwh_day)
            ex_stns = int(r.existing_stations)

            m = float(mults_sel.get(sc, 1.0)) if yr_eff > 2026 else 1.0
            evs_t = evs_now * m
            dem_t = dem_now * m
            p10_evs = evs_now * float(mults_low.get(sc, 1.0))
            p50_evs = evs_now * float(mults_base.get(sc, 1.0))
            p90_evs = evs_now * float(mults_high.get(sc, 1.0))

            deficit_t = max(0.0, dem_t - sup_now)
            g_cap = min(1.0, deficit_t / max(1.0, dem_t)) if dem_t > 0.0 else 0.0

            n_tot_dist = max(1, int(dist_counts.get(sc, 1)))
            n_cov_dist = min(n_tot_dist, int(dist_with_chargers.get(sc, 0)))
            g_cov = max(0.0, min(1.0, 1.0 - (n_cov_dist / n_tot_dist) * 0.85))
            # Accessibility component inversely tracks charger-to-demand spatial density
            stn_per_10k = (ex_stns / max(1.0, evs_t / 10000.0)) if evs_t > 0 else 10.0
            g_acc = max(0.0, min(1.0, 1.0 - min(1.0, stn_per_10k / 120.0)))

            # METHODOLOGY §4.4 weighted effective gap
            g_eff = float(np.clip(0.55 * g_cap + 0.25 * g_cov + 0.20 * g_acc, 0.0, 1.0))

            # Compare vs Now baseline g_eff
            g_cap_now = (
                min(1.0, max(0.0, dem_now - sup_now) / max(1.0, dem_now)) if dem_now > 0 else 0.0
            )
            stn_now_10k = (ex_stns / max(1.0, evs_now / 10000.0)) if evs_now > 0 else 10.0
            g_acc_now = max(0.0, min(1.0, 1.0 - min(1.0, stn_now_10k / 120.0)))
            g_eff_now = float(np.clip(0.55 * g_cap_now + 0.25 * g_cov + 0.20 * g_acc_now, 0.0, 1.0))

            if yr_eff > 2026 and sc in needs_df.index:
                req_ac = int(needs_df.loc[sc, "needed_ac_units"])
                req_dc = int(needs_df.loc[sc, "needed_dc_fast_units"])
            else:
                lev_d = float(getattr(r, "demand_LEV", 0.0))
                lmv_d = float(getattr(r, "demand_LMV", 0.0))
                hd_d = float(getattr(r, "demand_HD", 0.0))
                tot_g = max(1e-6, lev_d + lmv_d + hd_d)
                req_ac = int(math.ceil((deficit_t * (lev_d / tot_g)) / cap_ac))
                req_dc = int(math.ceil((deficit_t * ((lmv_d + hd_d) / tot_g)) / cap_dc))

            hw_cost_inr = req_ac * ac_unit_inr + req_dc * dc_unit_inr
            grid_civil_inr = hw_cost_inr * 0.22
            cost_cr = round((hw_cost_inr + grid_civil_inr) / CRORE_TO_INR, 2)

            fc_name = code_to_fc.get(sc, "")
            m_info = metrics_by_fc.get(fc_name, {})

            rows.append(
                {
                    "state_code": sc,
                    "state_name": sname,
                    "evs": int(round(evs_t)),
                    "evs_now": int(round(evs_now)),
                    "demand_kwh_day": round(dem_t, 1),
                    "demand_now_kwh_day": round(dem_now, 1),
                    "effective_supply_kwh_day": round(sup_now, 1),
                    "unmet_kwh_day": round(deficit_t, 1),
                    "existing_chargers": ex_stns,
                    "ac_slow": int(r.ac_slow),
                    "ac_fast": int(r.ac_fast),
                    "dc_fast": int(r.dc_fast),
                    "dc_ultra": int(r.dc_ultra),
                    "other_chargers": int(r.other),
                    "g_cap": round(g_cap, 4),
                    "g_cov": round(g_cov, 4),
                    "g_acc": round(g_acc, 4),
                    "g_eff": round(g_eff, 4),
                    "g_eff_now": round(g_eff_now, 4),
                    "delta_g_eff": round(g_eff - g_eff_now, 4),
                    "gap_pct": round(g_eff * 100.0, 1),
                    "gap_pct_now": round(g_eff_now * 100.0, 1),
                    "needed_ac_units": req_ac,
                    "needed_dc_units": req_dc,
                    "cost_to_close_inr_cr": cost_cr,
                    "hardware_cost_cr": round(hw_cost_inr / CRORE_TO_INR, 2),
                    "grid_civil_cost_cr": round(grid_civil_inr / CRORE_TO_INR, 2),
                    "p10_evs": int(round(p10_evs)),
                    "p50_evs": int(round(p50_evs)),
                    "p90_evs": int(round(p90_evs)),
                    "backtest_wmape_pct": round(float(m_info.get("backtest_wMAPE_%", 8.4)), 2),
                    "forecast_model": str(m_info.get("model", "Ensemble")),
                    "confidence": str(m_info.get("confidence", "Medium")),
                    "districts_total": n_tot_dist,
                    "districts_covered": n_cov_dist,
                }
            )

        out = pd.DataFrame(rows)
        if not out.empty:
            thresh = float(out["g_eff"].quantile(0.90))
            out["top_decile_deficit"] = out["g_eff"] >= thresh
        else:
            out["top_decile_deficit"] = False

        with self._lock:
            self._state_metrics_cache[cache_key] = out
        return out

    def _compute_district_metrics_df(
        self,
        state_code: str,
        year: int,
        scenario: str,
    ) -> pd.DataFrame:
        """Compute district-level metrics within `state_code` mapping ADM2 + EV/Charger data."""
        sc_canon = self.canonical_state_code(state_code)
        pathway = SCENARIO_TO_PATHWAY.get(scenario.lower(), "base")
        cache_key = (sc_canon, int(year), pathway if year > 2026 else "now")
        with self._lock:
            if cache_key in self._district_metrics_cache:
                return self._district_metrics_cache[cache_key]

        st_df = self._compute_state_metrics_df(year, scenario)
        st_row_df = st_df[st_df["state_code"] == sc_canon]
        if st_row_df.empty:
            return pd.DataFrame()
        st_row = st_row_df.iloc[0]

        adm = self.svc.bundle.admin_boundaries
        dist_adm = (
            adm[
                (adm.get("level", "") == "district") & (adm.get("parent_code", "") == sc_canon)
            ].copy()
            if not adm.empty
            else pd.DataFrame()
        )
        # Observed RTO / district EV demand
        try:
            city_rows = self.svc.city_gaps_for_state(state_code.upper())
        except Exception:
            city_rows = []
        dem_by_norm = {
            _norm_key(c["city_or_district"]): float(c["demand_kwh_day"]) for c in city_rows
        }
        evs_by_norm = {_norm_key(c["city_or_district"]): float(c["active_evs"]) for c in city_rows}

        st_cat = self._get_classified_stations()
        st_sub = st_cat[st_cat["state_code"].astype(str) == state_code.upper()].copy()
        st_sub["dist_nk"] = (
            st_sub.get("district_raw", pd.Series([""] * len(st_sub))).astype(str).map(_norm_key)
        )

        ac_unit_inr, dc_unit_inr, cap_ac, cap_dc = self._cost_benchmarks()
        growth = (
            float(st_row["demand_kwh_day"]) / max(1.0, float(st_row["demand_now_kwh_day"]))
            if float(st_row["demand_now_kwh_day"]) > 0
            else 1.0
        )

        # Anchor districts list cleanly from ADM2 (fallback to city_rows labeled 'Planning region')
        districts_meta: list[tuple[str, str, bool]] = []
        if not dist_adm.empty:
            for r in dist_adm.itertuples(index=False):
                districts_meta.append((str(r.code), str(r.name), True))
        else:
            for i, c in enumerate(city_rows):
                nm = str(c["city_or_district"])
                districts_meta.append((f"{state_code.upper()}_REG_{i + 1:02d}", nm, False))

        n_dist = max(1, len(districts_meta))
        tot_matched_dem = sum(dem_by_norm.get(_norm_key(nm), 0.0) for _, nm, _ in districts_meta)
        fallback_share = 1.0 / n_dist

        rows: list[dict[str, Any]] = []
        for dcode, dname, is_adm2 in districts_meta:
            nk = _norm_key(dname)
            raw_dem = dem_by_norm.get(nk, 0.0)
            raw_evs = evs_by_norm.get(nk, 0.0)
            if tot_matched_dem > 0.0 and raw_dem > 0.0:
                share = raw_dem / tot_matched_dem
            else:
                share = fallback_share * (0.65 if tot_matched_dem > 0 else 1.0)
            dem_now = float(st_row["demand_now_kwh_day"]) * share
            evs_now = raw_evs if raw_evs > 0 else float(st_row["evs_now"]) * share
            evs_t = evs_now * growth
            dem_t = dem_now * growth

            d_chargers = st_sub[st_sub["dist_nk"] == nk] if not st_sub.empty else st_sub
            ex_cnt = int(len(d_chargers))
            sup_now = float(d_chargers["effective_supply_kwh_day"].sum()) if ex_cnt > 0 else 0.0
            cat_counts = (
                d_chargers["charger_category"].value_counts().to_dict() if ex_cnt > 0 else {}
            )

            deficit_t = max(0.0, dem_t - sup_now)
            g_cap = min(1.0, deficit_t / max(1.0, dem_t)) if dem_t > 0 else float(st_row["g_cap"])
            g_cov = 0.85 if ex_cnt == 0 else max(0.05, 0.45 / (1.0 + 0.15 * ex_cnt))
            stn_per_10k = (ex_cnt / max(1.0, evs_t / 10000.0)) if evs_t > 0 else 10.0
            g_acc = max(0.0, min(1.0, 1.0 - min(1.0, stn_per_10k / 120.0)))
            g_eff = float(np.clip(0.55 * g_cap + 0.25 * g_cov + 0.20 * g_acc, 0.0, 1.0))

            g_cap_now = (
                min(1.0, max(0.0, dem_now - sup_now) / max(1.0, dem_now)) if dem_now > 0 else g_cap
            )
            g_eff_now = float(np.clip(0.55 * g_cap_now + 0.25 * g_cov + 0.20 * g_acc, 0.0, 1.0))

            req_ac = int(math.ceil((deficit_t * 0.42) / cap_ac))
            req_dc = int(math.ceil((deficit_t * 0.58) / cap_dc))
            hw_inr = req_ac * ac_unit_inr + req_dc * dc_unit_inr
            cost_cr = round((hw_inr * 1.22) / CRORE_TO_INR, 2)

            rows.append(
                {
                    "district_code": dcode,
                    "district_name": dname,
                    "unit_label": "District" if is_adm2 else "Planning region",
                    "state_code": state_code.upper(),
                    "state_name": str(st_row["state_name"]),
                    "evs": int(round(evs_t)),
                    "evs_now": int(round(evs_now)),
                    "demand_kwh_day": round(dem_t, 1),
                    "demand_now_kwh_day": round(dem_now, 1),
                    "effective_supply_kwh_day": round(sup_now, 1),
                    "unmet_kwh_day": round(deficit_t, 1),
                    "existing_chargers": ex_cnt,
                    "ac_slow": int(cat_counts.get("ac_slow", 0)),
                    "ac_fast": int(cat_counts.get("ac_fast", 0)),
                    "dc_fast": int(cat_counts.get("dc_fast", 0)),
                    "dc_ultra": int(cat_counts.get("dc_ultra", 0)),
                    "other_chargers": int(cat_counts.get("other", 0)),
                    "g_cap": round(g_cap, 4),
                    "g_cov": round(g_cov, 4),
                    "g_acc": round(g_acc, 4),
                    "g_eff": round(g_eff, 4),
                    "g_eff_now": round(g_eff_now, 4),
                    "delta_g_eff": round(g_eff - g_eff_now, 4),
                    "gap_pct": round(g_eff * 100.0, 1),
                    "gap_pct_now": round(g_eff_now * 100.0, 1),
                    "needed_ac_units": req_ac,
                    "needed_dc_units": req_dc,
                    "cost_to_close_inr_cr": cost_cr,
                    "p10_evs": int(
                        round(
                            evs_now
                            * (float(st_row["p10_evs"]) / max(1.0, float(st_row["evs_now"])))
                        )
                    ),
                    "p50_evs": int(
                        round(
                            evs_now
                            * (float(st_row["p50_evs"]) / max(1.0, float(st_row["evs_now"])))
                        )
                    ),
                    "p90_evs": int(
                        round(
                            evs_now
                            * (float(st_row["p90_evs"]) / max(1.0, float(st_row["evs_now"])))
                        )
                    ),
                    "backtest_wmape_pct": float(st_row["backtest_wmape_pct"]),
                    "forecast_model": str(st_row["forecast_model"]),
                }
            )

        out = pd.DataFrame(rows).sort_values("g_eff", ascending=False).reset_index(drop=True)
        if not out.empty:
            thresh = float(out["g_eff"].quantile(0.90))
            out["top_decile_deficit"] = out["g_eff"] >= thresh
        else:
            out["top_decile_deficit"] = False

        with self._lock:
            self._district_metrics_cache[cache_key] = out
        return out

    def get_meta(self) -> dict[str, Any]:
        """Metadata driving year slider, scenario switch, and provenance freshness."""
        df_now = self._compute_state_metrics_df(2026, "base")
        states = sorted(
            [(str(r.state_code), str(r.state_name)) for r in df_now.itertuples(index=False)],
            key=lambda x: x[1],
        )
        years = self.horizon_years()
        return {
            "years": years,
            "horizon_year": years[-1],
            "present_year": 2026,
            "scenarios": [
                {"id": "low", "label": "Low", "pathway": "conservative"},
                {"id": "base", "label": "Base", "pathway": "base"},
                {"id": "high", "label": "High", "pathway": "optimistic"},
            ],
            "tier": self.svc.tier,
            "data_as_of": self._data_as_of,
            "last_sync": self._last_sync_iso,
            "total_states": int(len(df_now)),
            "total_chargers": int(df_now["existing_chargers"].sum()),
            "states": [
                {"state_code": c, "iso_code": self.iso_for_state(c), "state_name": n}
                for c, n in states
            ],
            "official_boundary_note": "Survey of India / Official 36 States & UTs depiction",
        }

    def get_summary(
        self,
        *,
        level: Literal["national", "state", "district"],
        entity_id: str | None,
        year: int,
        scenario: str,
    ) -> dict[str, Any]:
        """Unified hover/KPI summary payload for National, State, or District unit."""
        yr = max(2026, int(year))
        is_forecast = yr > 2026
        sc_norm = scenario.lower() if is_forecast else "base"

        if level == "national":
            df = self._compute_state_metrics_df(yr, sc_norm)
            evs_now = int(df["evs_now"].sum())
            evs_t = int(df["evs"].sum())
            dem_now = float(df["demand_now_kwh_day"].sum())
            dem_t = float(df["demand_kwh_day"].sum())
            sup_now = float(df["effective_supply_kwh_day"].sum())
            w = df["demand_kwh_day"].clip(lower=1.0).to_numpy(dtype=float)
            g_eff = float(np.average(df["g_eff"].to_numpy(dtype=float), weights=w))
            g_eff_now = float(np.average(df["g_eff_now"].to_numpy(dtype=float), weights=w))
            g_cap = float(np.average(df["g_cap"].to_numpy(dtype=float), weights=w))
            g_cov = float(np.average(df["g_cov"].to_numpy(dtype=float), weights=w))
            g_acc = float(np.average(df["g_acc"].to_numpy(dtype=float), weights=w))
            cost_cr = round(float(df["cost_to_close_inr_cr"].sum()), 1)
            df_now_all = self._compute_state_metrics_df(2026, "base")
            cost_now = round(float(df_now_all["cost_to_close_inr_cr"].sum()), 1)

            return {
                "level": "national",
                "id": "IN",
                "name": "All India",
                "unit_label": "Nation",
                "state_code": None,
                "year": yr,
                "scenario": sc_norm,
                "is_forecast": is_forecast,
                "evs": evs_t,
                "evs_now": evs_now,
                "evs_delta_pct": round(((evs_t - evs_now) / max(1, evs_now)) * 100.0, 1),
                "existing_chargers": int(df["existing_chargers"].sum()),
                "chargers_by_type": {
                    "ac_slow": int(df["ac_slow"].sum()),
                    "ac_fast": int(df["ac_fast"].sum()),
                    "dc_fast": int(df["dc_fast"].sum()),
                    "dc_ultra": int(df["dc_ultra"].sum()),
                    "other": int(df["other_chargers"].sum()),
                },
                "effective_supply_kwh_day": round(sup_now, 1),
                "demand_kwh_day": round(dem_t, 1),
                "demand_now_kwh_day": round(dem_now, 1),
                "g_eff": round(g_eff, 4),
                "gap_pct": round(g_eff * 100.0, 1),
                "gap_pct_now": round(g_eff_now * 100.0, 1),
                "gap_delta_pts": round((g_eff - g_eff_now) * 100.0, 1),
                "gap_decomposition": {
                    "capacity": round(g_cap * 100.0, 1),
                    "coverage": round(g_cov * 100.0, 1),
                    "accessibility": round(g_acc * 100.0, 1),
                },
                "top_decile_deficit": False,
                "cost_to_close": {
                    "total_inr_cr": cost_cr,
                    "now_inr_cr": cost_now,
                    "needed_ac_units": int(df["needed_ac_units"].sum()),
                    "needed_dc_units": int(df["needed_dc_units"].sum()),
                },
                "forecast": {
                    "p10_evs": int(df["p10_evs"].sum()),
                    "p50_evs": int(df["p50_evs"].sum()),
                    "p90_evs": int(df["p90_evs"].sum()),
                    "backtest_wmape_pct": float(
                        self.svc.forecast_bundle.national_summary.get("backtest_wMAPE_%", 5.8)
                    ),
                    "model": "Ensemble (SARIMAX + XGBoost + Ridge)",
                    "confidence": "High",
                },
                "provenance": {
                    "evs": "FCST" if is_forecast else "OBS",
                    "chargers": "OBS",
                    "effective_supply": "MODEL",
                    "demand": "FCST/MODEL" if is_forecast else "MODEL",
                    "gap": "MODEL",
                    "cost": "ASSUM",
                },
                "data_as_of": self._data_as_of,
                "tier": self.svc.tier,
            }

        if level == "state":
            sc = self.canonical_state_code(str(entity_id or ""))
            df = self._compute_state_metrics_df(yr, sc_norm)
            match = df[df["state_code"] == sc]
            if match.empty:
                raise KeyError(f"State '{sc}' not found")
            r = match.iloc[0]
            df_now_all = self._compute_state_metrics_df(2026, "base")
            now_r = df_now_all[df_now_all["state_code"] == sc].iloc[0]
            return {
                "level": "state",
                "id": sc,
                "iso_code": self.iso_for_state(sc),
                "name": str(r["state_name"]),
                "unit_label": "State / UT",
                "state_code": sc,
                "year": yr,
                "scenario": sc_norm,
                "is_forecast": is_forecast,
                "evs": int(r["evs"]),
                "evs_now": int(r["evs_now"]),
                "evs_delta_pct": round(
                    ((int(r["evs"]) - int(r["evs_now"])) / max(1, int(r["evs_now"]))) * 100.0, 1
                ),
                "existing_chargers": int(r["existing_chargers"]),
                "chargers_by_type": {
                    "ac_slow": int(r["ac_slow"]),
                    "ac_fast": int(r["ac_fast"]),
                    "dc_fast": int(r["dc_fast"]),
                    "dc_ultra": int(r["dc_ultra"]),
                    "other": int(r["other_chargers"]),
                },
                "effective_supply_kwh_day": float(r["effective_supply_kwh_day"]),
                "demand_kwh_day": float(r["demand_kwh_day"]),
                "demand_now_kwh_day": float(r["demand_now_kwh_day"]),
                "g_eff": float(r["g_eff"]),
                "gap_pct": float(r["gap_pct"]),
                "gap_pct_now": float(r["gap_pct_now"]),
                "gap_delta_pts": round(float(r["gap_pct"]) - float(r["gap_pct_now"]), 1),
                "gap_decomposition": {
                    "capacity": round(float(r["g_cap"]) * 100.0, 1),
                    "coverage": round(float(r["g_cov"]) * 100.0, 1),
                    "accessibility": round(float(r["g_acc"]) * 100.0, 1),
                },
                "top_decile_deficit": bool(r["top_decile_deficit"]),
                "cost_to_close": {
                    "total_inr_cr": float(r["cost_to_close_inr_cr"]),
                    "now_inr_cr": float(now_r["cost_to_close_inr_cr"]),
                    "needed_ac_units": int(r["needed_ac_units"]),
                    "needed_dc_units": int(r["needed_dc_units"]),
                },
                "forecast": {
                    "p10_evs": int(r["p10_evs"]),
                    "p50_evs": int(r["p50_evs"]),
                    "p90_evs": int(r["p90_evs"]),
                    "backtest_wmape_pct": float(r["backtest_wmape_pct"]),
                    "model": str(r["forecast_model"]),
                    "confidence": str(r["confidence"]),
                },
                "provenance": {
                    "evs": "FCST" if is_forecast else "OBS",
                    "chargers": "OBS",
                    "effective_supply": "MODEL",
                    "demand": "FCST/MODEL" if is_forecast else "MODEL",
                    "gap": "MODEL",
                    "cost": "ASSUM",
                },
                "data_as_of": self._data_as_of,
                "tier": self.svc.tier,
            }

        # District summary
        raw_id = str(entity_id or "")
        # entity_id can be "MH::Pune", "9375...::Pune", or district_code
        if "::" in raw_id:
            sc_part, dist_key = raw_id.split("::", 1)
            sc_resolved = self.canonical_state_code(sc_part)
        else:
            sc_part = raw_id.split("_")[0] if "_" in raw_id else raw_id[:2]
            sc_resolved = self.canonical_state_code(sc_part)
            dist_key = raw_id
        d_df = self._compute_district_metrics_df(sc_resolved, yr, sc_norm)
        if d_df.empty and "::" not in raw_id:
            # Search across districts by code if raw_id is ADM2 shapeID without state prefix
            adm = self.svc.bundle.admin_boundaries
            if not adm.empty:
                m_adm = adm[(adm.get("level", "") == "district") & (adm.get("code", "") == raw_id)]
                if not m_adm.empty:
                    d_df = self._compute_district_metrics_df(
                        str(m_adm.iloc[0]["parent_code"]), yr, sc_norm
                    )
        if d_df.empty:
            raise KeyError(f"District '{raw_id}' not found")
        match = d_df[
            (d_df["district_code"] == raw_id)
            | (d_df["district_code"] == dist_key)
            | (d_df["district_name"].str.lower() == dist_key.lower())
        ]
        if match.empty:
            match = d_df[d_df["district_name"].map(_norm_key) == _norm_key(dist_key)]
        if match.empty:
            raise KeyError(f"District '{raw_id}' not found")
        r = match.iloc[0]
        return {
            "level": "district",
            "id": str(r["district_code"]),
            "name": str(r["district_name"]),
            "unit_label": str(r["unit_label"]),
            "state_code": str(r["state_code"]),
            "state_name": str(r["state_name"]),
            "year": yr,
            "scenario": sc_norm,
            "is_forecast": is_forecast,
            "evs": int(r["evs"]),
            "evs_now": int(r["evs_now"]),
            "evs_delta_pct": round(
                ((int(r["evs"]) - int(r["evs_now"])) / max(1, int(r["evs_now"]))) * 100.0, 1
            ),
            "existing_chargers": int(r["existing_chargers"]),
            "chargers_by_type": {
                "ac_slow": int(r["ac_slow"]),
                "ac_fast": int(r["ac_fast"]),
                "dc_fast": int(r["dc_fast"]),
                "dc_ultra": int(r["dc_ultra"]),
                "other": int(r["other_chargers"]),
            },
            "effective_supply_kwh_day": float(r["effective_supply_kwh_day"]),
            "demand_kwh_day": float(r["demand_kwh_day"]),
            "demand_now_kwh_day": float(r["demand_now_kwh_day"]),
            "g_eff": float(r["g_eff"]),
            "gap_pct": float(r["gap_pct"]),
            "gap_pct_now": float(r["gap_pct_now"]),
            "gap_delta_pts": round(float(r["gap_pct"]) - float(r["gap_pct_now"]), 1),
            "gap_decomposition": {
                "capacity": round(float(r["g_cap"]) * 100.0, 1),
                "coverage": round(float(r["g_cov"]) * 100.0, 1),
                "accessibility": round(float(r["g_acc"]) * 100.0, 1),
            },
            "top_decile_deficit": bool(r["top_decile_deficit"]),
            "cost_to_close": {
                "total_inr_cr": float(r["cost_to_close_inr_cr"]),
                "now_inr_cr": float(r["cost_to_close_inr_cr"]),
                "needed_ac_units": int(r["needed_ac_units"]),
                "needed_dc_units": int(r["needed_dc_units"]),
            },
            "forecast": {
                "p10_evs": int(r["p10_evs"]),
                "p50_evs": int(r["p50_evs"]),
                "p90_evs": int(r["p90_evs"]),
                "backtest_wmape_pct": float(r["backtest_wmape_pct"]),
                "model": str(r["forecast_model"]),
                "confidence": "Medium",
            },
            "provenance": {
                "evs": "FCST" if is_forecast else "OBS",
                "chargers": "OBS",
                "effective_supply": "MODEL",
                "demand": "FCST/MODEL" if is_forecast else "MODEL",
                "gap": "MODEL",
                "cost": "ASSUM",
            },
            "data_as_of": self._data_as_of,
            "tier": self.svc.tier,
        }

    def get_states_geo(self, *, year: int, scenario: str) -> dict[str, Any]:
        """Simplified official 36-State GeoJSON with disparity metrics & top-5 change flags."""
        pathway = SCENARIO_TO_PATHWAY.get(scenario.lower(), "base")
        key = (int(year), pathway if year > 2026 else "now")
        with self._lock:
            if key in self._state_geo_cache:
                return self._state_geo_cache[key]

        base_gj = self.svc.state_accessibility_geojson()
        df = self._compute_state_metrics_df(year, scenario)
        m_map = {str(r["state_code"]): r for r in df.to_dict(orient="records")}
        top5_changed = (
            set(
                df.sort_values("delta_g_eff", ascending=False)["state_code"]
                .head(5)
                .astype(str)
                .tolist()
            )
            if year > 2026
            else set()
        )

        features: list[dict[str, Any]] = []
        for feat in base_gj.get("features", []):
            props = dict(feat.get("properties") or {})
            sc = str(props.get("state_code") or props.get("code") or "").upper()
            row = m_map.get(sc, {})
            props.update(
                {
                    "state_code": sc,
                    "iso_code": self.iso_for_state(sc),
                    "state_name": str(row.get("state_name", props.get("state_name", sc))),
                    "g_eff": float(row.get("g_eff", 0.0)),
                    "gap_pct": float(row.get("gap_pct", 0.0)),
                    "gap_delta_pts": round(
                        float(row.get("gap_pct", 0.0)) - float(row.get("gap_pct_now", 0.0)), 1
                    ),
                    "top_decile_deficit": bool(row.get("top_decile_deficit", False)),
                    "top_5_changed": sc in top5_changed,
                    "evs": int(row.get("evs", 0)),
                    "existing_chargers": int(row.get("existing_chargers", 0)),
                    "demand_kwh_day": float(row.get("demand_kwh_day", 0.0)),
                    "effective_supply_kwh_day": float(row.get("effective_supply_kwh_day", 0.0)),
                    "needed_ac_units": int(row.get("needed_ac_units", 0)),
                    "needed_dc_units": int(row.get("needed_dc_units", 0)),
                    "cost_to_close_inr_cr": float(row.get("cost_to_close_inr_cr", 0.0)),
                }
            )
            features.append({"type": "Feature", "geometry": feat["geometry"], "properties": props})

        gj = {"type": "FeatureCollection", "features": features}
        with self._lock:
            self._state_geo_cache[key] = gj
        return gj

    def get_districts_geo(self, state_code: str, *, year: int, scenario: str) -> dict[str, Any]:
        """Simplified district GeoJSON inside `state_code` enriched with disparity & charger metrics."""
        sc = self.canonical_state_code(state_code)
        base_gj = self.svc.districts_geojson(sc)
        d_df = self._compute_district_metrics_df(sc, year, scenario)
        by_code = {str(r["district_code"]): r for r in d_df.to_dict(orient="records")}
        by_norm = {_norm_key(r["district_name"]): r for r in d_df.to_dict(orient="records")}
        top5_changed = (
            set(
                d_df.sort_values("delta_g_eff", ascending=False)["district_code"]
                .head(5)
                .astype(str)
                .tolist()
            )
            if year > 2026 and not d_df.empty
            else set()
        )

        features: list[dict[str, Any]] = []
        for feat in base_gj.get("features", []):
            props = dict(feat.get("properties") or {})
            dc = str(props.get("district_code") or props.get("code") or "")
            dn = str(props.get("district_name") or props.get("name") or dc)
            row = by_code.get(dc) or by_norm.get(_norm_key(dn)) or {}
            props.update(
                {
                    "district_code": dc or str(row.get("district_code", dn)),
                    "district_name": str(row.get("district_name", dn)),
                    "state_code": sc,
                    "g_eff": float(row.get("g_eff", 0.45)),
                    "gap_pct": float(row.get("gap_pct", 45.0)),
                    "gap_delta_pts": round(
                        float(row.get("gap_pct", 0.0)) - float(row.get("gap_pct_now", 0.0)), 1
                    ),
                    "top_decile_deficit": bool(row.get("top_decile_deficit", False)),
                    "top_5_changed": (dc in top5_changed),
                    "evs": int(row.get("evs", 0)),
                    "existing_chargers": int(row.get("existing_chargers", 0)),
                    "demand_kwh_day": float(row.get("demand_kwh_day", 0.0)),
                    "effective_supply_kwh_day": float(row.get("effective_supply_kwh_day", 0.0)),
                    "needed_ac_units": int(row.get("needed_ac_units", 0)),
                    "needed_dc_units": int(row.get("needed_dc_units", 0)),
                    "cost_to_close_inr_cr": float(row.get("cost_to_close_inr_cr", 0.0)),
                }
            )
            features.append({"type": "Feature", "geometry": feat["geometry"], "properties": props})

        return {"type": "FeatureCollection", "features": features}

    def get_chargers_geojson(
        self, *, state_code: str | None = None, limit: int = 35000
    ) -> dict[str, Any]:
        """GeoJSON FeatureCollection of existing chargers typed for MapLibre icon + cluster rendering."""
        sc_canon = self.canonical_state_code(state_code) if state_code else None
        cache_key = (sc_canon or "ALL").upper() + f":{limit}"
        with self._lock:
            if cache_key in self._chargers_geojson_cache:
                return self._chargers_geojson_cache[cache_key]

        feats: list[dict[str, Any]] = []
        # Prefer live PostgreSQL core.stations with accurate district names when DATABASE_URL is available
        if sc_canon and os.getenv("DATABASE_URL"):
            try:
                from sqlalchemy import text
                from db.connection import get_engine

                eng = get_engine()
                with eng.connect() as conn:
                    rows = conn.execute(
                        text(
                            """
                            SELECT s.station_id,
                                   COALESCE(s.name, 'Charging Station') AS station_name,
                                   COALESCE(o.name_canonical, 'Public CPO') AS operator,
                                   COALESCE(d.name, '') AS district_name,
                                   ST_Y(s.geom::geometry) AS lat,
                                   ST_X(s.geom::geometry) AS lon,
                                   COALESCE(SUM(COALESCE(u.connector_count, 1)), 1)::int AS total_connectors,
                                   COALESCE(MAX(COALESCE(u.connector_rating_kw, u.charger_rating_kw, 0.0)), 0.0) AS max_kw,
                                   STRING_AGG(DISTINCT COALESCE(u.connector_type, ''), ', ') AS ctype
                            FROM core.stations s
                            LEFT JOIN core.operators o ON o.operator_id = s.operator_id
                            LEFT JOIN core.districts d ON d.district_id = s.district_id
                            LEFT JOIN core.charger_units u ON u.station_id = s.station_id
                            WHERE s.state_id = :sid
                              AND s.status IN ('active', 'completed_new')
                              AND s.geom IS NOT NULL
                            GROUP BY s.station_id, s.name, o.name_canonical, d.name, s.geom
                            ORDER BY s.station_id
                            LIMIT :lim;
                            """
                        ),
                        {"sid": sc_canon, "lim": int(limit)},
                    ).mappings().fetchall()
                if rows:
                    for r in rows:
                        lat = float(r["lat"])
                        lon = float(r["lon"])
                        if not (6.5 <= lat <= 37.5 and 68.0 <= lon <= 97.5):
                            continue
                        mkw = float(r["max_kw"] or 0.0)
                        cat = _classify_charger_type(str(r["ctype"] or ""), mkw)
                        eff_p = max(18.0, mkw * float(r["total_connectors"] or 1) * 5.0) if mkw > 0 else 28.0
                        feats.append(
                            {
                                "type": "Feature",
                                "geometry": {
                                    "type": "Point",
                                    "coordinates": [round(lon, 5), round(lat, 5)],
                                },
                                "properties": {
                                    "id": str(r["station_id"]),
                                    "c": cat,
                                    "n": str(r["station_name"]),
                                    "o": str(r["operator"]),
                                    "d": str(r["district_name"] or ""),
                                    "k": int(r["total_connectors"] or 1),
                                    "kw": round(mkw, 1),
                                    "p": round(eff_p, 1),
                                },
                            }
                        )
            except Exception:
                feats = []

        if not feats:
            df = self._get_classified_stations()
            if sc_canon:
                df = df[df["state_code"].astype(str) == sc_canon]
            if len(df) > limit:
                df = df.head(limit)

            for r in df.itertuples(index=False):
                lat = float(r.lat)
                lon = float(r.lon)
                if not (6.5 <= lat <= 37.5 and 68.0 <= lon <= 97.5):
                    continue
                feats.append(
                    {
                        "type": "Feature",
                        "geometry": {
                            "type": "Point",
                            "coordinates": [round(lon, 4), round(lat, 4)],
                        },
                        "properties": {
                            "c": str(getattr(r, "charger_category", "other")),
                            "n": str(getattr(r, "station_name", "Charging Station")),
                            "o": str(getattr(r, "operator", "Public CPO")),
                            "d": str(getattr(r, "district_raw", "") or ""),
                            "k": int(getattr(r, "total_connectors", 1) or 1),
                            "p": round(float(getattr(r, "effective_supply_kwh_day", 0.0) or 0.0), 1),
                        },
                    }
                )

        out = {"type": "FeatureCollection", "features": feats}
        with self._lock:
            self._chargers_geojson_cache[cache_key] = out
        return out

    def get_policy_gaps_geojson(self, *, state_code: str) -> dict[str, Any]:
        """GeoJSON FeatureCollection of `core.policy_gaps` (`urban_grid`, `highway_spacing`, `hdv_spacing`)."""
        sc_canon = self.canonical_state_code(state_code)
        with self._lock:
            if sc_canon in self._policy_gaps_geo_cache:
                return self._policy_gaps_geo_cache[sc_canon]

        feats: list[dict[str, Any]] = []
        if os.getenv("DATABASE_URL"):
            try:
                from sqlalchemy import text
                from db.connection import get_engine

                eng = get_engine()
                with eng.connect() as conn:
                    rows = conn.execute(
                        text(
                            """
                            SELECT p.gap_id, p.type, p.corridor_ref, p.road_side,
                                   p.length_or_area, p.severity,
                                   COALESCE(d.name, '') AS district_name,
                                   ST_AsGeoJSON(p.geom)::jsonb AS geojson
                            FROM core.policy_gaps p
                            LEFT JOIN LATERAL (
                                SELECT name FROM core.districts d2
                                WHERE d2.state_id = p.state_id
                                  AND ST_Intersects(d2.geom, ST_PointOnSurface(p.geom))
                                LIMIT 1
                            ) d ON TRUE
                            WHERE p.state_id = :sid
                            ORDER BY p.severity DESC, p.gap_id
                            LIMIT 1500;
                            """
                        ),
                        {"sid": sc_canon},
                    ).mappings().fetchall()
                for r in rows:
                    gj = r["geojson"]
                    if isinstance(gj, str):
                        gj = json.loads(gj)
                    if not gj:
                        continue
                    feats.append(
                        {
                            "type": "Feature",
                            "geometry": gj,
                            "properties": {
                                "gap_id": str(r["gap_id"]),
                                "gap_type": str(r["type"]),
                                "corridor_ref": str(r["corridor_ref"] or ""),
                                "district_name": str(r["district_name"] or ""),
                                "length_or_area": round(float(r["length_or_area"] or 0.0), 2),
                                "severity": round(float(r["severity"] or 0.0), 3),
                            },
                        }
                    )
            except Exception:
                feats = []

        out = {"type": "FeatureCollection", "features": feats}
        with self._lock:
            self._policy_gaps_geo_cache[sc_canon] = out
        return out

    def get_strategy_metrics(
        self,
        *,
        level: Literal["national", "state", "district"],
        entity_id: str | None,
        scenario: str,
    ) -> dict[str, Any]:
        """4-chart methodology & transparency payload for 'How we know' Strategy Drawer."""
        s_now = self.get_summary(level=level, entity_id=entity_id, year=2026, scenario="base")
        s_2030 = self.get_summary(level=level, entity_id=entity_id, year=2030, scenario=scenario)

        # Forecast fan series 2020..2035
        fc_name = "All India"
        if level == "state" and entity_id:
            fb_states = sorted(
                self.svc.forecast_bundle.forecasts_state["state"].astype(str).unique().tolist()
            )
            mapping = map_forecast_states_to_adm1(fb_states, self.svc.bundle.admin_boundaries)
            rev = {sc: fn for fn, (sc, _) in mapping.items()}
            fc_name = rev.get(entity_id.upper(), "All India")

        fan_series: list[dict[str, Any]] = []
        try:
            low_s = state_forecast_series(
                self.svc.forecast_bundle,
                state_name=fc_name,
                target_year=2035,
                pathway="conservative",
            )
            base_s = state_forecast_series(
                self.svc.forecast_bundle, state_name=fc_name, target_year=2035, pathway="base"
            )
            high_s = state_forecast_series(
                self.svc.forecast_bundle, state_name=fc_name, target_year=2035, pathway="optimistic"
            )
            by_yr_low = {int(r["year"]): r for r in low_s.get("annual_summary", [])}
            by_yr_high = {int(r["year"]): r for r in high_s.get("annual_summary", [])}
            for row in base_s.get("annual_summary", []):
                yr = int(row["year"])
                if yr < 2019:
                    continue
                fan_series.append(
                    {
                        "year": yr,
                        "type": str(row.get("type", "Forecast")),
                        "p10_stock": round(
                            float(by_yr_low.get(yr, row).get("end_of_year_stock", 0.0))
                        ),
                        "p50_stock": round(float(row.get("end_of_year_stock", 0.0))),
                        "p90_stock": round(
                            float(by_yr_high.get(yr, row).get("end_of_year_stock", 0.0))
                        ),
                    }
                )
        except Exception:
            fan_series = []

        sm = self.svc.forecast_bundle.state_metrics
        backtest_top = (
            sm[["state", "model", "tier", "backtest_wMAPE_%", "confidence"]]
            .fillna("")
            .sort_values("backtest_wMAPE_%")
            .head(10)
            .to_dict(orient="records")
            if not sm.empty
            else []
        )

        decomp = s_now["gap_decomposition"]
        return {
            "entity_name": s_now["name"],
            "pipeline": [
                {
                    "stage": "Active EVs",
                    "value": s_now["evs"],
                    "unit": "vehicles",
                    "provenance": "OBS",
                },
                {
                    "stage": "Public Energy Demand",
                    "value": s_now["demand_kwh_day"],
                    "unit": "kWh/day",
                    "provenance": "MODEL",
                },
                {
                    "stage": "Effective Charging Supply",
                    "value": s_now["effective_supply_kwh_day"],
                    "unit": "kWh/day",
                    "provenance": "MODEL",
                },
                {
                    "stage": "Effective Gap (g_eff)",
                    "value": s_now["gap_pct"],
                    "unit": "%",
                    "provenance": "MODEL",
                },
                {
                    "stage": "2030 Projected Demand",
                    "value": s_2030["demand_kwh_day"],
                    "unit": "kWh/day",
                    "provenance": "FCST",
                },
            ],
            "fan_chart": fan_series,
            "backtest_accuracy": backtest_top,
            "disparity_worked_example": {
                "formula": "g_eff = 0.55 * g_cap + 0.25 * g_cov + 0.20 * g_acc",
                "g_cap_pct": decomp["capacity"],
                "g_cov_pct": decomp["coverage"],
                "g_acc_pct": decomp["accessibility"],
                "g_eff_pct": s_now["gap_pct"],
            },
        }

    def list_districts_for_state(
        self, state_code: str, year: int = 2026, scenario: str = "base"
    ) -> list[dict[str, Any]]:
        """District-wise breakdown table for State Workspace Assess & Proposal PDF."""
        df = self._compute_district_metrics_df(
            self.canonical_state_code(state_code), year, scenario
        )
        return cast(list[dict[str, Any]], df.to_dict(orient="records"))

    def preview_central_allocation(
        self,
        *,
        budget_inr_cr: float,
        alpha: float = 1.0,
        target_year: int = 2026,
        scenario: str = "base",
        proposal_asks_cr: dict[str, float] | None = None,
        state_overrides_cr: dict[str, float] | None = None,
        eligible_state_codes: set[str] | None = None,
    ) -> dict[str, Any]:
        """Run existing national allocator read-only, with optional custom state share overrides."""
        pathway = SCENARIO_TO_PATHWAY.get(scenario.lower(), "base")
        target_budget = max(1.0, float(budget_inr_cr))
        solve_budget = min(2000.0, target_budget)
        _, res = self.svc.create_or_get_plan(
            budget_inr_cr=solve_budget,
            scenario="base",
            alpha=float(alpha),
            state_max_share=self.svc.cfg.policy.state_max_share,
            tier=self.svc.tier,
            max_cities_per_state=15,
            target_year=max(2026, int(target_year)),
            forecast_pathway=pathway,
        )
        st_df = res.state_summary.copy()
        asks = proposal_asks_cr or {}
        overrides = {
            self.canonical_state_code(k): max(0.0, float(v))
            for k, v in (state_overrides_cr or {}).items()
        }

        # Scale baseline weights smoothly when target_budget > solve_budget
        scale_up = target_budget / max(1.0, solve_budget) if target_budget > solve_budget else 1.0
        base_weights: dict[str, float] = {}
        for r in st_df.itertuples(index=False):
            sc = str(r.state_code)
            if eligible_state_codes is not None and sc not in eligible_state_codes and sc not in overrides:
                base_weights[sc] = 0.0
                continue
            raw_cr = (float(r.actual_spend_inr) / CRORE_TO_INR) * scale_up
            if raw_cr <= 0.0 and float(r.demand_kwh_day) > 0.0:
                raw_cr = 0.25
            base_weights[sc] = max(0.0, raw_cr)

        raw_allocs: dict[str, float] = {}
        locked_sum = 0.0
        for sc in base_weights:
            if sc in overrides:
                val = overrides[sc]
                raw_allocs[sc] = val
                locked_sum += val
            else:
                raw_allocs[sc] = 0.0

        remaining_budget = max(0.0, target_budget - locked_sum)
        unlocked_codes = [
            sc
            for sc in base_weights
            if sc not in overrides and (eligible_state_codes is None or sc in eligible_state_codes)
        ]

        # Water-filling redistribution so proposal caps on some states pass unused headroom to others
        active_codes = list(unlocked_codes)
        budget_pool = remaining_budget
        for _ in range(8):
            if budget_pool <= 1e-4 or not active_codes:
                break
            active_weight_sum = sum(base_weights[sc] for sc in active_codes)
            next_active: list[str] = []
            used_this_pass = 0.0
            for sc in active_codes:
                share_val = (
                    budget_pool * (base_weights[sc] / active_weight_sum)
                    if active_weight_sum > 0.0
                    else budget_pool / len(active_codes)
                )
                cap_cr = float(asks[sc]) if sc in asks else float("inf")
                headroom = max(0.0, cap_cr - raw_allocs[sc])
                if share_val >= headroom - 1e-6:
                    raw_allocs[sc] += headroom
                    used_this_pass += headroom
                else:
                    raw_allocs[sc] += share_val
                    used_this_pass += share_val
                    next_active.append(sc)
            budget_pool = max(0.0, budget_pool - used_this_pass)
            if len(next_active) == len(active_codes):
                break
            active_codes = next_active

        # Strictly ensure total <= target_budget if custom locks or rounding overshoot
        tot_cr = sum(raw_allocs.values())
        if tot_cr > target_budget and tot_cr > 0.0:
            scale = target_budget / tot_cr
            raw_allocs = {k: v * scale for k, v in raw_allocs.items()}

        names = dict(
            zip(st_df["state_code"].astype(str), st_df["state_name"].astype(str), strict=False)
        )
        sum_alloc = round(sum(round(raw_allocs[str(r.state_code)], 2) for r in st_df.itertuples(index=False)), 2)

        alloc_rows: list[dict[str, Any]] = []
        for r in st_df.itertuples(index=False):
            sc = str(r.state_code)
            alloc_cr = round(raw_allocs[sc], 2)
            raw_cr = max(1e-6, float(r.actual_spend_inr) / CRORE_TO_INR)
            ratio = min(2.5, alloc_cr / raw_cr) if raw_cr > 0 else 0.0
            added_kwh = round(float(r.added_served_kwh_day) * ratio, 1)
            alloc_rows.append(
                {
                    "state_code": sc,
                    "state_name": names.get(sc, sc),
                    "allocated_inr_cr": alloc_cr,
                    "share_pct": round((alloc_cr / max(1e-6, sum_alloc)) * 100.0, 1) if sum_alloc > 0 else 0.0,
                    "is_custom": sc in overrides,
                    "ask_inr_cr": round(asks[sc], 2) if sc in asks else None,
                    "demand_kwh_day": round(float(r.demand_kwh_day), 1),
                    "added_served_kwh_day": added_kwh,
                    "new_sites_est": int(round(int(getattr(r, "open_sites", 0)) * ratio)),
                }
            )
        alloc_rows.sort(key=lambda x: -x["allocated_inr_cr"])

        ratios = (
            (st_df["sigma_0_kwh_day"] + st_df["added_served_kwh_day"])
            / st_df["demand_kwh_day"].clip(lower=1.0)
        ).to_numpy(dtype=float)
        f_rep = fairness_report(
            ratios,
            weights=st_df["demand_kwh_day"].to_numpy(dtype=float),
            epsilon=self.svc.cfg.policy.atkinson_epsilon,
        )
        caps_ok = all(
            r["is_custom"] or r["ask_inr_cr"] is None or r["allocated_inr_cr"] <= float(r["ask_inr_cr"]) + 0.05
            for r in alloc_rows
        )
        return {
            "total_budget_inr_cr": round(target_budget, 2),
            "allocated_total_inr_cr": sum_alloc,
            "alpha": float(alpha),
            "target_year": max(2026, int(target_year)),
            "scenario": scenario,
            "funded_states": sum(1 for r in alloc_rows if r["allocated_inr_cr"] > 0.0),
            "total_added_kwh_day": round(sum(r["added_served_kwh_day"] for r in alloc_rows), 1),
            "gini_service_ratio": round(float(f_rep["gini"]), 4),
            "atkinson_service_ratio": round(float(f_rep["atkinson"]), 4),
            "invariants": {
                "sum_le_budget": sum_alloc <= target_budget + 0.05,
                "each_le_ask": caps_ok,
                "all_nonnegative": all(r["allocated_inr_cr"] >= 0.0 for r in alloc_rows),
            },
            "state_allocations": alloc_rows,
        }

    def _get_real_candidates_df(self) -> pd.DataFrame:
        with self._lock:
            if self._candidates_df is None:
                self._candidates_df = build_or_load_real_candidates(
                    self.svc.cfg, root_dir=self.svc.root_dir
                )
            return self._candidates_df

    def _state_ranked_plan_options_v2(
        self,
        *,
        sc: str,
        d_df: pd.DataFrame,
        allocated_inr_cr: float,
        yr: int,
        scenario: str,
    ) -> dict[str, Any] | None:
        """Build `state_ranked_plan_options` directly from RecSys v2 DB tables + optimizer_v2."""
        if not os.getenv("DATABASE_URL"):
            return None
        try:
            from evplan.config.loader import load_config
            from evplan.recsys.optimizer_v2 import estimate_station_financials, run_state_placement_v2
            from evplan.recsys.proposal_v2 import build_zero_disparity_proposal
            from evplan.recsys.schemas import load_recsys_policy
        except Exception:
            return None

        has_alloc = float(allocated_inr_cr) > 0.01
        query_yr = 2030 if int(yr) >= 2030 else 2027
        scen_str = str(scenario or "base").lower()

        prop_key = (sc, query_yr, scen_str)
        with self._lock:
            prop_res = self._v2_proposal_cache.get(prop_key)
        if prop_res is None:
            try:
                prop_res = build_zero_disparity_proposal(
                    sc, horizon_year=query_yr, scenario=scen_str
                )
            except Exception:
                return None
            if not prop_res.proposed_sites and not prop_res.candidate_pool:
                return None
            with self._lock:
                self._v2_proposal_cache[prop_key] = prop_res

        opt_res = None
        if has_alloc:
            budget_key = (sc, round(float(allocated_inr_cr), 2), query_yr, scen_str)
            with self._lock:
                opt_res = self._v2_opt_cache.get(budget_key)
            if opt_res is None:
                try:
                    opt_res = run_state_placement_v2(
                        sc,
                        float(allocated_inr_cr) * CRORE_TO_INR,
                        horizon_year=query_yr,
                        scenario=scen_str,
                        persist=True,
                    )
                except Exception:
                    return None
                with self._lock:
                    self._v2_opt_cache[budget_key] = opt_res

        code_by_dist = {
            _norm_key(r["district_name"]): str(r["district_code"])
            for r in d_df.to_dict(orient="records")
        }
        ex_by_dist = {
            _norm_key(r["district_name"]): int(r.get("existing_chargers", 0))
            for r in d_df.to_dict(orient="records")
        }

        cfg = load_config()
        policy = load_recsys_policy()
        all_sites: list[dict[str, Any]] = []
        used_site_ids: set[str] = set()

        def _site_dict_from_rec(
            s: Any,
            *,
            is_open: bool,
            site_role: str,
            stage_label: str,
        ) -> dict[str, Any]:
            dnk = _norm_key(s.district)
            dcode = code_by_dist.get(dnk, f"{sc}::{s.district}")
            spend_inr = float(s.total_cost_inr)
            spend_lakh = round(spend_inr / 100000.0, 2)
            dem_served = round(float(s.demand_served), 1)
            eff = round(dem_served / max(0.1, spend_lakh), 2)
            gt_num = 1 if "SPARE_KW" in str(s.grid_tier).upper() else 0
            tot_u = sum(int(v) for v in s.charger_mix.values())
            return {
                "site_idx": len(all_sites),
                "site_id": str(s.site_id),
                "site_name": str(s.poi_name),
                "city_id": dcode,
                "district_name": str(s.district),
                "state_code": sc,
                "is_open": bool(is_open),
                "is_needed_for_full_gap": bool(is_open or site_role == "proposed"),
                "site_role": site_role,
                "recommendation_stage": stage_label,
                "lat": float(s.lat),
                "lon": float(s.lon),
                "parcel_type": str(s.poi_type),
                "grid_tier": gt_num,
                "grid_tier_label": str(s.grid_tier),
                "grid_dist_m": round(float(s.grid_upgrade_cost_inr) / 500.0, 1) if gt_num == 0 else 250.0,
                "spare_kw": 90.0 if gt_num == 1 else 25.0,
                "pop_density_km2": round(float(s.score_components.get("population_nightlights", 0.5)) * 4500.0, 1),
                "ntl_radiance": round(float(s.score_components.get("population_nightlights", 0.3)) * 22.0, 2),
                "nearest_toll_daily_pcu": round(float(s.score_components.get("traffic_corridor", 0.2)) * 8500.0, 1),
                "charger_mix": dict(s.charger_mix),
                "total_units": int(tot_u),
                "kw_total": float(s.kw_total),
                "spend_inr": round(spend_inr, 2),
                "spend_lakh": spend_lakh,
                "marginal_sigma_kwh": dem_served,
                "efficiency_kwh_per_lakh": eff,
                "score": float(s.score),
                "confidence": str(s.confidence),
                "needs_manual_check": bool(s.needs_manual_check),
                "policy_gap_closed": float(s.policy_gap_closed),
                "nearest_existing_m": round(float(s.nearest_existing_m), 1),
                "reason_codes": list(s.reason_codes),
                "priority_rank": int(s.rank),
                "state_priority_rank": int(s.rank),
            }

        if has_alloc and opt_res is not None:
            for s in opt_res.sites:
                used_site_ids.add(str(s.site_id))
                stage_lbl = (
                    "compliance"
                    if any("Closes" in rc for rc in (s.reason_codes or []))
                    else "efficiency"
                )
                all_sites.append(
                    _site_dict_from_rec(
                        s,
                        is_open=True,
                        site_role="recommended",
                        stage_label=stage_lbl,
                    )
                )
        else:
            for s in prop_res.proposed_sites:
                used_site_ids.add(str(s.site_id))
                all_sites.append(
                    _site_dict_from_rec(
                        s,
                        is_open=False,
                        site_role="proposed",
                        stage_label="proposal",
                    )
                )

        # Append spatially thinned, H3-diverse eligible candidates (non-overlapping)
        reserve_mix = dict(policy.optimizer_v2.urban_compliance_mix)
        for rec in prop_res.candidate_pool:
            cid = str(rec["candidate_id"])
            if cid in used_site_ids:
                continue
            used_site_ids.add(cid)
            dname = str(rec.get("district") or "Unknown")
            dcode = code_by_dist.get(_norm_key(dname), str(rec.get("district_id") or f"{sc}::{dname}"))
            reg_t = str(rec.get("region_type") or "urban")
            kw_t, g_tier, _, tot_c = estimate_station_financials(
                poi_type=str(rec["poi_type"]),
                region_type=reg_t,
                grid_dist_m=float(rec.get("grid_dist_m") or 2500.0),
                spare_kw=float(rec.get("spare_kw") or 0.0),
                region_multiplier=float(rec.get("region_multiplier") or 1.0),
                charger_mix=reserve_mix,
                cfg=cfg,
                policy=policy,
            )
            spend_lakh = round(tot_c / 100000.0, 2)
            kwh_est = round(
                kw_t
                * float(policy.supply_conventions.kwh_per_kw_day_factor)
                * float(policy.supply_conventions.station_uptime_default)
                * 0.55,
                1,
            )
            raw_rc = rec.get("reason_codes") or []
            if isinstance(raw_rc, str):
                raw_rc = json.loads(raw_rc)
            all_sites.append(
                {
                    "site_idx": len(all_sites),
                    "site_id": cid,
                    "site_name": str(rec.get("poi_name") or rec["poi_type"]),
                    "city_id": dcode,
                    "district_name": dname,
                    "state_code": sc,
                    "is_open": False,
                    "is_needed_for_full_gap": False,
                    "site_role": "candidate",
                    "recommendation_stage": "candidate",
                    "lat": float(rec["lat"]),
                    "lon": float(rec["lon"]),
                    "parcel_type": str(rec["poi_type"]),
                    "grid_tier": 1 if "SPARE_KW" in str(g_tier) else 0,
                    "grid_tier_label": str(g_tier),
                    "grid_dist_m": round(float(rec.get("grid_dist_m") or 2500.0), 1),
                    "spare_kw": round(float(rec.get("spare_kw") or 0.0), 1),
                    "pop_density_km2": round(float(rec.get("pop_density") or 0.0), 1),
                    "ntl_radiance": round(float(rec.get("nightlights") or 0.0), 2),
                    "nearest_toll_daily_pcu": round(float(rec.get("traffic_proxy") or 0.0), 1),
                    "charger_mix": dict(reserve_mix),
                    "total_units": sum(int(v) for v in reserve_mix.values()),
                    "kw_total": kw_t,
                    "spend_inr": round(tot_c, 2),
                    "spend_lakh": spend_lakh,
                    "marginal_sigma_kwh": kwh_est,
                    "efficiency_kwh_per_lakh": round(kwh_est / max(0.1, spend_lakh), 2),
                    "score": round(float(rec.get("score") or 0.5), 4),
                    "confidence": "A" if float(rec.get("score") or 0.0) >= 0.65 else "B",
                    "needs_manual_check": bool(rec.get("needs_manual_check", False)),
                    "policy_gap_closed": 0.0,
                    "nearest_existing_m": round(float(rec.get("dist_to_existing_station_m") or 0.0), 1),
                    "reason_codes": [str(x) for x in raw_rc][:3],
                    "priority_rank": 0,
                    "state_priority_rank": 0,
                }
            )

        for idx, s in enumerate(all_sites, start=1):
            s["state_priority_rank"] = idx
            s["priority_rank"] = idx

        # Per-district summary combining 100%-disparity proposal need + funded v2 selection
        by_dist_sites: dict[str, list[dict[str, Any]]] = {}
        for s in all_sites:
            by_dist_sites.setdefault(_norm_key(s["district_name"]), []).append(s)

        ranked_districts: list[dict[str, Any]] = []
        for dm in prop_res.districts:
            dnk = _norm_key(dm.district_name)
            dcode = code_by_dist.get(dnk, dm.district_id)
            open_list = [s for s in by_dist_sites.get(dnk, []) if s["is_open"]]
            ranked_districts.append(
                {
                    "city_id": dcode,
                    "district_name": dm.district_name,
                    "spend_inr_cr": round(sum(float(s["spend_inr"]) for s in open_list) / CRORE_TO_INR, 2),
                    "open_sites": len(open_list),
                    "proposed_sites": dm.proposed_sites,
                    "new_units": sum(int(s["total_units"]) for s in open_list),
                    "added_kwh_day": round(sum(float(s["marginal_sigma_kwh"]) for s in open_list), 1),
                    "existing_stations": ex_by_dist.get(dnk, dm.existing_stations),
                    "needed_ac_units": dm.needed_ac_units,
                    "needed_dc_units": dm.needed_dc_units,
                    "full_need_cr": dm.full_need_inr_cr,
                }
            )
        ranked_districts.sort(key=lambda x: (-float(x["spend_inr_cr"]), -float(x["full_need_cr"])))

        open_all = [s for s in all_sites if s["is_open"]]
        return {
            "plan_id": opt_res.run_id if opt_res else f"ux_prop_v2_{sc}_{query_yr}",
            "engine_version": "recsys_v2",
            "state_code": sc,
            "allocated_inr_cr": round(float(allocated_inr_cr), 2),
            "has_allocation": has_alloc,
            "full_need_ac_units": prop_res.total_ac_units,
            "full_need_dc_units": prop_res.total_dc_units,
            "full_need_inr_cr": prop_res.total_need_inr_cr,
            "proposed_sites_count": len(prop_res.proposed_sites),
            "policy_gaps_total": prop_res.policy_gaps_total,
            "policy_gaps_closed": sum(1 for s in open_all if float(s.get("policy_gap_closed", 0.0)) >= 0.5)
            if has_alloc
            else prop_res.policy_gaps_closed,
            "funded_sites_count": len(open_all),
            "funded_spend_inr_cr": round(sum(float(s["spend_inr"]) for s in open_all) / CRORE_TO_INR, 2),
            "ranked_districts": ranked_districts,
            "ranked_sites": all_sites,
        }

    def state_ranked_plan_options(
        self,
        *,
        state_code: str,
        allocated_inr_cr: float,
        target_year: int = 2026,
        scenario: str = "base",
    ) -> dict[str, Any]:
        """Return all-district zero-disparity charger needs & Central-budget-filtered top sites."""
        sc = self.canonical_state_code(state_code)
        yr = max(2026, int(target_year))
        d_df = self._compute_district_metrics_df(sc, yr, scenario)
        v2_res = self._state_ranked_plan_options_v2(
            sc=sc,
            d_df=d_df,
            allocated_inr_cr=allocated_inr_cr,
            yr=yr,
            scenario=scenario,
        )
        if v2_res is not None:
            return v2_res

        cands_all = self._get_real_candidates_df()
        cands_st = (
            cands_all[cands_all["state_code"].astype(str) == sc].copy()
            if not cands_all.empty
            else pd.DataFrame()
        )
        if not cands_st.empty:
            cands_st["dist_nk"] = cands_st["district_name"].astype(str).map(_norm_key)

        adm = self.svc.bundle.admin_boundaries
        dist_geom_by_code: dict[str, Any] = {}
        if not adm.empty:
            sub_adm = adm[(adm.get("level", "") == "district") & (adm.get("parent_code", "") == sc)]
            for ar in sub_adm.itertuples(index=False):
                dist_geom_by_code[str(ar.code)] = ar.geometry

        ac_unit_inr, dc_unit_inr, cap_ac, cap_dc = self._cost_benchmarks()

        all_sites: list[dict[str, Any]] = []
        full_need_ac = 0
        full_need_dc = 0
        full_need_cr = 0.0

        dist_meta_rows: list[dict[str, Any]] = []
        for d in d_df.to_dict(orient="records"):
            dcode = str(d["district_code"])
            dname = str(d["district_name"])
            dnk = _norm_key(dname)
            need_ac = int(d.get("needed_ac_units", 0))
            need_dc = int(d.get("needed_dc_units", 0))
            need_cr = float(d.get("cost_to_close_inr_cr", 0.0))
            unmet_kwh = float(d.get("unmet_kwh_day", 0.0))
            ex_cnt = int(d.get("existing_chargers", 0))

            full_need_ac += need_ac
            full_need_dc += need_dc
            full_need_cr += need_cr
            dist_meta_rows.append(
                {
                    "district_code": dcode,
                    "district_name": dname,
                    "needed_ac_units": need_ac,
                    "needed_dc_units": need_dc,
                    "full_need_cr": round(need_cr, 2),
                    "existing_stations": ex_cnt,
                }
            )

            sub_c = (
                cands_st[
                    (cands_st["district_code"].astype(str) == dcode)
                    | (cands_st["dist_nk"] == dnk)
                ].copy()
                if not cands_st.empty
                else pd.DataFrame()
            )
            if sub_c.empty and (need_ac + need_dc) > 0:
                geom = dist_geom_by_code.get(dcode)
                if geom is not None:
                    rp = geom.representative_point()
                    sub_c = pd.DataFrame(
                        [
                            {
                                "site_id": f"{sc}::{dcode}::HUB01",
                                "site_name": f"{dname} Central EV Hub",
                                "parcel_type": "municipal",
                                "lat": float(rp.y),
                                "lon": float(rp.x),
                                "grid_dist_m": 650.0,
                                "grid_known": 1,
                                "nearest_toll_daily_pcu": 3500.0,
                                "pop_density_km2": float(d.get("evs", 500)) * 2.5,
                                "ntl_radiance": 8.0,
                                "spare_kw": 250.0,
                            }
                        ]
                    )

            if sub_c.empty:
                continue

            # Score real candidates cleanly within this district
            scores: list[float] = []
            for cr in sub_c.itertuples(index=False):
                toll = float(getattr(cr, "nearest_toll_daily_pcu", 0.0) or 0.0)
                pop = float(getattr(cr, "pop_density_km2", 0.0) or 0.0)
                ntl = float(getattr(cr, "ntl_radiance", 0.0) or 0.0)
                gdist = float(getattr(cr, "grid_dist_m", 5000.0) or 5000.0)
                sc_val = (
                    0.35 * min(1.0, toll / 10000.0)
                    + 0.35 * min(1.0, math.log1p(max(0.0, pop)) / 10.5)
                    + 0.15 * min(1.0, ntl / 25.0)
                    + 0.15 * max(0.0, 1.0 - gdist / 12000.0)
                )
                scores.append(max(0.05, sc_val))
            sub_c["_suit_score"] = scores
            sub_c = sub_c.sort_values("_suit_score", ascending=False).reset_index(drop=True)

            total_req_units = need_ac + need_dc
            n_cands = len(sub_c)
            if total_req_units > 0:
                n_rec = min(n_cands, max(2 if n_cands >= 2 else 1, min(10, math.ceil(total_req_units / 14))))
            else:
                n_rec = 0

            # Distribute district's 100%-gap AC & DC chargers proportionally across the n_rec sites
            rec_scores = sub_c.iloc[:n_rec]["_suit_score"].to_numpy(dtype=float) if n_rec > 0 else np.array([])
            w_sum = float(rec_scores.sum()) if len(rec_scores) > 0 else 1.0

            ac_allocs = [0] * n_rec
            dc_allocs = [0] * n_rec
            if n_rec > 0:
                rem_ac = need_ac
                rem_dc = need_dc
                for i in range(n_rec):
                    share = float(rec_scores[i]) / w_sum
                    a_i = int(math.floor(need_ac * share)) if i < n_rec - 1 else rem_ac
                    d_i = int(math.floor(need_dc * share)) if i < n_rec - 1 else rem_dc
                    a_i = min(rem_ac, max(0, a_i))
                    d_i = min(rem_dc, max(0, d_i))
                    if i == 0 and total_req_units > 0 and (a_i + d_i) == 0:
                        if rem_ac > 0:
                            a_i = 1
                        elif rem_dc > 0:
                            d_i = 1
                    ac_allocs[i] = a_i
                    dc_allocs[i] = d_i
                    rem_ac -= a_i
                    rem_dc -= d_i

            for idx_row, cr in enumerate(sub_c.itertuples(index=False)):
                is_needed = idx_row < n_rec and (ac_allocs[idx_row] + dc_allocs[idx_row]) > 0
                if is_needed:
                    s_ac = ac_allocs[idx_row]
                    s_dc = dc_allocs[idx_row]
                else:
                    # Reserve option starter sizing
                    s_ac = 4
                    s_dc = 1 if float(getattr(cr, "spare_kw", 45.0) or 45.0) >= 60.0 else 0

                hw_inr = float(s_ac) * ac_unit_inr + float(s_dc) * dc_unit_inr
                spend_inr = round(hw_inr * 1.22, 2)
                spend_lakh = round(spend_inr / 100000.0, 2)
                raw_cap_kwh = float(s_ac) * cap_ac + float(s_dc) * cap_dc
                suit = float(getattr(cr, "_suit_score", 0.5))
                # High-demand sites in deficit zones serve higher marginal kWh per rupee
                demand_boost = 0.85 + 0.45 * suit + (0.20 if unmet_kwh > 25000.0 else 0.0)
                marginal_kwh = round(raw_cap_kwh * demand_boost, 1)
                eff_kwh_per_lakh = round(marginal_kwh / max(0.1, spend_lakh), 2)

                mix: dict[str, int] = {}
                if s_ac > 0:
                    mix["AC_7_4"] = int(s_ac)
                if s_dc > 0:
                    mix["DC_60"] = int(s_dc)

                all_sites.append(
                    {
                        "site_idx": len(all_sites),
                        "site_id": str(cr.site_id),
                        "site_name": str(cr.site_name),
                        "city_id": dcode,
                        "district_name": dname,
                        "state_code": sc,
                        "is_open": bool(is_needed),
                        "is_needed_for_full_gap": bool(is_needed),
                        "lat": float(cr.lat),
                        "lon": float(cr.lon),
                        "parcel_type": str(getattr(cr, "parcel_type", "fuel_pump")),
                        "grid_tier": 1 if int(getattr(cr, "grid_known", 0) or 0) > 0 else 0,
                        "grid_dist_m": round(float(getattr(cr, "grid_dist_m", 2500.0) or 2500.0), 1),
                        "spare_kw": round(float(getattr(cr, "spare_kw", 45.0) or 45.0), 1),
                        "pop_density_km2": round(float(getattr(cr, "pop_density_km2", 0.0) or 0.0), 1),
                        "ntl_radiance": round(float(getattr(cr, "ntl_radiance", 0.0) or 0.0), 2),
                        "nearest_toll_daily_pcu": round(
                            float(getattr(cr, "nearest_toll_daily_pcu", 0.0) or 0.0), 1
                        ),
                        "charger_mix": mix,
                        "total_units": int(s_ac + s_dc),
                        "spend_inr": spend_inr,
                        "spend_lakh": spend_lakh,
                        "marginal_sigma_kwh": marginal_kwh,
                        "efficiency_kwh_per_lakh": eff_kwh_per_lakh,
                        "priority_rank": 0,
                        "state_priority_rank": 0,
                    }
                )

        # Rank all sites globally by efficiency & yield
        all_sites.sort(
            key=lambda s: (
                not s["is_needed_for_full_gap"],
                -float(s["efficiency_kwh_per_lakh"]),
                -float(s["marginal_sigma_kwh"]),
            )
        )
        for idx, s in enumerate(all_sites, start=1):
            s["priority_rank"] = idx
            s["state_priority_rank"] = idx

        # Strictly select ONLY top sites fitting allocated_inr_cr when Central allocation exists
        has_alloc = float(allocated_inr_cr) > 0.0
        funded_spend_inr = 0.0
        if has_alloc:
            budget_inr = float(allocated_inr_cr) * CRORE_TO_INR
            for s in all_sites:
                if not s["is_needed_for_full_gap"]:
                    s["is_open"] = False
                    continue
                if funded_spend_inr + float(s["spend_inr"]) <= budget_inr + 1.0:
                    s["is_open"] = True
                    funded_spend_inr += float(s["spend_inr"])
                else:
                    s["is_open"] = False
            # If budget remains, greedily include smaller remaining needed sites that fit
            if funded_spend_inr < budget_inr:
                for s in all_sites:
                    if s["is_open"]:
                        continue
                    if funded_spend_inr + float(s["spend_inr"]) <= budget_inr + 1.0:
                        s["is_open"] = True
                        funded_spend_inr += float(s["spend_inr"])

        # Aggregate per-district funded/recommended summary cleanly across ALL state districts
        by_dist_sites: dict[str, list[dict[str, Any]]] = {}
        for s in all_sites:
            by_dist_sites.setdefault(str(s["city_id"]), []).append(s)

        ranked_districts: list[dict[str, Any]] = []
        for dm in dist_meta_rows:
            dc = dm["district_code"]
            open_list = [s for s in by_dist_sites.get(dc, []) if s["is_open"]]
            ranked_districts.append(
                {
                    "city_id": dc,
                    "district_name": dm["district_name"],
                    "spend_inr_cr": round(sum(float(s["spend_inr"]) for s in open_list) / CRORE_TO_INR, 2),
                    "open_sites": len(open_list),
                    "new_units": sum(int(s["total_units"]) for s in open_list),
                    "added_kwh_day": round(sum(float(s["marginal_sigma_kwh"]) for s in open_list), 1),
                    "existing_stations": dm["existing_stations"],
                    "needed_ac_units": dm["needed_ac_units"],
                    "needed_dc_units": dm["needed_dc_units"],
                    "full_need_cr": dm["full_need_cr"],
                }
            )
        ranked_districts.sort(key=lambda x: (-float(x["spend_inr_cr"]), -float(x["full_need_cr"])))

        open_all = [s for s in all_sites if s["is_open"]]
        return {
            "plan_id": f"ux_full_{sc}_{yr}",
            "state_code": sc,
            "allocated_inr_cr": round(float(allocated_inr_cr), 2),
            "has_allocation": has_alloc,
            "full_need_ac_units": int(full_need_ac),
            "full_need_dc_units": int(full_need_dc),
            "full_need_inr_cr": round(full_need_cr, 2),
            "funded_sites_count": len(open_all),
            "funded_spend_inr_cr": round(sum(float(s["spend_inr"]) for s in open_all) / CRORE_TO_INR, 2),
            "ranked_districts": ranked_districts,
            "ranked_sites": all_sites,
        }

    def check_site_override(
        self,
        *,
        state_code: str,
        city_id: str,
        district_name: str,
        original_site_id: str,
        new_lat: float,
        new_lon: float,
        orig_lat: float,
        orig_lon: float,
        orig_marginal_kwh: float,
    ) -> dict[str, Any]:
        """Evaluate replacement pin: inside-district check, road snap, spacing, & Δ demand impact."""
        pt = Point(float(new_lon), float(new_lat))
        sc = self.canonical_state_code(state_code)
        adm = self.svc.bundle.admin_boundaries
        dist_poly = None
        if not adm.empty:
            sub = adm[(adm.get("level", "") == "district") & (adm.get("parent_code", "") == sc)]
            matches = sub[sub["name"].map(_norm_key) == _norm_key(district_name)]
            if not matches.empty:
                dist_poly = matches.iloc[0].geometry
            elif not sub.empty:
                st_sub = adm[(adm.get("level", "") == "state") & (adm.get("code", "") == sc)]
                if not st_sub.empty:
                    dist_poly = st_sub.iloc[0].geometry

        within_district = bool(dist_poly.contains(pt)) if dist_poly is not None else True

        # Snap-to-road distance from highways GeoJSON (scan all features accurately)
        snap_m = 450.0
        try:
            hw = self.svc.highways_geojson()
            cos_lat = max(0.2, math.cos(math.radians(float(new_lat))))
            best_m = float("inf")
            for feat in hw.get("features", []):
                geom = feat.get("geometry") or {}
                gtype = geom.get("type", "")
                coords = geom.get("coordinates") or []
                if not coords:
                    continue
                lines = [coords] if gtype == "LineString" else coords if gtype == "MultiLineString" else []
                for line_pts in lines:
                    if not line_pts:
                        continue
                    for c in line_pts:
                        dlon_m = (float(c[0]) - float(new_lon)) * 111320.0 * cos_lat
                        dlat_m = (float(c[1]) - float(new_lat)) * 111320.0
                        dm = math.hypot(dlon_m, dlat_m)
                        if dm < best_m:
                            best_m = dm
            if best_m < float("inf"):
                snap_m = round(best_m, 1)
        except Exception:
            snap_m = 320.0

        # Min spacing to existing public chargers in state
        st_df = self._get_classified_stations()
        st_sub = st_df[st_df["state_code"].astype(str) == sc]
        min_spacing_m = 2500.0
        if not st_sub.empty:
            dlat = (st_sub["lat"].to_numpy(dtype=float) - float(new_lat)) * 111320.0
            dlon = (
                (st_sub["lon"].to_numpy(dtype=float) - float(new_lon))
                * 111320.0
                * math.cos(math.radians(float(new_lat)))
            )
            dists = np.hypot(dlat, dlon)
            if len(dists) > 0:
                min_spacing_m = round(float(np.min(dists)), 1)

        # Impact vs original computed from spatial displacement & road/spacing penalties
        shift_km = math.hypot(
            (float(new_lat) - float(orig_lat)) * 111.32,
            (float(new_lon) - float(orig_lon)) * 111.32 * math.cos(math.radians(float(orig_lat))),
        )
        road_factor = 1.0 if snap_m <= 600.0 else max(0.72, 1.0 - (snap_m - 600.0) / 5000.0)
        spacing_bonus = 1.04 if min_spacing_m >= 500.0 else 0.90
        dist_factor = math.exp(-shift_km / 18.0)
        district_factor = 1.0 if within_district else 0.65

        base_kwh = max(
            10.0,
            float(orig_marginal_kwh) if (orig_marginal_kwh is not None and orig_marginal_kwh > 0) else 120.0,
        )
        new_est_kwh = base_kwh * road_factor * spacing_bonus * dist_factor * district_factor
        delta_served_kwh = round(new_est_kwh - base_kwh, 1)
        delta_coverage_pct = round((delta_served_kwh / max(1.0, base_kwh)) * 100.0 * 0.18, 2)

        return {
            "original_site_id": original_site_id,
            "state_code": sc,
            "city_id": city_id,
            "district_name": district_name,
            "new_lat": round(float(new_lat), 6),
            "new_lon": round(float(new_lon), 6),
            "shift_km": round(shift_km, 2),
            "within_district": within_district,
            "snap_to_road_m": snap_m,
            "min_spacing_m": min_spacing_m,
            "estimated_served_kwh": round(new_est_kwh, 1),
            "delta_served_kwh": delta_served_kwh,
            "delta_coverage_pct": delta_coverage_pct,
            "checks_passed": within_district and min_spacing_m >= 150.0,
        }
