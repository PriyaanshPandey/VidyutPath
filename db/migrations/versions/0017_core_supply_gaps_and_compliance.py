"""Create core.gap_hex, core.policy_gaps, and core.policy_compliance_scorecard for Phase 3.

Revision ID: 0017_core_supply_gaps_and_compliance
Revises: 0016_core_demand_surface
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0017_core_supply_compliance"
down_revision: str | Sequence[str] | None = "0016_core_demand_surface"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.gap_hex (
            h3_r8 TEXT NOT NULL,
            state_id TEXT REFERENCES core.states(state_id),
            state TEXT NOT NULL,
            district_id TEXT NOT NULL REFERENCES core.districts(district_id),
            district TEXT NOT NULL,
            horizon_year INTEGER NOT NULL,
            geom geometry(Point, 4326) NOT NULL,
            demand DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            accessibility DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            access_2w_3w DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            access_4w DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            access_highway DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            gap_score DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            rank_in_district INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (h3_r8, district_id, horizon_year)
        );

        CREATE INDEX IF NOT EXISTS ix_core_gap_hex_geom
            ON core.gap_hex USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_core_gap_hex_lookup
            ON core.gap_hex (state_id, district_id, horizon_year);
        CREATE INDEX IF NOT EXISTS ix_core_gap_hex_rank
            ON core.gap_hex (district_id, horizon_year, rank_in_district);

        CREATE TABLE IF NOT EXISTS core.policy_gaps (
            gap_id TEXT PRIMARY KEY,
            type TEXT NOT NULL CHECK (type IN ('urban_grid', 'highway_spacing', 'hdv_spacing')),
            state_id TEXT REFERENCES core.states(state_id),
            state TEXT NOT NULL,
            geom geometry(Geometry, 4326) NOT NULL,
            length_or_area DOUBLE PRECISION NOT NULL,
            severity DOUBLE PRECISION NOT NULL,
            corridor_ref TEXT,
            road_side TEXT,
            details JSONB NOT NULL DEFAULT '{}'::jsonb
        );

        CREATE INDEX IF NOT EXISTS ix_core_policy_gaps_geom
            ON core.policy_gaps USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_core_policy_gaps_type_state
            ON core.policy_gaps (type, state_id);

        CREATE TABLE IF NOT EXISTS core.policy_compliance_scorecard (
            state_id TEXT PRIMARY KEY REFERENCES core.states(state_id),
            state TEXT NOT NULL,
            urban_grid_km DOUBLE PRECISION NOT NULL,
            highway_spacing_km DOUBLE PRECISION NOT NULL,
            hdv_fast_spacing_km DOUBLE PRECISION NOT NULL,
            urban_cells_total INTEGER NOT NULL DEFAULT 0,
            urban_cells_covered INTEGER NOT NULL DEFAULT 0,
            urban_grid_pct_covered DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            highway_km_total DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            highway_km_non_compliant DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            hdv_km_non_compliant DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            urban_gap_count INTEGER NOT NULL DEFAULT 0,
            highway_gap_count INTEGER NOT NULL DEFAULT 0,
            hdv_gap_count INTEGER NOT NULL DEFAULT 0
        );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS core.policy_compliance_scorecard;
        DROP TABLE IF EXISTS core.policy_gaps;
        DROP TABLE IF EXISTS core.gap_hex;
        """
    )