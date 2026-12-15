"""Create staging layer tables and staging.quarantine.

Revision ID: 0003_staging_layer
Revises: 0002_raw_layer
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003_staging_layer"
down_revision: str | Sequence[str] | None = "0002_raw_layer"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.quarantine (
            id BIGSERIAL PRIMARY KEY,
            source_name TEXT NOT NULL,
            batch_id UUID REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER,
            reason_code TEXT NOT NULL,
            reason_detail TEXT,
            payload JSONB NOT NULL,
            quarantined_at TIMESTAMPTZ NOT NULL DEFAULT now()
        );
        CREATE INDEX IF NOT EXISTS ix_staging_quarantine_source_reason
            ON staging.quarantine (source_name, reason_code);
        CREATE INDEX IF NOT EXISTS ix_staging_quarantine_batch_id
            ON staging.quarantine (batch_id);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.chargers (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER NOT NULL,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            cpo_name_clean TEXT,
            ownership TEXT CHECK (ownership IN ('govt', 'private', 'unknown')),
            state_norm TEXT,
            district_norm TEXT,
            city_village TEXT,
            address_text TEXT,
            latitude DOUBLE PRECISION,
            longitude DOUBLE PRECISION,
            geom geometry(Point, 4326),
            raw_text_charger_type TEXT,
            raw_text_charger_rating TEXT,
            raw_text_connector_rating TEXT,
            connector_count INTEGER,
            geocode_quality TEXT,
            validation_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'valid', 'warning', 'quarantined')),
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_staging_chargers_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_staging_chargers_geom
            ON staging.chargers USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_staging_chargers_status
            ON staging.chargers (validation_status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.vahan_rto_yearly (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER NOT NULL,
            file_hash TEXT NOT NULL,
            state_norm TEXT NOT NULL,
            rto_code TEXT NOT NULL,
            rto_name TEXT NOT NULL,
            year INTEGER NOT NULL,
            bov_count INTEGER NOT NULL CHECK (bov_count >= 0),
            as_of_date DATE,
            validation_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'valid', 'warning', 'quarantined')),
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_staging_vahan_rto_yearly UNIQUE (file_hash, row_number, year)
        );
        CREATE INDEX IF NOT EXISTS ix_staging_vahan_rto_yearly_status
            ON staging.vahan_rto_yearly (validation_status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.vahan_rto_master (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER NOT NULL,
            file_hash TEXT NOT NULL,
            state_norm TEXT NOT NULL,
            rto_code TEXT NOT NULL,
            rto_name TEXT NOT NULL,
            category TEXT NOT NULL CHECK (category IN ('2W', '3W', '4W', 'BUS', 'OTHER')),
            bov_count INTEGER NOT NULL CHECK (bov_count >= 0),
            as_of_date DATE,
            validation_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'valid', 'warning', 'quarantined')),
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_staging_vahan_rto_master UNIQUE (file_hash, row_number, category)
        );
        CREATE INDEX IF NOT EXISTS ix_staging_vahan_rto_master_status
            ON staging.vahan_rto_master (validation_status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.vahan_state_class (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER NOT NULL,
            file_hash TEXT NOT NULL,
            state_norm TEXT NOT NULL,
            state_code TEXT NOT NULL,
            vehicle_class_code TEXT NOT NULL,
            bov_count INTEGER NOT NULL CHECK (bov_count >= 0),
            as_of_date DATE,
            validation_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'valid', 'warning', 'quarantined')),
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_staging_vahan_state_class UNIQUE (file_hash, row_number, vehicle_class_code)
        );
        CREATE INDEX IF NOT EXISTS ix_staging_vahan_state_class_status
            ON staging.vahan_state_class (validation_status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.vahan_rto_district_map (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER NOT NULL,
            file_hash TEXT NOT NULL,
            state_norm TEXT NOT NULL,
            rto_code TEXT NOT NULL,
            rto_name TEXT NOT NULL,
            district_norm TEXT,
            mapping_confidence TEXT NOT NULL,
            notes TEXT,
            validation_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'valid', 'warning', 'quarantined')),
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_staging_vahan_rto_dist_map UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_staging_vahan_rto_dist_map_status
            ON staging.vahan_rto_district_map (validation_status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.ihmcl_traffic (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER NOT NULL,
            file_hash TEXT NOT NULL,
            plaza_name TEXT NOT NULL,
            latitude DOUBLE PRECISION,
            longitude DOUBLE PRECISION,
            geom geometry(Point, 4326),
            reporting_month DATE,
            pcu DOUBLE PRECISION,
            data_scope TEXT NOT NULL,
            validation_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'valid', 'warning', 'quarantined')),
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_staging_ihmcl_traffic UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_staging_ihmcl_traffic_geom
            ON staging.ihmcl_traffic USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_staging_ihmcl_traffic_status
            ON staging.ihmcl_traffic (validation_status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.fuel_pumps (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER NOT NULL,
            file_hash TEXT NOT NULL,
            source_station_id TEXT,
            brand TEXT,
            name TEXT,
            state_norm TEXT,
            city TEXT,
            latitude DOUBLE PRECISION,
            longitude DOUBLE PRECISION,
            geom geometry(Point, 4326),
            validation_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'valid', 'warning', 'quarantined')),
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_staging_fuel_pumps UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_staging_fuel_pumps_geom
            ON staging.fuel_pumps USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_staging_fuel_pumps_status
            ON staging.fuel_pumps (validation_status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.grid_assets (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER NOT NULL,
            file_hash TEXT NOT NULL,
            asset_type TEXT NOT NULL,
            name TEXT,
            voltage_kv DOUBLE PRECISION,
            latitude DOUBLE PRECISION,
            longitude DOUBLE PRECISION,
            geom geometry(Point, 4326),
            validation_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'valid', 'warning', 'quarantined')),
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_staging_grid_assets UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_staging_grid_assets_geom
            ON staging.grid_assets USING GIST (geom);
        CREATE INDEX IF NOT EXISTS ix_staging_grid_assets_status
            ON staging.grid_assets (validation_status);
        """
    )

    op.execute(
        """
        CREATE TABLE IF NOT EXISTS staging.forecast_state (
            id BIGSERIAL PRIMARY KEY,
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            row_number INTEGER NOT NULL,
            file_hash TEXT NOT NULL,
            state_norm TEXT NOT NULL,
            year INTEGER NOT NULL,
            scenario TEXT NOT NULL,
            value DOUBLE PRECISION NOT NULL,
            lo80 DOUBLE PRECISION,
            hi80 DOUBLE PRECISION,
            lo95 DOUBLE PRECISION,
            hi95 DOUBLE PRECISION,
            validation_status TEXT NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'valid', 'warning', 'quarantined')),
            processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            CONSTRAINT uq_staging_forecast_state UNIQUE (file_hash, row_number, scenario)
        );
        CREATE INDEX IF NOT EXISTS ix_staging_forecast_state_status
            ON staging.forecast_state (validation_status);
        """
    )


def downgrade() -> None:
    for tbl in (
        "forecast_state",
        "grid_assets",
        "fuel_pumps",
        "ihmcl_traffic",
        "vahan_rto_district_map",
        "vahan_state_class",
        "vahan_rto_master",
        "vahan_rto_yearly",
        "chargers",
        "quarantine",
    ):
        op.execute(f"DROP TABLE IF EXISTS staging.{tbl} CASCADE;")
