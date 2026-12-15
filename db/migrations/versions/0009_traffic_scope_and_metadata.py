"""Add data_scope and is_half_month columns to core.toll_traffic_monthly and matched_source_name to core.toll_plazas.

Revision ID: 0009_traffic_scope_and_metadata
Revises: 0008_phase4_vahan_updates
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0009_traffic_scope_and_metadata"
down_revision: str | Sequence[str] | None = "0008_phase4_vahan_updates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE core.toll_plazas
            ADD COLUMN IF NOT EXISTS matched_source_name TEXT;

        ALTER TABLE core.toll_traffic_monthly
            ADD COLUMN IF NOT EXISTS data_scope TEXT NOT NULL DEFAULT 'ANNUAL_PASS'
                CHECK (data_scope IN ('FULL_TRAFFIC', 'ANNUAL_PASS')),
            ADD COLUMN IF NOT EXISTS is_half_month BOOLEAN NOT NULL DEFAULT false;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE core.toll_traffic_monthly
            DROP COLUMN IF EXISTS is_half_month,
            DROP COLUMN IF EXISTS data_scope;
        ALTER TABLE core.toll_plazas
            DROP COLUMN IF EXISTS matched_source_name;
        """
    )
