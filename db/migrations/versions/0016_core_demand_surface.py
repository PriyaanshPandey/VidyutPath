"""Create core.demand_hex and core.demand_corridor_seg for Phase 2 Demand Surface.

Revision ID: 0016_core_demand_surface
Revises: 0015_core_candidate_sites_v2
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0016_core_demand_surface"
down_revision: str | Sequence[str] | None = "0015_core_candidate_sites_v2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.demand_hex (
            h3_r8 TEXT NOT NULL,
            state_id TEXT REFERENCES core.states(state_id),
            state TEXT NOT NULL,
            district_id TEXT NOT NULL REFERENCES core.districts(district_id),
            district TEXT NOT NULL,
            horizon_year INTEGER NOT NULL,
            geom geometry(Point, 4326) NOT NULL,
            ev_demand_2w DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            ev_demand_3w DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            ev_demand_4w DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            ev_demand_bus_truck DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            demand_kwh_day DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            uncertainty_low DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            uncertainty_high DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            weight_share DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            PRIMARY KEY (h3_r8, district_id, horizon_year)
        );

        CREATE INDEX IF NOT EXISTS ix_core_demand_hex_geom
            ON core.demand_hex USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_core_demand_hex_lookup
            ON core.demand_hex (lower(state), lower(district), horizon_year);
        CREATE INDEX IF NOT EXISTS ix_core_demand_hex_ids
            ON core.demand_hex (state_id, district_id, horizon_year);

        CREATE TABLE IF NOT EXISTS core.demand_corridor_seg (
            corridor_id TEXT NOT NULL,
            seg_id TEXT NOT NULL,
            chainage_km DOUBLE PRECISION NOT NULL,
            geom geometry(LineString, 4326) NOT NULL,
            state_id TEXT REFERENCES core.states(state_id),
            state TEXT,
            district_id TEXT REFERENCES core.districts(district_id),
            district TEXT,
            road_class TEXT,
            pcu DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            ev_trips DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            kwh_day DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            uncertainty_low DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            uncertainty_high DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            horizon_year INTEGER NOT NULL,
            PRIMARY KEY (corridor_id, seg_id, horizon_year)
        );

        CREATE INDEX IF NOT EXISTS ix_core_demand_corridor_seg_geom
            ON core.demand_corridor_seg USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_core_demand_corridor_seg_lookup
            ON core.demand_corridor_seg (lower(state), lower(district), horizon_year);
        CREATE INDEX IF NOT EXISTS ix_core_demand_corridor_seg_corridor
            ON core.demand_corridor_seg (corridor_id, horizon_year, chainage_km);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS core.demand_corridor_seg;
        DROP TABLE IF EXISTS core.demand_hex;
        """
    )