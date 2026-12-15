"""Add Phase 6 orchestration metadata (dry_run, since_date, counts, error on pipeline_runs; report_path on data_quality_runs).

Revision ID: 0011_phase6_orchestration
Revises: 0010_phase5_derived_layers
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0011_phase6_orchestration"
down_revision: str | Sequence[str] | None = "0010_phase5_derived_layers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE core.pipeline_runs
            ADD COLUMN IF NOT EXISTS dry_run BOOLEAN NOT NULL DEFAULT false,
            ADD COLUMN IF NOT EXISTS since_date TIMESTAMPTZ NULL,
            ADD COLUMN IF NOT EXISTS counts JSONB NOT NULL DEFAULT '{}'::jsonb,
            ADD COLUMN IF NOT EXISTS error TEXT NULL;

        ALTER TABLE core.data_quality_runs
            ADD COLUMN IF NOT EXISTS report_path TEXT NULL;

        CREATE INDEX IF NOT EXISTS ix_core_data_quality_runs_at
            ON core.data_quality_runs (run_at DESC);
        CREATE INDEX IF NOT EXISTS ix_core_pipeline_runs_started_at
            ON core.pipeline_runs (started_at DESC);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS core.ix_core_pipeline_runs_started_at;
        DROP INDEX IF EXISTS core.ix_core_data_quality_runs_at;

        ALTER TABLE core.data_quality_runs
            DROP COLUMN IF EXISTS report_path;

        ALTER TABLE core.pipeline_runs
            DROP COLUMN IF EXISTS error,
            DROP COLUMN IF EXISTS counts,
            DROP COLUMN IF EXISTS since_date,
            DROP COLUMN IF EXISTS dry_run;
        """
    )
