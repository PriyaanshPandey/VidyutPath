"""Add Phase 8 workflow columns (app.sites planning metadata, app.dprs allocation link, core.state_benefit_curves) and urjax_app grants.

Revision ID: 0013_phase8_workflow_and_dprs
Revises: 0012_phase7_rls_and_auth
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0013_phase8_workflow_and_dprs"
down_revision: str | Sequence[str] | None = "0012_phase7_rls_and_auth"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE app.sites
            ADD COLUMN IF NOT EXISTS district_id TEXT NULL REFERENCES core.districts(district_id),
            ADD COLUMN IF NOT EXISTS site_name TEXT NULL,
            ADD COLUMN IF NOT EXISTS estimated_cost_inr NUMERIC(18, 2) NULL,
            ADD COLUMN IF NOT EXISTS planned_config JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS reasoning_scores JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT now();

        ALTER TABLE app.dprs
            ADD COLUMN IF NOT EXISTS allocation_id UUID NULL REFERENCES app.allocations(allocation_id),
            ADD COLUMN IF NOT EXISTS format TEXT NOT NULL DEFAULT 'pdf';

        CREATE UNIQUE INDEX IF NOT EXISTS uq_app_dprs_site_id
            ON app.dprs (site_id);

        CREATE TABLE IF NOT EXISTS core.state_benefit_curves (
            state_id TEXT PRIMARY KEY REFERENCES core.states(state_id),
            total_demand_kwh_day DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            existing_supply_kwh_day DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            curve_points JSONB NOT NULL DEFAULT '[]'::jsonb,
            computed_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );

        GRANT SELECT, INSERT, UPDATE, DELETE ON app.sites, app.dprs, app.jobs TO urjax_app;
        GRANT SELECT, INSERT, UPDATE ON
            core.stations,
            core.charger_units,
            core.station_source_links,
            core.operators,
            core.state_benefit_curves
        TO urjax_app;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS core.state_benefit_curves CASCADE;
        DROP INDEX IF EXISTS app.uq_app_dprs_site_id;
        ALTER TABLE app.dprs
            DROP COLUMN IF EXISTS format,
            DROP COLUMN IF EXISTS allocation_id;
        ALTER TABLE app.sites
            DROP COLUMN IF EXISTS created_at,
            DROP COLUMN IF EXISTS reasoning_scores,
            DROP COLUMN IF EXISTS planned_config,
            DROP COLUMN IF EXISTS estimated_cost_inr,
            DROP COLUMN IF EXISTS site_name,
            DROP COLUMN IF EXISTS district_id;
        """
    )
