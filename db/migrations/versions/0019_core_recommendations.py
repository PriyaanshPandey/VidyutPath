"""Create core.recommendations and core.recommendation_runs for Phase 5 Optimizer v2.

Revision ID: 0019_core_recommendations
Revises: 0018_core_site_scores
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0019_core_recommendations"
down_revision: str | Sequence[str] | None = "0018_core_site_scores"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.recommendation_runs (
            run_id TEXT PRIMARY KEY,
            state_id TEXT NOT NULL REFERENCES core.states(state_id),
            state TEXT NOT NULL,
            horizon_year INTEGER NOT NULL,
            scenario TEXT NOT NULL CHECK (scenario IN ('conservative', 'base', 'optimistic')),
            budget_inr DOUBLE PRECISION NOT NULL,
            seed INTEGER NOT NULL DEFAULT 42,
            total_spend_inr DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            stage_a_sites INTEGER NOT NULL DEFAULT 0,
            stage_b_sites INTEGER NOT NULL DEFAULT 0,
            uncovered_urban_gaps INTEGER NOT NULL DEFAULT 0,
            uncovered_highway_km DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            uncovered_hdv_km DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            pilot_district_id TEXT,
            pilot_greedy_o1 DOUBLE PRECISION,
            pilot_milp_o1 DOUBLE PRECISION,
            pilot_optimality_gap_pct DOUBLE PRECISION,
            runtime_seconds DOUBLE PRECISION NOT NULL DEFAULT 0.0,
            summary JSONB NOT NULL DEFAULT '{}'::jsonb,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );

        CREATE INDEX IF NOT EXISTS ix_core_recommendation_runs_state
            ON core.recommendation_runs (state_id, horizon_year, scenario, created_at DESC);

        CREATE TABLE IF NOT EXISTS core.recommendations (
            rec_id BIGSERIAL PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES core.recommendation_runs(run_id) ON DELETE CASCADE,
            state_id TEXT NOT NULL REFERENCES core.states(state_id),
            state TEXT NOT NULL,
            district_id TEXT REFERENCES core.districts(district_id),
            district TEXT NOT NULL,
            horizon_year INTEGER NOT NULL,
            scenario TEXT NOT NULL CHECK (scenario IN ('conservative', 'base', 'optimistic')),
            stage TEXT NOT NULL CHECK (stage IN ('compliance', 'efficiency')),
            site_id TEXT NOT NULL,
            lat DOUBLE PRECISION NOT NULL,
            lon DOUBLE PRECISION NOT NULL,
            geom geometry(Point, 4326) NOT NULL,
            poi_name TEXT NOT NULL,
            poi_type TEXT NOT NULL,
            rank INTEGER NOT NULL,
            score DOUBLE PRECISION NOT NULL,
            score_components JSONB NOT NULL DEFAULT '{}'::jsonb,
            reason_codes JSONB NOT NULL DEFAULT '[]'::jsonb,
            charger_mix JSONB NOT NULL DEFAULT '{}'::jsonb,
            kw_total DOUBLE PRECISION NOT NULL,
            grid_tier TEXT NOT NULL,
            grid_upgrade_cost_inr DOUBLE PRECISION NOT NULL,
            total_cost_inr DOUBLE PRECISION NOT NULL,
            demand_served DOUBLE PRECISION NOT NULL,
            policy_gap_closed DOUBLE PRECISION NOT NULL,
            nearest_existing_m DOUBLE PRECISION NOT NULL,
            confidence TEXT NOT NULL CHECK (confidence IN ('A', 'B', 'C')),
            needs_manual_check BOOLEAN NOT NULL DEFAULT false,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (run_id, site_id)
        );

        CREATE INDEX IF NOT EXISTS ix_core_recommendations_geom
            ON core.recommendations USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_core_recommendations_run_rank
            ON core.recommendations (run_id, rank);
        CREATE INDEX IF NOT EXISTS ix_core_recommendations_state_h
            ON core.recommendations (state_id, horizon_year, scenario);
        CREATE INDEX IF NOT EXISTS ix_core_recommendations_district_h
            ON core.recommendations (district_id, horizon_year);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP TABLE IF EXISTS core.recommendations;
        DROP TABLE IF EXISTS core.recommendation_runs;
        """
    )
