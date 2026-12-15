"""Add Phase 5 derived-layer tables (forecast_history, forecast_state_monthly), candidate metadata, and planner materialized views.

Revision ID: 0010_phase5_derived_layers
Revises: 0009_traffic_scope_and_metadata
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0010_phase5_derived_layers"
down_revision: str | Sequence[str] | None = "0009_traffic_scope_and_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE core.candidate_sites
            ADD COLUMN IF NOT EXISTS site_name TEXT,
            ADD COLUMN IF NOT EXISTS osm_id TEXT,
            ADD COLUMN IF NOT EXISTS bays_max INTEGER;

        CREATE TABLE IF NOT EXISTS core.forecast_history (
            state_id TEXT NULL REFERENCES core.states(state_id),
            state_name TEXT NOT NULL,
            month DATE NOT NULL,
            flow DOUBLE PRECISION NOT NULL,
            stock DOUBLE PRECISION NOT NULL,
            ev_2w DOUBLE PRECISION,
            ev_3w DOUBLE PRECISION,
            ev_4w DOUBLE PRECISION,
            ev_bus DOUBLE PRECISION,
            total_vehicles DOUBLE PRECISION,
            PRIMARY KEY (state_name, month)
        );
        CREATE INDEX IF NOT EXISTS ix_core_forecast_history_state_id
            ON core.forecast_history (state_id);

        CREATE TABLE IF NOT EXISTS core.forecast_state_monthly (
            state_id TEXT NULL REFERENCES core.states(state_id),
            state_name TEXT NOT NULL,
            month DATE NOT NULL,
            scenario TEXT NOT NULL CHECK (scenario IN ('conservative', 'base', 'optimistic')),
            flow_value DOUBLE PRECISION NOT NULL,
            stock_value DOUBLE PRECISION NOT NULL,
            lo80 DOUBLE PRECISION,
            hi80 DOUBLE PRECISION,
            lo95 DOUBLE PRECISION,
            hi95 DOUBLE PRECISION,
            model TEXT,
            tier TEXT,
            confidence TEXT,
            PRIMARY KEY (state_name, month, scenario)
        );
        CREATE INDEX IF NOT EXISTS ix_core_forecast_state_monthly_state_id
            ON core.forecast_state_monthly (state_id);
        """
    )

    op.execute(
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS core.mv_station_capacity_by_district AS
        WITH station_agg AS (
            SELECT
                s.state_id,
                st.name AS state_name,
                s.district_id,
                COALESCE(s.district_id, '__UNMAPPED__') AS district_key,
                COALESCE(d.name, 'unmapped') AS district_name,
                COUNT(DISTINCT s.station_id)::BIGINT AS station_count,
                COUNT(DISTINCT s.station_id) FILTER (
                    WHERE COALESCE(op.ownership, 'unknown') = 'govt'
                )::BIGINT AS govt_stations,
                COUNT(DISTINCT s.station_id) FILTER (
                    WHERE COALESCE(op.ownership, 'unknown') = 'private'
                )::BIGINT AS private_stations,
                COUNT(cu.unit_id)::BIGINT AS unit_count,
                COALESCE(SUM(COALESCE(cu.connector_count, 1)), 0)::BIGINT AS connector_count_total,
                COALESCE(SUM(COALESCE(cu.charger_rating_kw, 0.0)), 0.0)::DOUBLE PRECISION AS total_kw
            FROM core.stations s
            LEFT JOIN core.states st ON st.state_id = s.state_id
            LEFT JOIN core.districts d ON d.district_id = s.district_id
            LEFT JOIN core.operators op ON op.operator_id = s.operator_id
            LEFT JOIN core.charger_units cu ON cu.station_id = s.station_id
            WHERE s.status IN ('active', 'completed_new')
              AND s.state_id IS NOT NULL
            GROUP BY
                s.state_id,
                st.name,
                s.district_id,
                COALESCE(s.district_id, '__UNMAPPED__'),
                COALESCE(d.name, 'unmapped')
        )
        SELECT * FROM station_agg;

        CREATE UNIQUE INDEX IF NOT EXISTS uq_mv_station_cap_state_dist
            ON core.mv_station_capacity_by_district (state_id, district_key);
        CREATE INDEX IF NOT EXISTS ix_mv_station_cap_state_id
            ON core.mv_station_capacity_by_district (state_id);
        """
    )

    op.execute(
        """
        CREATE MATERIALIZED VIEW IF NOT EXISTS core.mv_ev_per_charger_by_district AS
        SELECT
            v.state_id,
            v.state_name,
            v.district_id,
            COALESCE(v.district_id, '__UNMAPPED__') AS district_key,
            v.district_name,
            v.category,
            v.is_unmapped,
            v.ev_count,
            COALESCE(m.station_count, 0)::BIGINT AS station_count,
            COALESCE(m.unit_count, 0)::BIGINT AS unit_count,
            COALESCE(m.connector_count_total, 0)::BIGINT AS connector_count_total,
            COALESCE(m.total_kw, 0.0)::DOUBLE PRECISION AS total_kw,
            CASE
                WHEN COALESCE(m.station_count, 0) > 0
                THEN ROUND((v.ev_count::numeric / m.station_count::numeric), 2)::DOUBLE PRECISION
                ELSE NULL
            END AS evs_per_station,
            CASE
                WHEN COALESCE(m.unit_count, 0) > 0
                THEN ROUND((v.ev_count::numeric / m.unit_count::numeric), 2)::DOUBLE PRECISION
                ELSE NULL
            END AS evs_per_unit,
            CASE
                WHEN COALESCE(m.connector_count_total, 0) > 0
                THEN ROUND((v.ev_count::numeric / m.connector_count_total::numeric), 2)::DOUBLE PRECISION
                ELSE NULL
            END AS evs_per_connector
        FROM core.v_ev_by_district v
        LEFT JOIN core.mv_station_capacity_by_district m
          ON m.state_id = v.state_id
         AND m.district_key = COALESCE(v.district_id, '__UNMAPPED__');

        CREATE UNIQUE INDEX IF NOT EXISTS uq_mv_ev_per_charger
            ON core.mv_ev_per_charger_by_district (
                state_id, district_key, category, is_unmapped
            );
        CREATE INDEX IF NOT EXISTS ix_mv_ev_per_charger_state
            ON core.mv_ev_per_charger_by_district (state_id);
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION core.refresh_planner_mvs()
        RETURNS void
        LANGUAGE plpgsql
        AS $$
        BEGIN
            REFRESH MATERIALIZED VIEW CONCURRENTLY core.mv_station_capacity_by_district;
            REFRESH MATERIALIZED VIEW CONCURRENTLY core.mv_ev_per_charger_by_district;
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP FUNCTION IF EXISTS core.refresh_planner_mvs();
        DROP MATERIALIZED VIEW IF EXISTS core.mv_ev_per_charger_by_district;
        DROP MATERIALIZED VIEW IF EXISTS core.mv_station_capacity_by_district;
        DROP TABLE IF EXISTS core.forecast_state_monthly CASCADE;
        DROP TABLE IF EXISTS core.forecast_history CASCADE;
        ALTER TABLE core.candidate_sites
            DROP COLUMN IF EXISTS bays_max,
            DROP COLUMN IF EXISTS osm_id,
            DROP COLUMN IF EXISTS site_name;
        """
    )
