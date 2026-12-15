"""Add Phase 4 constraints and columns: uq_core_rto_state_code, is_partial on yearly registrations, and core.v_ev_by_district view.

Revision ID: 0008_phase4_vahan_updates
Revises: 0007_phase3_charger_pipeline
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0008_phase4_vahan_updates"
down_revision: str | Sequence[str] | None = "0007_phase3_charger_pipeline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE core.rto
            ADD CONSTRAINT uq_core_rto_state_code UNIQUE (state_id, rto_code);

        ALTER TABLE staging.vahan_rto_yearly
            ADD COLUMN IF NOT EXISTS is_partial BOOLEAN NOT NULL DEFAULT false;

        ALTER TABLE core.ev_registrations_yearly
            ADD COLUMN IF NOT EXISTS is_partial BOOLEAN NOT NULL DEFAULT false;

        CREATE OR REPLACE VIEW core.v_ev_by_district AS
        WITH confident AS (
            SELECT
                r.state_id,
                s.name AS state_name,
                r.district_id,
                d.name AS district_name,
                e.category,
                e.as_of_date,
                SUM(e.count)::BIGINT AS ev_count,
                false AS is_unmapped
            FROM core.ev_registrations_by_category e
            JOIN core.rto r ON r.rto_id = e.rto_id
            JOIN core.states s ON s.state_id = r.state_id
            JOIN core.districts d ON d.district_id = r.district_id
            WHERE r.district_id IS NOT NULL
              AND lower(r.mapping_confidence) IN ('high', 'medium')
            GROUP BY r.state_id, s.name, r.district_id, d.name, e.category, e.as_of_date
        ),
        unmapped AS (
            SELECT
                r.state_id,
                s.name AS state_name,
                NULL::TEXT AS district_id,
                'unmapped'::TEXT AS district_name,
                e.category,
                e.as_of_date,
                SUM(e.count)::BIGINT AS ev_count,
                true AS is_unmapped
            FROM core.ev_registrations_by_category e
            JOIN core.rto r ON r.rto_id = e.rto_id
            JOIN core.states s ON s.state_id = r.state_id
            WHERE r.district_id IS NULL
               OR lower(r.mapping_confidence) NOT IN ('high', 'medium')
            GROUP BY r.state_id, s.name, e.category, e.as_of_date
        )
        SELECT * FROM confident
        UNION ALL
        SELECT * FROM unmapped;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP VIEW IF EXISTS core.v_ev_by_district;
        ALTER TABLE core.ev_registrations_yearly DROP COLUMN IF EXISTS is_partial;
        ALTER TABLE staging.vahan_rto_yearly DROP COLUMN IF EXISTS is_partial;
        ALTER TABLE core.rto DROP CONSTRAINT IF EXISTS uq_core_rto_state_code;
        """
    )
