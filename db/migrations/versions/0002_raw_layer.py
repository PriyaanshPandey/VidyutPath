"""Create raw layer tables and ingest batch tracking.

Revision ID: 0002_raw_layer
Revises: 0001_init_extensions_and_schemas
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_raw_layer"
down_revision: str | Sequence[str] | None = "0001_init_extensions_and_schemas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.ingest_batches (
            batch_id UUID PRIMARY KEY,
            source_name TEXT NOT NULL,
            file_name TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            row_count INTEGER NOT NULL DEFAULT 0,
            started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            finished_at TIMESTAMPTZ,
            status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed', 'skipped')),
            CONSTRAINT uq_ingest_batches_source_hash UNIQUE (source_name, file_hash)
        );
        CREATE INDEX IF NOT EXISTS ix_raw_ingest_batches_status
            ON raw.ingest_batches (status);
        """
    )

    # A) Chargers CSV (EV-Charger/india_ev_charging_raw.csv)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.chargers_csv (
            id BIGSERIAL PRIMARY KEY,
            cpo_name TEXT,
            govt_private TEXT,
            state TEXT,
            district TEXT,
            city_village TEXT,
            location TEXT,
            latitude TEXT,
            longitude TEXT,
            types_of_chargers_installed_connector TEXT,
            charger_rating TEXT,
            connector_rating TEXT,
            no_of_connector TEXT,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            CONSTRAINT uq_raw_chargers_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_raw_chargers_batch_id ON raw.chargers_csv (batch_id);
        """
    )

    # B1) VAHAN rto_yearly (EV-Population/vahan/ev_rto_bov_yearly.csv)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.vahan_rto_yearly (
            id BIGSERIAL PRIMARY KEY,
            state TEXT,
            rto_code TEXT,
            rto_name TEXT,
            y2014 TEXT,
            y2015 TEXT,
            y2016 TEXT,
            y2017 TEXT,
            y2018 TEXT,
            y2019 TEXT,
            y2020 TEXT,
            y2021 TEXT,
            y2022 TEXT,
            y2023 TEXT,
            y2024 TEXT,
            y2025 TEXT,
            y2026 TEXT,
            sum_2014_2026 TEXT,
            cumulative_total_bov TEXT,
            as_of_date TEXT,
            source_url TEXT,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            CONSTRAINT uq_raw_vahan_rto_yearly_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_raw_vahan_rto_yearly_batch_id ON raw.vahan_rto_yearly (batch_id);
        """
    )

    # B2) VAHAN rto_master (EV-Population/vahan/ev_rto_bov_master.csv)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.vahan_rto_master (
            id BIGSERIAL PRIMARY KEY,
            state TEXT,
            rto_code TEXT,
            rto_name TEXT,
            two_wheeler TEXT,
            three_wheeler TEXT,
            four_wheeler TEXT,
            bus TEXT,
            others TEXT,
            total_bov TEXT,
            as_of_date TEXT,
            source_url TEXT,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            CONSTRAINT uq_raw_vahan_rto_master_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_raw_vahan_rto_master_batch_id ON raw.vahan_rto_master (batch_id);
        """
    )

    # B3) VAHAN state_class (EV-Population/vahan/ev_state_totals.csv)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.vahan_state_class (
            id BIGSERIAL PRIMARY KEY,
            rank TEXT,
            state TEXT,
            state_code TEXT,
            state_dropdown_label TEXT,
            cls_2_3n TEXT,
            cls_2_3t TEXT,
            cls_2wic TEXT,
            cls_2wn TEXT,
            cls_2wt TEXT,
            cls_3wic TEXT,
            cls_3wn TEXT,
            cls_3wt TEXT,
            cls_4wic TEXT,
            cls_hgv TEXT,
            cls_hmv TEXT,
            cls_hpv TEXT,
            cls_lgv TEXT,
            cls_lmv TEXT,
            cls_lpv TEXT,
            cls_mgv TEXT,
            cls_mmv TEXT,
            cls_mpv TEXT,
            cls_oth TEXT,
            total_bov TEXT,
            extracted_at TEXT,
            report_title TEXT,
            source_url TEXT,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            CONSTRAINT uq_raw_vahan_state_class_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_raw_vahan_state_class_batch_id ON raw.vahan_state_class (batch_id);
        """
    )

    # B4) VAHAN rto_district_map (EV-Population/vahan/rto_district_mapping.csv)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.vahan_rto_district_map (
            id BIGSERIAL PRIMARY KEY,
            state TEXT,
            rto_code TEXT,
            rto_name TEXT,
            district TEXT,
            mapping_confidence TEXT,
            notes TEXT,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            CONSTRAINT uq_raw_vahan_rto_dist_map_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_raw_vahan_rto_dist_map_batch_id
            ON raw.vahan_rto_district_map (batch_id);
        """
    )

    # C) IHMCL Toll Traffic (Trafic data/*.csv)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.ihmcl_traffic (
            id BIGSERIAL PRIMARY KEY,
            plaza_name_report TEXT,
            plaza_name_source TEXT,
            latitude TEXT,
            longitude TEXT,
            piu TEXT,
            ro TEXT,
            car_jeep_cnt TEXT,
            car_jeep_amt TEXT,
            lcv_cnt TEXT,
            lcv_amt TEXT,
            bus_truck_cnt TEXT,
            bus_truck_amt TEXT,
            three_axle_cnt TEXT,
            three_axle_amt TEXT,
            four_six_axle_cnt TEXT,
            four_six_axle_amt TEXT,
            osv_cnt TEXT,
            osv_amt TEXT,
            total_cnt TEXT,
            total_amt TEXT,
            reporting_month TEXT,
            match_method TEXT,
            data_scope TEXT,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            CONSTRAINT uq_raw_ihmcl_traffic_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_raw_ihmcl_traffic_batch_id ON raw.ihmcl_traffic (batch_id);
        """
    )

    # D) Fuel Pumps (Electricity-Data/fuel-pumps/india_fuel_pumps.csv)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.fuel_pumps (
            id BIGSERIAL PRIMARY KEY,
            station_id TEXT,
            outlet_id TEXT,
            brand TEXT,
            name TEXT,
            address TEXT,
            city TEXT,
            state TEXT,
            pincode TEXT,
            lat TEXT,
            lng TEXT,
            geohash TEXT,
            captured_at TEXT,
            source_url TEXT,
            maps_link TEXT,
            hours TEXT,
            contact TEXT,
            amenities TEXT,
            categories TEXT,
            products TEXT,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            CONSTRAINT uq_raw_fuel_pumps_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_raw_fuel_pumps_batch_id ON raw.fuel_pumps (batch_id);
        """
    )

    # E) Electricity Grid Points (derived substations/transformers/plants only)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.electricity_points (
            id BIGSERIAL PRIMARY KEY,
            type TEXT,
            longitude TEXT,
            latitude TEXT,
            name TEXT,
            voltage TEXT,
            operator TEXT,
            substation TEXT,
            transformer TEXT,
            frequency TEXT,
            location TEXT,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            CONSTRAINT uq_raw_electricity_points_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_raw_electricity_points_batch_id
            ON raw.electricity_points (batch_id);
        """
    )

    # F) Forecast State (forecast_engine/artifacts/forecasts_state.parquet)
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS raw.forecast_state (
            id BIGSERIAL PRIMARY KEY,
            state TEXT,
            month TEXT,
            flow_p50 TEXT,
            p10 TEXT,
            p90 TEXT,
            p2_5 TEXT,
            p97_5 TEXT,
            stock_p50 TEXT,
            flow_conservative TEXT,
            flow_base TEXT,
            flow_optimistic TEXT,
            stock_conservative TEXT,
            stock_base TEXT,
            stock_optimistic TEXT,
            model TEXT,
            tier TEXT,
            confidence TEXT,
            source_file TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            row_number INTEGER NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            batch_id UUID NOT NULL REFERENCES raw.ingest_batches(batch_id),
            CONSTRAINT uq_raw_forecast_state_hash_row UNIQUE (file_hash, row_number)
        );
        CREATE INDEX IF NOT EXISTS ix_raw_forecast_state_batch_id ON raw.forecast_state (batch_id);
        """
    )


def downgrade() -> None:
    for tbl in (
        "forecast_state",
        "electricity_points",
        "fuel_pumps",
        "ihmcl_traffic",
        "vahan_rto_district_map",
        "vahan_state_class",
        "vahan_rto_master",
        "vahan_rto_yearly",
        "chargers_csv",
        "ingest_batches",
    ):
        op.execute(f"DROP TABLE IF EXISTS raw.{tbl} CASCADE;")
