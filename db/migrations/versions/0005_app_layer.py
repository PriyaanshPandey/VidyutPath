"""Create app layer tables for workflow, budgets, allocations, sites, DPRs, jobs, and audit log.

Revision ID: 0005_app_layer
Revises: 0004_core_layer
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0005_app_layer"
down_revision: str | Sequence[str] | None = "0004_core_layer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app.users (
            user_id UUID PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('state', 'mhi', 'admin')),
            state_id TEXT NULL REFERENCES core.states(state_id)
        );
        CREATE INDEX IF NOT EXISTS ix_app_users_state_id
            ON app.users (state_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app.proposals (
            proposal_id UUID PRIMARY KEY,
            state_id TEXT NOT NULL REFERENCES core.states(state_id),
            fiscal_year TEXT NOT NULL,
            requested_amount NUMERIC(18, 2) NOT NULL CHECK (requested_amount >= 0),
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'submitted', 'under_review', 'accepted', 'rejected')),
            payload JSONB NOT NULL,
            submitted_by UUID REFERENCES app.users(user_id),
            submitted_at TIMESTAMPTZ
        );
        CREATE INDEX IF NOT EXISTS ix_app_proposals_state_id
            ON app.proposals (state_id);
        CREATE INDEX IF NOT EXISTS ix_app_proposals_status
            ON app.proposals (status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app.budget_pools (
            pool_id UUID PRIMARY KEY,
            fiscal_year TEXT NOT NULL,
            total_amount NUMERIC(18, 2) NOT NULL CHECK (total_amount >= 0),
            entered_by UUID REFERENCES app.users(user_id),
            entered_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app.allocations (
            allocation_id UUID PRIMARY KEY,
            pool_id UUID NOT NULL REFERENCES app.budget_pools(pool_id),
            proposal_id UUID REFERENCES app.proposals(proposal_id),
            state_id TEXT NOT NULL REFERENCES core.states(state_id),
            approved_amount NUMERIC(18, 2) NOT NULL CHECK (approved_amount >= 0),
            allocated_by UUID REFERENCES app.users(user_id),
            allocated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS ix_app_allocations_state_id
            ON app.allocations (state_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app.sites (
            site_id UUID PRIMARY KEY,
            allocation_id UUID NOT NULL REFERENCES app.allocations(allocation_id),
            state_id TEXT NOT NULL REFERENCES core.states(state_id),
            candidate_id TEXT REFERENCES core.candidate_sites(candidate_id),
            geom geometry(Point, 4326) NOT NULL,
            status TEXT NOT NULL DEFAULT 'shortlisted'
                CHECK (status IN ('shortlisted', 'approved', 'under_construction', 'completed')),
            completed_at TIMESTAMPTZ,
            completed_by UUID REFERENCES app.users(user_id),
            station_id TEXT NULL REFERENCES core.stations(station_id)
        );
        CREATE INDEX IF NOT EXISTS ix_app_sites_geom
            ON app.sites USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_app_sites_state_id
            ON app.sites (state_id);
        CREATE INDEX IF NOT EXISTS ix_app_sites_status
            ON app.sites (status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app.dprs (
            dpr_id UUID PRIMARY KEY,
            site_id UUID NOT NULL REFERENCES app.sites(site_id),
            file_path TEXT NOT NULL,
            generated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app.jobs (
            job_id UUID PRIMARY KEY,
            job_type TEXT NOT NULL,
            payload JSONB NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'done', 'failed')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            started_at TIMESTAMPTZ,
            finished_at TIMESTAMPTZ,
            error TEXT
        );
        CREATE INDEX IF NOT EXISTS ix_app_jobs_status
            ON app.jobs (status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS app.audit_log (
            id BIGSERIAL PRIMARY KEY,
            user_id UUID REFERENCES app.users(user_id),
            action TEXT NOT NULL,
            entity TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            details JSONB,
            at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        """
    )


def downgrade() -> None:
    for tbl in (
        "audit_log",
        "jobs",
        "dprs",
        "sites",
        "allocations",
        "budget_pools",
        "proposals",
        "users",
    ):
        op.execute(f"DROP TABLE IF EXISTS app.{tbl} CASCADE;")
