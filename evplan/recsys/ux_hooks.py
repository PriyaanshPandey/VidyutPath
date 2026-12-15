"""Non-intrusive integration hooks connecting `ux_service` MHI allocations & nodal completion to RecSys v2."""

from __future__ import annotations

import json
import os
import threading
from typing import Any

from sqlalchemy import text
from sqlmodel import Session, select

from db.connection import get_engine
from evplan.recsys.optimizer_v2 import run_state_placement_v2
from evplan.recsys.service_helpers import invalidate_supply_cache, resolve_state_key
from pipeline.dedupe.chargers import deterministic_station_id
from pipeline.transform.chargers import canonicalise_operator
from ux_service.db import Notification, SiteTracking

NODAL_CANONICAL_OPERATOR = "URJA-X Nodal Deployment"
CRORE_INR = 10_000_000.0


def push_v2_shortlist_to_ux_state_dashboard(
    *,
    ux_engine: Any,
    state_code: str,
    allocated_inr_cr: float,
    horizon_year: int = 2030,
    scenario: str = "base",
) -> str | None:
    """Run RecSys v2 for a funded state allocation and push shortlist to UX `SiteTracking` & `Notification`."""
    if not os.getenv("DATABASE_URL") or allocated_inr_cr <= 0.0:
        return None
    pg_eng = get_engine()
    res = run_state_placement_v2(
        state_code,
        float(allocated_inr_cr) * CRORE_INR,
        horizon_year=2030 if horizon_year >= 2030 else 2027,
        scenario=scenario,
        persist=True,
        engine=pg_eng,
    )
    with Session(ux_engine) as session:
        for s in res.sites:
            tr_id = f"V2::{res.run_id}::{s.site_id}"
            existing = session.exec(
                select(SiteTracking).where(SiteTracking.site_id == tr_id)
            ).first()
            if existing is None:
                session.add(
                    SiteTracking(
                        site_id=tr_id,
                        state_code=state_code,
                        city_id=f"{state_code}::{s.district}",
                        district_name=s.district,
                        site_name=s.poi_name,
                        lat=float(s.lat),
                        lon=float(s.lon),
                        charger_mix_json=json.dumps(s.charger_mix),
                        cost_inr=float(s.total_cost_inr),
                        marginal_kwh=float(s.demand_served),
                        status="Planned",
                        notes=f"RecSys v2 Run {res.run_id} (Tier {s.grid_tier}, Confidence {s.confidence})",
                        updated_by="recsys_v2",
                    )
                )
        session.add(
            Notification(
                recipient_role="STATE_OFFICER",
                recipient_state=state_code,
                title=f"RecSys v2 Shortlist Ready ({len(res.sites)} Sites)",
                message=f"Run {res.run_id}: ₹{res.total_spend_inr / CRORE_INR:.2f} Cr planned across {res.state_name}.",
                entity_type="recommend_run",
                entity_id=res.run_id,
            )
        )
        session.commit()
    return res.run_id


def dispatch_v2_runs_for_allocations(
    *,
    ux_engine: Any,
    state_allocations: list[dict[str, Any]],
    horizon_year: int = 2030,
    scenario: str = "base",
) -> None:
    """Trigger background RecSys v2 runs for MHI-allocated states so UI response stays fast."""
    if not os.getenv("DATABASE_URL") or os.getenv("PYTEST_CURRENT_TEST"):
        return
    funded = [r for r in state_allocations if float(r.get("allocated_inr_cr", 0.0)) > 0.0]
    if not funded:
        return

    def _worker() -> None:
        for row in funded[:10]:
            try:
                push_v2_shortlist_to_ux_state_dashboard(
                    ux_engine=ux_engine,
                    state_code=str(row["state_code"]),
                    allocated_inr_cr=float(row["allocated_inr_cr"]),
                    horizon_year=horizon_year,
                    scenario=scenario,
                )
            except Exception:
                continue

    if len(funded) == 1:
        _worker()
    else:
        threading.Thread(target=_worker, daemon=True, name="recsys-v2-alloc-sync").start()


def sync_completed_ux_site_to_core_stations(
    *,
    state_code: str,
    site_name: str,
    lat: float,
    lon: float,
) -> str | None:
    """Persist UX-completed site into PG `core.stations` and invalidate cached state supply."""
    if not os.getenv("DATABASE_URL"):
        invalidate_supply_cache()
        return None
    pg_eng = get_engine()
    try:
        state_id, _, _ = resolve_state_key(state_code, engine=pg_eng)
    except Exception:
        invalidate_supply_cache()
        return None

    op_id, _ = canonicalise_operator(NODAL_CANONICAL_OPERATOR)
    station_id = deterministic_station_id(float(lat), float(lon), NODAL_CANONICAL_OPERATOR)
    with pg_eng.begin() as conn:
        conn.execute(
            text(
                """
                INSERT INTO core.operators (operator_id, name_canonical, ownership)
                VALUES (:op_id, :op_name, 'govt')
                ON CONFLICT (operator_id) DO NOTHING;
                """
            ),
            {"op_id": op_id, "op_name": NODAL_CANONICAL_OPERATOR},
        )
        dist_id = conn.execute(
            text(
                """
                SELECT district_id FROM core.districts
                WHERE state_id = :sid AND ST_Contains(geom, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326))
                LIMIT 1;
                """
            ),
            {"sid": state_id, "lon": float(lon), "lat": float(lat)},
        ).scalar_one_or_none()
        conn.execute(
            text(
                """
                INSERT INTO core.stations (
                    station_id, operator_id, name, state_id, district_id, geom,
                    source, status, first_seen, last_seen, missed_refreshes, geocode_quality
                )
                VALUES (
                    :station_id, :op_id, :sname, :state_id, :dist_id,
                    ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                    'nodal_officer', 'completed_new', now(), now(), 0, 'exact'
                )
                ON CONFLICT (station_id) DO UPDATE
                SET last_seen = now(),
                    status = CASE
                        WHEN core.stations.status = 'active' THEN 'active'
                        ELSE 'completed_new'
                    END;
                """
            ),
            {
                "station_id": station_id,
                "op_id": op_id,
                "sname": site_name or f"URJA-X Nodal Site {station_id[:8]}",
                "state_id": state_id,
                "dist_id": dist_id,
                "lon": float(lon),
                "lat": float(lat),
            },
        )
    invalidate_supply_cache(state_id)
    return station_id
