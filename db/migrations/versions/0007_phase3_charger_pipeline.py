"""Add Phase 3 charger pipeline tables (staging.stations_clean, staging.dedupe_audit, core.pipeline_runs) and source tracking on core.charger_units.

Revision ID: 0007_phase3_charger_pipeline
Revises: 0006_name_aliases_state_scope
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0007_phase3_charger_pipeline"
down_revision: str | Sequence[str] | None = "0006_name_aliases_state_scope"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.stations_clean (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER NOT NULL,
            source_name TEXT NOT NULL,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            source_record_ref TEXT NOT NULL,
            cpo_name_raw TEXT,
            operator_id TEXT REFERENCES core.operators(operator_id),
            operator_canonical TEXT,
            ownership TEXT CHECK (ownership IN ('govt', 'private', 'unknown')),
            station_name TEXT,
            name_normalised TEXT,
            state_raw TEXT,
            stated_state_id TEXT REFERENCES core.states(state_id),
            poly_state_id TEXT REFERENCES core.states(state_id),
            state_id TEXT REFERENCES core.states(state_id),
            state_resolve_method TEXT,
            state_resolve_confidence DOUBLE PRECISION,
            district_raw TEXT,
            district_id TEXT REFERENCES core.districts(district_id),
            district_resolve_method TEXT,
            district_resolve_confidence DOUBLE PRECISION,
            city_village TEXT,
            address_text TEXT,
            latitude DOUBLE PRECISION,
            longitude DOUBLE PRECISION,
            geom geometry(Point, 4326),
            coords_swapped BOOLEAN NOT NULL DEFAULT false,
            geocode_quality TEXT,
            coord_notes TEXT,
            connector_type TEXT,
            charger_rating_kw DOUBLE PRECISION,
            connector_rating_kw DOUBLE PRECISION,
            connector_count INTEGER,
            raw_text_charger_type TEXT,
            raw_text_charger_rating TEXT,
            raw_text_connector_rating TEXT,
            parse_reason TEXT,
            h3_block TEXT,
            validation_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'valid', 'warning', 'quarantined')),
            validation_warnings JSONB NOT NULL DEFAULT '[]'::jsonb,
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_staging_stations_clean_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_staging_stations_clean_geom
            ON staging.stations_clean USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_staging_stations_clean_state_id
            ON staging.stations_clean (state_id);
        CREATE INDEX IF NOT EXISTS ix_staging_stations_clean_district_id
            ON staging.stations_clean (district_id);
        CREATE INDEX IF NOT EXISTS ix_staging_stations_clean_status
            ON staging.stations_clean (validation_status);
        CREATE INDEX IF NOT EXISTS ix_staging_stations_clean_h3
            ON staging.stations_clean (h3_block);
        CREATE INDEX IF NOT EXISTS ix_staging_stations_clean_batch
            ON staging.stations_clean (batch_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.dedupe_audit (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            cluster_id TEXT NOT NULL,
            representative_ref TEXT NOT NULL,
            member_row_refs JSONB NOT NULL,
            member_count INTEGER NOT NULL,
            pair_scores JSONB NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS ix_staging_dedupe_audit_batch
            ON staging.dedupe_audit (batch_id);
        CREATE INDEX IF NOT EXISTS ix_staging_dedupe_audit_cluster
            ON staging.dedupe_audit (cluster_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS core.pipeline_runs (
            run_id UUID PRIMARY KEY,
            pipeline_name TEXT NOT NULL,
            batch_id UUID REFERENCES raw.ingest_batches(batch_id),
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'skipped', 'failed')),
            raw_rows_in INTEGER NOT NULL DEFAULT 0,
            staging_rows_out INTEGER NOT NULL DEFAULT 0,
            quarantined_rows INTEGER NOT NULL DEFAULT 0,
            warning_rows INTEGER NOT NULL DEFAULT 0,
            stations_before_dedupe INTEGER NOT NULL DEFAULT 0,
            stations_after_dedupe INTEGER NOT NULL DEFAULT 0,
            merges_count INTEGER NOT NULL DEFAULT 0,
            charger_units_total INTEGER NOT NULL DEFAULT 0,
            quarantine_by_reason JSONB NOT NULL DEFAULT '{}'::jsonb,
            parse_notes_by_reason JSONB NOT NULL DEFAULT '{}'::jsonb,
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            finished_at TIMESTAMPTZ,
            notes TEXT
        );
        CREATE INDEX IF NOT EXISTS ix_core_pipeline_runs_status
            ON core.pipeline_runs (status);
        """
    )

    op.execute(
        """
        ALTER TABLE core.charger_units
            ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'chargers_csv',
            ADD COLUMN IF NOT EXISTS batch_id UUID NULL REFERENCES raw.ingest_batches(batch_id);
        CREATE INDEX IF NOT EXISTS ix_core_charger_units_source
            ON core.charger_units (station_id, source);
        """
    )


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX IF EXISTS core.ix_core_charger_units_source;
        ALTER TABLE core.charger_units
            DROP COLUMN IF EXISTS batch_id,
            DROP COLUMN IF EXISTS source;
        DROP TABLE IF EXISTS core.pipeline_runs CASCADE;
        DROP TABLE IF EXISTS staging.dedupe_audit CASCADE;
        DROP TABLE IF EXISTS staging.stations_clean CASCADE;
        """
    )
