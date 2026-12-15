"""Add state_id scope to core.name_aliases so identically named districts in different states never collide.

Revision ID: 0006_name_aliases_state_scope
Revises: 0005_app_layer
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0006_name_aliases_state_scope"
down_revision: str | Sequence[str] | None = "0005_app_layer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE core.name_aliases
            ADD COLUMN IF NOT EXISTS state_id TEXT NULL REFERENCES core.states(state_id);

        ALTER TABLE core.name_aliases
            DROP CONSTRAINT IF EXISTS uq_core_name_aliases;

        ALTER TABLE core.name_aliases
            ADD CONSTRAINT uq_core_name_aliases
            UNIQUE (entity_type, entity_id, alias_text_normalised, source);

        CREATE INDEX IF NOT EXISTS ix_core_name_aliases_state_lookup
            ON core.name_aliases (entity_type, state_id, alias_text_normalised);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS core.ix_core_name_aliases_state_lookup;
        ALTER TABLE core.name_aliases DROP CONSTRAINT IF EXISTS uq_core_name_aliases;
        ALTER TABLE core.name_aliases DROP COLUMN IF EXISTS state_id;
        ALTER TABLE core.name_aliases
            ADD CONSTRAINT uq_core_name_aliases
            UNIQUE (entity_type, alias_text_normalised, source);
        """
    )
