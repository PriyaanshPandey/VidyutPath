"""Add Phase 9 performance indexes, pre-simplified map geometries, and ANALYZE statistics.

Revision ID: 0014_phase9_performance_indexes
Revises: 0013_phase8_workflow_and_dprs
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0014_phase9_performance_indexes"
down_revision: str | Sequence[str] | None = "0013_phase8_workflow_and_dprs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        -- GIST index on ::geometry cast for /stations?bbox=... ST_MakeEnvelope spatial queries
        CREATE INDEX IF NOT EXISTS ix_core_stations_geom_geometry
            ON core.stations USING GIST ((geom::geometry));

        -- Composite index for status + state + deterministic pagination
        CREATE INDEX IF NOT EXISTS ix_core_stations_status_state_id
            ON core.stations (status, state_id, station_id);

        -- Functional indexes for case-insensitive state/district API filters
        CREATE INDEX IF NOT EXISTS ix_core_states_lower_name
            ON core.states (lower(name));
        CREATE INDEX IF NOT EXISTS ix_core_states_lower_code
            ON core.states (lower(code));
        CREATE INDEX IF NOT EXISTS ix_core_districts_lower_name
            ON core.districts (lower(name));

        -- Fast lookup for EV summary MV by district_name / state_name
        CREATE INDEX IF NOT EXISTS ix_mv_ev_lower_state_dist
            ON core.mv_ev_per_charger_by_district (lower(state_name), lower(district_name));

        -- Fast traffic LATERAL joins for /v1/map/traffic & enrich_candidates
        CREATE INDEX IF NOT EXISTS ix_core_toll_traffic_scope_month
            ON core.toll_traffic_monthly (plaza_id, data_scope, month DESC);
        CREATE INDEX IF NOT EXISTS ix_raw_ihmcl_full_source
            ON raw.ihmcl_traffic (plaza_name_source, id DESC)
            WHERE data_scope = 'FULL_TRAFFIC';
        CREATE INDEX IF NOT EXISTS ix_raw_ihmcl_full_report
            ON raw.ihmcl_traffic (plaza_name_report, id DESC)
            WHERE data_scope = 'FULL_TRAFFIC';

        -- Pre-simplified geometry columns for fast server-side GeoJSON map responses
        ALTER TABLE core.states
            ADD COLUMN IF NOT EXISTS geom_map geometry(Geometry, 4326);
        UPDATE core.states
            SET geom_map = ST_SimplifyPreserveTopology(geom, 0.005)
            WHERE geom_map IS NULL;
        CREATE INDEX IF NOT EXISTS ix_core_states_geom_map_gist
            ON core.states USING GIST (geom_map);

        ALTER TABLE core.districts
            ADD COLUMN IF NOT EXISTS geom_map geometry(Geometry, 4326);
        UPDATE core.districts
            SET geom_map = ST_SimplifyPreserveTopology(geom, 0.003)
            WHERE geom_map IS NULL;
        CREATE INDEX IF NOT EXISTS ix_core_districts_geom_map_gist
            ON core.districts USING GIST (geom_map);

        ANALYZE core.states;
        ANALYZE core.districts;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS core.ix_core_districts_geom_map_gist;
        DROP INDEX IF EXISTS core.ix_core_states_geom_map_gist;
        ALTER TABLE core.districts DROP COLUMN IF EXISTS geom_map;
        ALTER TABLE core.states DROP COLUMN IF EXISTS geom_map;

        DROP INDEX IF EXISTS raw.ix_raw_ihmcl_full_report;
        DROP INDEX IF EXISTS raw.ix_raw_ihmcl_full_source;
        DROP INDEX IF EXISTS core.ix_core_toll_traffic_scope_month;
        DROP INDEX IF EXISTS core.ix_mv_ev_lower_state_dist;
        DROP INDEX IF EXISTS core.ix_core_districts_lower_name;
        DROP INDEX IF EXISTS core.ix_core_states_lower_code;
        DROP INDEX IF EXISTS core.ix_core_states_lower_name;
        DROP INDEX IF EXISTS core.ix_core_stations_status_state_id;
        DROP INDEX IF EXISTS core.ix_core_stations_geom_geometry;
        """
    )
