"""Create core.candidate_sites_v2 for v2 Charger Site Recommendation Engine.

Revision ID: 0015_core_candidate_sites_v2
Revises: 0014_phase9_performance_indexes
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0015_core_candidate_sites_v2"
down_revision: str | Sequence[str] | None = "0014_phase9_performance_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.candidate_sites_v2 (
            candidate_id TEXT PRIMARY KEY,
            lat DOUBLE PRECISION NOT NULL,
            lon DOUBLE PRECISION NOT NULL,
            geom geometry(Point, 4326) NOT NULL,
            poi_type TEXT NOT NULL,
            poi_name TEXT,
            source TEXT NOT NULL,
            sources JSONB NOT NULL DEFAULT '[]'::jsonb,
            state_id TEXT REFERENCES core.states(state_id),
            state TEXT,
            district_id TEXT REFERENCES core.districts(district_id),
            district TEXT,
            h3_r8 TEXT NOT NULL,
            corridor_ref TEXT,
            road_side TEXT,
            chainage_km DOUBLE PRECISION,
            grid_dist_m DOUBLE PRECISION,
            spare_kw DOUBLE PRECISION,
            nearest_toll_km DOUBLE PRECISION,
            traffic_proxy DOUBLE PRECISION,
            pop_density DOUBLE PRECISION,
            nightlights DOUBLE PRECISION,
            road_class TEXT,
            dist_to_road_m DOUBLE PRECISION,
            dist_to_existing_station_m DOUBLE PRECISION,
            is_in_india BOOLEAN NOT NULL,
            is_near_road BOOLEAN NOT NULL,
            is_not_duplicate_of_station BOOLEAN NOT NULL,
            grid_reachable BOOLEAN NOT NULL,
            land_type_ok BOOLEAN NOT NULL,
            needs_manual_check BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );

        CREATE INDEX IF NOT EXISTS ix_core_candidate_sites_v2_geom
            ON core.candidate_sites_v2 USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_core_candidate_sites_v2_state_id
            ON core.candidate_sites_v2 (state_id);
        CREATE INDEX IF NOT EXISTS ix_core_candidate_sites_v2_district_id
            ON core.candidate_sites_v2 (district_id);
        CREATE INDEX IF NOT EXISTS ix_core_candidate_sites_v2_h3_r8
            ON core.candidate_sites_v2 (h3_r8);
        CREATE INDEX IF NOT EXISTS ix_core_candidate_sites_v2_poi_type
            ON core.candidate_sites_v2 (poi_type);
        CREATE INDEX IF NOT EXISTS ix_core_candidate_sites_v2_flags
            ON core.candidate_sites_v2 (
                is_in_india,
                is_near_road,
                is_not_duplicate_of_station,
                grid_reachable,
                land_type_ok
            );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS core.candidate_sites_v2;
        """
    )
