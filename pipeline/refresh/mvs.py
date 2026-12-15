"""Refresh planner materialized views in core.*."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from db.connection import get_engine


def refresh_planner_materialized_views(engine: Engine | None = None) -> dict[str, int]:
    """Execute core.refresh_planner_mvs() and return current row counts."""
    eng = engine or get_engine()
    with eng.begin() as conn:
        conn.execute(text("SELECT core.refresh_planner_mvs();"))
        cap_cnt = int(
            conn.execute(
                text("SELECT COUNT(*) FROM core.mv_station_capacity_by_district;")
            ).scalar_one()
        )
        ev_cnt = int(
            conn.execute(
                text("SELECT COUNT(*) FROM core.mv_ev_per_charger_by_district;")
            ).scalar_one()
        )
    return {
        "mv_station_capacity_by_district": cap_cnt,
        "mv_ev_per_charger_by_district": ev_cnt,
    }
