"""Add Phase 7 auth user metadata and PostgreSQL Row-Level Security (RLS) policies on app.proposals, app.allocations, app.sites.

Revision ID: 0012_phase7_rls_and_auth
Revises: 0011_phase6_orchestration
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0012_phase7_rls_and_auth"
down_revision: str | Sequence[str] | None = "0011_phase6_orchestration"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE app.users
            ADD COLUMN IF NOT EXISTS full_name TEXT NULL,
            ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT true,
            ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT now();

        ALTER TABLE app.proposals
            ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

        DO $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'urjax_app') THEN
                CREATE ROLE urjax_app NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
            END IF;
            EXECUTE format('GRANT urjax_app TO %I', current_user);
        END
        $$;

        GRANT USAGE ON SCHEMA raw, staging, core, app TO urjax_app;
        GRANT SELECT ON ALL TABLES IN SCHEMA core TO urjax_app;
        GRANT SELECT ON ALL TABLES IN SCHEMA staging TO urjax_app;
        GRANT SELECT ON ALL TABLES IN SCHEMA raw TO urjax_app;
        GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO urjax_app;
        GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA app TO urjax_app;
        -- Allow site completion flow to register approved/completed sites into core.stations
        GRANT INSERT, UPDATE ON core.stations TO urjax_app;

        ALTER TABLE app.proposals ENABLE ROW LEVEL SECURITY;
        ALTER TABLE app.proposals FORCE ROW LEVEL SECURITY;

        DROP POLICY IF EXISTS proposals_select_policy ON app.proposals;
        CREATE POLICY proposals_select_policy ON app.proposals
            FOR SELECT
            USING (
                current_setting('app.current_role', true) IN ('admin', 'mhi')
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                )
            );

        DROP POLICY IF EXISTS proposals_insert_policy ON app.proposals;
        CREATE POLICY proposals_insert_policy ON app.proposals
            FOR INSERT
            WITH CHECK (
                current_setting('app.current_role', true) = 'admin'
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                )
            );

        DROP POLICY IF EXISTS proposals_update_policy ON app.proposals;
        CREATE POLICY proposals_update_policy ON app.proposals
            FOR UPDATE
            USING (
                current_setting('app.current_role', true) = 'admin'
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                )
                OR (
                    current_setting('app.current_role', true) = 'mhi'
                    AND status <> 'draft'
                )
            )
            WITH CHECK (
                current_setting('app.current_role', true) = 'admin'
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                )
                OR (
                    current_setting('app.current_role', true) = 'mhi'
                    AND status IN ('under_review', 'accepted', 'rejected')
                )
            );

        DROP POLICY IF EXISTS proposals_delete_policy ON app.proposals;
        CREATE POLICY proposals_delete_policy ON app.proposals
            FOR DELETE
            USING (
                current_setting('app.current_role', true) = 'admin'
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                    AND status = 'draft'
                )
            );

        ALTER TABLE app.allocations ENABLE ROW LEVEL SECURITY;
        ALTER TABLE app.allocations FORCE ROW LEVEL SECURITY;

        DROP POLICY IF EXISTS allocations_select_policy ON app.allocations;
        CREATE POLICY allocations_select_policy ON app.allocations
            FOR SELECT
            USING (
                current_setting('app.current_role', true) IN ('admin', 'mhi')
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                )
            );

        DROP POLICY IF EXISTS allocations_insert_policy ON app.allocations;
        CREATE POLICY allocations_insert_policy ON app.allocations
            FOR INSERT
            WITH CHECK (
                current_setting('app.current_role', true) IN ('admin', 'mhi')
            );

        DROP POLICY IF EXISTS allocations_update_policy ON app.allocations;
        CREATE POLICY allocations_update_policy ON app.allocations
            FOR UPDATE
            USING (current_setting('app.current_role', true) IN ('admin', 'mhi'))
            WITH CHECK (current_setting('app.current_role', true) IN ('admin', 'mhi'));

        DROP POLICY IF EXISTS allocations_delete_policy ON app.allocations;
        CREATE POLICY allocations_delete_policy ON app.allocations
            FOR DELETE
            USING (current_setting('app.current_role', true) IN ('admin', 'mhi'));

        ALTER TABLE app.sites ENABLE ROW LEVEL SECURITY;
        ALTER TABLE app.sites FORCE ROW LEVEL SECURITY;

        DROP POLICY IF EXISTS sites_select_policy ON app.sites;
        CREATE POLICY sites_select_policy ON app.sites
            FOR SELECT
            USING (
                current_setting('app.current_role', true) IN ('admin', 'mhi')
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                )
            );

        DROP POLICY IF EXISTS sites_insert_policy ON app.sites;
        CREATE POLICY sites_insert_policy ON app.sites
            FOR INSERT
            WITH CHECK (
                current_setting('app.current_role', true) = 'admin'
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                )
            );

        DROP POLICY IF EXISTS sites_update_policy ON app.sites;
        CREATE POLICY sites_update_policy ON app.sites
            FOR UPDATE
            USING (
                current_setting('app.current_role', true) = 'admin'
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                )
            )
            WITH CHECK (
                current_setting('app.current_role', true) = 'admin'
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                )
            );

        DROP POLICY IF EXISTS sites_delete_policy ON app.sites;
        CREATE POLICY sites_delete_policy ON app.sites
            FOR DELETE
            USING (
                current_setting('app.current_role', true) = 'admin'
                OR (
                    current_setting('app.current_role', true) = 'state'
                    AND state_id = NULLIF(current_setting('app.current_state_id', true), '')
                )
            );
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP POLICY IF EXISTS sites_delete_policy ON app.sites;
        DROP POLICY IF EXISTS sites_update_policy ON app.sites;
        DROP POLICY IF EXISTS sites_insert_policy ON app.sites;
        DROP POLICY IF EXISTS sites_select_policy ON app.sites;
        ALTER TABLE app.sites NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE app.sites DISABLE ROW LEVEL SECURITY;

        DROP POLICY IF EXISTS allocations_delete_policy ON app.allocations;
        DROP POLICY IF EXISTS allocations_update_policy ON app.allocations;
        DROP POLICY IF EXISTS allocations_insert_policy ON app.allocations;
        DROP POLICY IF EXISTS allocations_select_policy ON app.allocations;
        ALTER TABLE app.allocations NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE app.allocations DISABLE ROW LEVEL SECURITY;

        DROP POLICY IF EXISTS proposals_delete_policy ON app.proposals;
        DROP POLICY IF EXISTS proposals_update_policy ON app.proposals;
        DROP POLICY IF EXISTS proposals_insert_policy ON app.proposals;
        DROP POLICY IF EXISTS proposals_select_policy ON app.proposals;
        ALTER TABLE app.proposals NO FORCE ROW LEVEL SECURITY;
        ALTER TABLE app.proposals DISABLE ROW LEVEL SECURITY;

        ALTER TABLE app.proposals DROP COLUMN IF EXISTS updated_at;
        ALTER TABLE app.users
            DROP COLUMN IF EXISTS created_at,
            DROP COLUMN IF EXISTS is_active,
            DROP COLUMN IF EXISTS full_name;
        """
    )
