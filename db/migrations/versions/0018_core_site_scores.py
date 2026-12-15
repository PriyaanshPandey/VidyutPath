"""Create core.site_scores for Phase 4 Site Scoring v2 & optional LightGBM prior.

Revision ID: 0018_core_site_scores
Revises: 0017_core_supply_compliance
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0018_core_site_scores"
down_revision: str | Sequence[str] | None = "0017_core_supply_compliance"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.site_scores (
            candidate_id TEXT NOT NULL REFERENCES core.candidate_sites_v2(candidate_id) ON DELETE CASCADE,
            horizon_year INTEGER NOT NULL,
            region_type TEXT NOT NULL CHECK (region_type IN ('metro', 'urban', 'rural', 'highway')),
            score DOUBLE PRECISION NOT NULL,
            components JSONB NOT NULL DEFAULT '{}'::jsonb,
            reason_codes JSONB NOT NULL DEFAULT '[]'::jsonb,
            exclusion_reason TEXT,
            operator_prior DOUBLE PRECISION,
            grid_tier TEXT,
            grid_upgrade_cost_inr DOUBLE PRECISION,
            score_rank_in_state INTEGER,
            PRIMARY KEY (candidate_id, horizon_year)
        );

        CREATE INDEX IF NOT EXISTS ix_core_site_scores_horizon_score
            ON core.site_scores (horizon_year, region_type, score DESC);
        CREATE INDEX IF NOT EXISTS ix_core_site_scores_eligible
            ON core.site_scores (horizon_year, score DESC)
            WHERE exclusion_reason IS NULL;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS core.site_scores;
        """
    )